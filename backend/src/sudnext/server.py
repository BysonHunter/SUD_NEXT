"""Local-only API. The HTTP process supervises one isolated analysis subprocess."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit,unquote
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import numpy as np
from .config import ROOT, DATA, VERSION, MODEL, UPLOAD_LIMIT
from . import accounts, storage, chunked_upload
from .viewer import result_for,volume_for,image_png,mesh_for,kidney_for,voxels_for
from .preferences import Preferences,read_preferences,save_preferences

stop = threading.Event()
settings_lock = threading.Lock()


def supervise():
    next_cleanup = 0.0
    while not stop.wait(.5):
        if time.monotonic() >= next_cleanup:
            try: chunked_upload.cleanup()
            except OSError: pass
            next_cleanup = time.monotonic()+300
        with storage.database() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT id FROM studies WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if row is None: continue
            identity = row['id']
            db.execute("UPDATE studies SET state='running' WHERE id=?",(identity,))
        root = storage.study_dir(identity)
        env = dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
        with (root/'worker.log').open('ab') as log:
            process = subprocess.Popen([sys.executable,'-m','sudnext.worker',identity],
                stdout=log,stderr=log,env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            while process.poll() is None:
                stopping = stop.wait(.5)
                if stopping or storage.get_study(identity)['state']=='cancelling':
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()
                    break
            success = process.returncode==0 and (root/'run/result.json').exists()
            with storage.database() as db:
                db.execute('''UPDATE studies SET
                    state=CASE WHEN state='cancelling' THEN 'cancelled' ELSE ? END,
                    error=CASE WHEN state='cancelling' THEN NULL ELSE ? END
                    WHERE id=?''',('complete' if success else 'awaiting_series' if process.returncode==3 else 'failed',
                                   None if success or process.returncode==3 else 'Обработка не завершена. См. журнал задания.',identity))


@asynccontextmanager
async def lifespan(app):
    storage.initialize()
    accounts.initialize()
    with storage.database() as db:
        db.execute("UPDATE studies SET state='failed',error='Обработка прервана перезапуском' WHERE state IN ('running','uploading','cancelling')")
        db.execute("UPDATE studies SET state='failed',error='Архивирование прервано. Повторите операцию администратора.' WHERE state='archiving'")
    stop.clear()
    thread = threading.Thread(target=supervise,daemon=True,name='sudnext-queue')
    thread.start()
    yield
    stop.set()
    thread.join(timeout=15)


app = FastAPI(title='SUD Next',version=VERSION,lifespan=lifespan)


app.include_router(accounts.router)
app.include_router(chunked_upload.router)


@app.middleware('http')
async def local_boundary(request:Request,call_next):
    host = request.url.hostname
    if host not in ('localhost','127.0.0.1','::1','testserver'):
        return Response('Local mode only',status_code=403)
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin = request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            return Response('Origin mismatch',status_code=403)
    path = request.url.path
    if path.startswith('/api/') and path not in accounts.PUBLIC:
        actor = await asyncio.to_thread(accounts.actor, request)
        if actor is None:
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'Войдите в систему.'},status_code=401,
                                headers={'Cache-Control':'no-store'})
        request.state.actor = actor
        parts = path.strip('/').split('/')
        if len(parts)>=3 and parts[1]=='studies':
            try:
                study = await asyncio.to_thread(storage.get_study,parts[2])
                if not actor['admin'] and study['owner']!=actor['username']:
                    raise KeyError(parts[2])
                if parts[-1]!='permanent':
                    with storage.database() as db:
                        pending=db.execute('SELECT deletion_pending FROM accounts WHERE username=?',(study['owner'],)).fetchone()
                    if study['deletion_pending'] or (pending and pending['deletion_pending']):
                        raise KeyError(parts[2])
                if study['state']=='archived' and (len(parts)<4 or parts[3] not in ('archive','reprocess','restore','permanent')):
                    raise KeyError(parts[2])
            except (ValueError,KeyError):
                from fastapi.responses import JSONResponse
                return JSONResponse({'detail':'Исследование не найдено.'},status_code=404,
                                    headers={'Cache-Control':'no-store'})
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.get('/api/health')
def health(): return dict(version=VERSION,model_available=MODEL.is_file(),mode='local',coordinate_frame='LPS mm')


@app.get('/branding/logo.png')
def brand_logo():
    return FileResponse(ROOT/'resources/sud-next-logo.png',media_type='image/png')


@app.get('/api/preferences')
def display_preferences():
    settings=read_preferences()
    return dict(language=settings.language,theme=settings.theme,managed=bool(os.environ.get('SUDNEXT_DESKTOP_TOKEN')))


def require_desktop(request):
    if not os.environ.get('SUDNEXT_DESKTOP_TOKEN'):
        raise HTTPException(403,'Локальные пути настраиваются в настольном приложении.')


@app.get('/api/settings')
def get_settings(request:Request):
    require_desktop(request)
    return dict(settings=read_preferences().model_dump(),can_edit_detection=bool(request.state.actor['admin']) and request.state.actor['username']=='admin')


@app.put('/api/settings')
def put_settings(body:Preferences,request:Request):
    require_desktop(request)
    with settings_lock:
        if not (request.state.actor['admin'] and request.state.actor['username']=='admin') and body.detection!=read_preferences().detection:
            raise HTTPException(403,'Параметры детекции может изменять только пользователь admin.')
        try:return save_preferences(body)
        except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/desktop/admin-state')
def desktop_admin_state(request:Request):
    require_desktop(request)
    with storage.database() as db:
        row=db.execute("SELECT admin,disabled FROM accounts WHERE username='admin'").fetchone()
    return dict(exists=bool(row),available=bool(row and row['admin'] and not row['disabled']))


class DesktopAdministrator(BaseModel):
    password:str=Field(min_length=12,max_length=128)


@app.post('/api/desktop/admin',status_code=201)
def create_desktop_admin(body:DesktopAdministrator,request:Request):
    require_desktop(request)
    if not request.state.actor.get('local_profile'):
        raise HTTPException(403,'Первичная настройка доступна из локального настольного профиля.')
    accounts.add_account('admin',None,body.password,admin=True)
    return dict(ok=True)


@app.get('/api/studies')
def list_studies(request: Request, include_archived:bool=False):
    actor = request.state.actor
    rows=[s for s in storage.studies() if actor['admin'] or
            (s['owner']==actor['username'] and (include_archived or (not s['removed_at'] and not s['archived_at'])))]
    if actor['admin']:
        with storage.database() as db:
            pending={r['username'] for r in db.execute('SELECT username FROM accounts WHERE deletion_pending=1')}
        for row in rows:
            if row['owner'] in pending: row['deletion_pending']=1
    return rows


@app.post('/api/studies',status_code=202)
async def upload(request:Request):
    name = unquote(request.headers.get('x-filename','DICOM.zip'))
    if not name.lower().endswith('.zip'): raise HTTPException(400,'Нужен ZIP-архив DICOM')
    selected=request.headers.get('x-dicom-series')
    if selected is not None:
        require_desktop(request)
        if not re.fullmatch(r'S[0-9a-f]{16}',selected):raise HTTPException(400,'Некорректный код серии DICOM')
    if int(request.headers.get('content-length','0'))>UPLOAD_LIMIT:
        raise HTTPException(413,'Архив превышает 2 ГиБ')
    if sum(s['state'] in ('queued','running','uploading') for s in storage.studies())>=3:
        raise HTTPException(409,'Дождитесь завершения текущих заданий')
    identity,root = storage.create_study(name,owner=request.state.actor['username'])
    total = 0
    try:
        from .preferences import job_preferences
        job_preferences(root)
        with (root/'input.zip').open('xb') as out:
            async for chunk in request.stream():
                total += len(chunk)
                if total>UPLOAD_LIMIT: raise HTTPException(413,'Архив превышает 2 ГиБ')
                out.write(chunk)
        if not total: raise HTTPException(400,'Пустой архив')
        if selected:
            storage.write_json(root/'selected_series.json',dict(code=selected,source='desktop_dialog',selected_at=storage.now()))
        storage.state(identity,'queued')
    except BaseException:
        storage.state(identity,'failed','Загрузка не завершена')
        raise
    return dict(id=identity)


def require_study(identity):
    try: return storage.get_study(identity)
    except (ValueError,KeyError): raise HTTPException(404,'Исследование не найдено')


def require_result(identity):
    study=require_study(identity)
    if study['state']!='complete': raise HTTPException(409,'Анализ ещё не завершён')
    return study


@app.get('/api/studies/{identity}')
def detail(identity:str):
    study = require_study(identity)
    if study['state']=='complete':
        result = result_for(identity)
        current,events = storage.decisions(identity)
        study.update(result=result.model_dump(mode='json'),decisions=current,events=events)
        export,_,_ = volume_for(identity)
        window_path = export/'window.json'
        window = json.loads(window_path.read_text()) if window_path.exists() else {}
        study['window'] = dict(center=window.get('window_center',40),width=window.get('window_width',400))
    return study


@app.get('/api/studies/{identity}/series')
def series_candidates(identity:str):
    require_study(identity)
    path = storage.study_dir(identity)/'series_candidates.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []


@app.post('/api/studies/{identity}/series',status_code=202)
def select_series(identity:str,body:dict):
    if require_study(identity)['state']!='awaiting_series':
        raise HTTPException(409,'Выбор серии сейчас недоступен')
    candidate=next((p for p in series_candidates(identity) if p['code']==body.get('code')),None)
    if candidate is None:
        raise HTTPException(400,'Неизвестная серия')
    if not candidate.get('eligible',True):raise HTTPException(400,'Эта реконструкция не поддерживается для обработки.')
    selection=dict(code=candidate['code'],source='series_dialog',selected_at=storage.now())
    if candidate.get('parent_code'):selection['parent_code']=candidate['parent_code']
    storage.write_json(storage.study_dir(identity)/'selected_series.json',selection)
    with storage.database() as db:
        if not db.execute("UPDATE studies SET state='queued' WHERE id=? AND state='awaiting_series'",(identity,)).rowcount:
            raise HTTPException(409,'Серия уже выбрана')
    return {'ok':True}


@app.get('/api/studies/{identity}/image/{plane}/{index}')
def image(identity:str,plane:str,index:int,center:float=40,width:float=400,stone:str|None=None):
    require_result(identity)
    if not np.isfinite([center,width]).all() or not 1<=width<=10000:
        raise HTTPException(400,'Invalid HU window')
    try: return Response(image_png(identity,plane,index,center,width,stone),media_type='image/png')
    except (ValueError,KeyError): raise HTTPException(400,'Некорректный срез или объект')


@app.get('/api/studies/{identity}/voxel')
def voxel(identity:str,x:int,y:int,z:int):
    require_result(identity)
    _,volume,geometry = volume_for(identity)
    if not (0<=x<volume.shape[2] and 0<=y<volume.shape[1] and 0<=z<volume.shape[0]):
        raise HTTPException(400,'Outside volume')
    return dict(hu=float(volume[z,y,x]),lps_mm=geometry.to_lps([x,y,z]).tolist())


@app.get('/api/studies/{identity}/meshes/{stone_id}')
def mesh(identity:str,stone_id:str,cut:bool=False):
    require_result(identity)
    try: return mesh_for(identity,stone_id,cut)
    except KeyError: raise HTTPException(404,'Камень не найден')


@app.get('/api/studies/{identity}/kidneys/{side}')
def kidney_mesh(identity:str,side:str):
    require_result(identity)
    try: return kidney_for(identity,side)
    except KeyError: raise HTTPException(404,'Почка не найдена')


@app.get('/api/studies/{identity}/kidneys/{side}/volume')
def kidney_volume(identity:str,side:str,experimental:bool=False):
    require_result(identity)
    from .segmentation.display import kidney_volume_for
    try:return kidney_volume_for(identity,side,experimental)
    except KeyError:raise HTTPException(404,'Почка не найдена')


@app.get('/api/studies/{identity}/kidneys/{side}/surface')
def kidney_surface(identity:str,side:str,experimental:bool=False):
    require_result(identity)
    from .segmentation.surface import kidney_surface_for
    try:return kidney_surface_for(identity,side,experimental)
    except KeyError:raise HTTPException(404,'Почка не найдена')
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/studies/{identity}/voxels/{stone_id}')
def stone_voxels(identity:str,stone_id:str):
    require_result(identity)
    try:return voxels_for(identity,stone_id)
    except KeyError:raise HTTPException(404,'Камень не найден')
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/studies/{identity}/stone-surfaces/{stone_id}')
def stone_surface(identity:str,stone_id:str,cut:bool=False):
    require_result(identity)
    from .stone_surface import stone_surface_for
    try:return stone_surface_for(identity,stone_id,cut)
    except KeyError:raise HTTPException(404,'Камень не найден')
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/studies/{identity}/laser/{stone_id}')
def laser(identity:str,stone_id:str):
    require_result(identity)
    stone = next((s for s in result_for(identity).stones if s.id==stone_id),None)
    if stone is None: raise HTTPException(404,'Камень не найден')
    from .core.lithotripsy import laser_table
    return laser_table(stone.metrics.mass_g)


class Review(BaseModel):
    stone_id: str
    status: str
    revision: int = Field(ge=0)


def apply_review(identity,body):
    require_result(identity)
    if body.stone_id not in {s.id for s in result_for(identity).stones}:
        raise HTTPException(404,'Камень не найден')
    try: return dict(revision=storage.review(identity,body.stone_id,body.status,body.revision))
    except RuntimeError as exc: raise HTTPException(409,str(exc))
    except ValueError as exc: raise HTTPException(400,str(exc))


@app.post('/api/studies/{identity}/reviews')
def review(identity:str,body:Review): return apply_review(identity,body)


@app.post('/api/studies/{identity}/undo')
def undo(identity:str,body:dict):
    require_result(identity)
    revision=body.get('revision')
    if not isinstance(revision,int) or revision<0: raise HTTPException(400,'Invalid revision')
    try: return dict(revision=storage.undo_review(identity,revision))
    except RuntimeError as exc: raise HTTPException(409,str(exc))
    except ValueError as exc: raise HTTPException(400,str(exc))


@app.get('/api/studies/{identity}/report.pdf')
def report(identity:str):
    study = require_result(identity)
    from .report import pdf_bytes,report_time,report_disposition
    current,_ = storage.decisions(identity)
    result = result_for(identity)
    generated_at = report_time()
    return Response(pdf_bytes(result,current,study['revision'],generated_at),media_type='application/pdf',
                    headers={'Content-Disposition':report_disposition(result.patient_id,generated_at)})


@app.get('/api/studies/{identity}/images.zip')
def export_images(identity:str,format:str='png'):
    require_result(identity)
    from .image_export import images_archive
    try:path=images_archive(identity,format)
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    return FileResponse(path,media_type='application/zip',filename=f'SUD_Next_images_{format}.zip')


@app.get('/api/studies/{identity}/log')
def log(identity:str):
    require_study(identity)
    path = storage.study_dir(identity)/'worker.log'
    return Response(path.read_text(encoding='utf-8',errors='replace')[-20000:] if path.exists() else '',media_type='text/plain')


@app.post('/api/studies/{identity}/cancel')
def cancel_study(identity: str):
    with storage.database() as db:
        updated = db.execute('''UPDATE studies SET state=CASE WHEN state IN ('queued','awaiting_series')
            THEN 'cancelled' ELSE 'cancelling' END WHERE id=? AND state IN ('queued','running','awaiting_series')''',
            (identity,)).rowcount
    if not updated:
        raise HTTPException(409,'Обработку уже нельзя отменить')
    return {'ok':True}


@app.delete('/api/studies/{identity}')
def remove_study(identity: str, request: Request):
    # Compatibility endpoint: archive without removing results.
    return archive_study(identity)


@app.delete('/api/studies/{identity}/permanent')
def permanently_remove_study(identity:str,request:Request):
    accounts.require_admin(request)
    if request.headers.get('x-confirm-delete') != identity:
        raise HTTPException(400,'Требуется подтверждение окончательного удаления исследования.')
    from .lifecycle import delete_study
    return delete_study(identity)


@app.post('/api/studies/{identity}/archive')
def archive_study(identity:str):
    from .lifecycle import TERMINAL
    with storage.database() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT state FROM studies WHERE id=?',(identity,)).fetchone()
        if row is None: raise HTTPException(404,'Исследование не найдено')
        if row['state'] not in TERMINAL: raise HTTPException(409,'Дождитесь завершения обработки')
        db.execute('UPDATE studies SET archived_at=COALESCE(archived_at,?),removed_at=NULL WHERE id=?',(storage.now(),identity))
    return {'ok':True}


@app.post('/api/studies/{identity}/restore')
def restore_study(identity:str):
    with storage.database() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT state FROM studies WHERE id=?',(identity,)).fetchone()
        if row is None: raise HTTPException(404,'Исследование не найдено')
        if row['state']=='archived':
            raise HTTPException(409,'Старый архив содержит только исходные данные. Запустите повторный анализ.')
        db.execute('UPDATE studies SET archived_at=NULL,removed_at=NULL WHERE id=?',(identity,))
    return {'ok':True}


@app.get('/api/studies/{identity}/archive')
def source_archive(identity: str, request: Request):
    study = require_study(identity)
    if study['state'] not in ('complete','failed','cancelled','archived','awaiting_series','queued','running','cancelling'):
        raise HTTPException(409,'Дождитесь завершения передачи архива.')
    from .archiving import source_path,source_lock
    from .reanalysis import source_kind
    with source_lock:
        try: kind=source_kind(identity)
        except FileNotFoundError: raise HTTPException(404,'Исходный ZIP отсутствует')
        path = source_path(identity)
    import zipfile
    if not path.is_file() or not zipfile.is_zipfile(path):
        raise HTTPException(404,'Исходный ZIP отсутствует или не завершён')
    if not path.resolve().is_relative_to(storage.DATA.resolve()) or path.is_symlink():
        raise HTTPException(404,'Исходный ZIP недоступен')
    name=study['name'].replace('\\','/').rsplit('/',1)[-1]
    name=''.join(c for c in name if ord(c)>=32 and ord(c)!=127)[:170]
    filename=(name if name.lower().endswith('.zip') else name+'.zip') if kind=='DICOM' else 'SUD_NEXT_prepared_HU_'+identity+'.zip'
    return FileResponse(path,media_type='application/zip',filename=filename,headers={'Cache-Control':'no-store'})


@app.get('/api/studies/{identity}/reprocess')
def reprocess_plan(identity:str):
    require_study(identity)
    from .reanalysis import analysis_plan
    try:return analysis_plan(identity)[0]
    except FileNotFoundError as exc:raise HTTPException(404,str(exc)) from exc
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    except RuntimeError as exc:raise HTTPException(409,str(exc)) from exc
    except OSError as exc:raise HTTPException(500,'Не удалось прочитать параметры повторного анализа.') from exc


class ReanalysisRequest(BaseModel):
    plan_token:str=Field(pattern=r'^[0-9a-f]{64}$')


@app.post('/api/studies/{identity}/reprocess',status_code=202)
def reprocess(identity:str,body:ReanalysisRequest,request:Request):
    require_study(identity)
    from .reanalysis import start_analysis
    try:return start_analysis(identity,request.state.actor,body.plan_token)
    except FileNotFoundError as exc:raise HTTPException(404,str(exc)) from exc
    except KeyError as exc:raise HTTPException(404,'Исследование не найдено.') from exc
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    except RuntimeError as exc:raise HTTPException(409,str(exc)) from exc
    except OSError as exc:raise HTTPException(500,'Не удалось подготовить новую версию анализа.') from exc


static = ROOT/'frontend/dist'
if static.exists(): app.mount('/',StaticFiles(directory=static,html=True),name='interface')

# Outermost ASGI boundary: covers streamed responses as well as endpoint execution.
from .lifecycle import DeletionBoundary
app.add_middleware(DeletionBoundary)
