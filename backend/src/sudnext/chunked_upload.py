"""Bounded, owner-scoped resumable ZIP uploads. One API process (as in Dockerfile)."""
import asyncio
import hashlib
import json
import os
import shutil
import threading
import time
import zipfile
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from . import storage
from .preferences import job_preferences
from .config import CHUNK_UPLOAD_LIMIT

router = APIRouter(prefix='/api/uploads')
MIB = 1024**2
LIMIT = CHUNK_UPLOAD_LIMIT
CHUNK = int(os.getenv('SUDNEXT_UPLOAD_CHUNK_SIZE', str(8 * MIB)))
TTL = int(os.getenv('SUDNEXT_UPLOAD_TTL', '86400'))
MAX_SESSIONS = 12
MAX_USER_SESSIONS = 2
MAX_ACTIVE = 16
LOCK = threading.RLock()
ACTIVE = set()
FINALIZING = set()


def base():
    p = storage.DATA / 'chunk_uploads'
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    return p


def directory(identity):
    try:
        if str(UUID(identity)) != identity: raise ValueError()
    except (ValueError, TypeError): raise HTTPException(404, 'Загрузка не найдена')
    return base() / identity


def load(identity, owner):
    p = directory(identity)
    try: m = json.loads((p/'session.json').read_text(encoding='utf-8'))
    except FileNotFoundError: raise HTTPException(404, 'Загрузка не найдена')
    if m['owner'] != owner: raise HTTPException(404, 'Загрузка не найдена')
    if time.time()-m['updated'] > TTL and identity not in FINALIZING and not any(k[0]==identity for k in ACTIVE):
        raise HTTPException(404, 'Срок хранения загрузки истёк')
    return p,m


def save(p,m):
    m['updated'] = time.time()
    storage.write_json(p/'session.json',m)


def erase_uncommitted_root(identity):
    """Clean up a ZIP moved into a study directory before a failed DB commit."""
    root=storage.study_dir(identity)
    with storage.database() as db:
        if db.execute('SELECT 1 FROM studies WHERE id=?',(identity,)).fetchone(): return False
    if root.exists():
        from .lifecycle import erase_tree
        erase_tree('studies',identity)
    return True


def cleanup():
    """Called on init and periodically by the API supervisor, under LOCK."""
    with LOCK:
        for p in base().iterdir():
            if not p.is_dir() or p.name in FINALIZING or any(k[0]==p.name for k in ACTIVE): continue
            try:
                m=json.loads((p/'session.json').read_text(encoding='utf-8'))
                expired=time.time()-m['updated']>TTL
            except (OSError,ValueError,KeyError):
                expired=time.time()-p.stat().st_mtime>TTL
            if expired:
                # Under LOCK, no finalizer can publish this UUID concurrently.
                try: erase_uncommitted_root(p.name)
                except ValueError: continue
                from .lifecycle import erase_tree
                erase_tree('chunk_uploads',p.name)
            else:
                # Leftovers from interrupted writes; committed .part files are retained.
                for f in p.glob('*.tmp'): f.unlink(missing_ok=True)
                (p/'assembled.zip').unlink(missing_ok=True)


def owner(request): return request.state.actor['username']


def status(identity,m):
    return dict(id=identity,chunk_size=m['chunk_size'],size=m['size'],received=m['received'],
                study_id=m.get('study_id'),sha256=m.get('sha256'),manifest_sha256=m.get('manifest_sha256'),
                finalizing=identity in FINALIZING)


class Start(BaseModel):
    name: str = Field(min_length=1,max_length=255)
    size: int = Field(gt=0)
    chunk_size: int | None = Field(default=None,ge=256*1024)
    fingerprint: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')
    selected_series: str | None = Field(default=None,pattern=r'^S[0-9a-f]{16}$')


@router.post('/init',status_code=201)
def init(body:Start,request:Request):
    if body.selected_series and not os.environ.get('SUDNEXT_DESKTOP_TOKEN'):
        raise HTTPException(403,'Выбор локальной серии доступен в настольном приложении')
    if not body.name.lower().endswith('.zip'): raise HTTPException(400,'Нужен ZIP-архив DICOM')
    if body.size>LIMIT: raise HTTPException(413,f'Архив превышает лимит {LIMIT} байт')
    chunk=min(body.chunk_size or CHUNK,CHUNK)
    if chunk<256*1024 or (body.size+chunk-1)//chunk>65536: raise HTTPException(400,'Недопустимый размер части')
    with LOCK:
        cleanup()
        pending=[]
        for p in base().iterdir():
            try: m=json.loads((p/'session.json').read_text(encoding='utf-8'))
            except (OSError,ValueError): continue
            if not m.get('study_id'):
                if (body.fingerprint and m.get('fingerprint')==body.fingerprint and m['owner']==owner(request)
                        and m['size']==body.size and m['name']==body.name
                        and m.get('selected_series')==body.selected_series):
                    return status(p.name,m)
                pending.append(m)
        if len(pending)>=MAX_SESSIONS or sum(m['owner']==owner(request) for m in pending)>=MAX_USER_SESSIONS: raise HTTPException(409,'Слишком много незавершённых загрузок. Возобновите или отмените предыдущую.')
        # Reserve remaining data and room for one assembled copy per pending session.
        reserved=sum(2*m['size']-sum(min(m['chunk_size'],m['size']-int(i)*m['chunk_size']) for i in m['received']) for m in pending)
        if shutil.disk_usage(base()).free < reserved+2*body.size+256*MIB:
            raise HTTPException(507,'Недостаточно места для загрузки и сборки архива')
        identity=str(uuid4());p=directory(identity);p.mkdir(mode=0o700)
        m=dict(owner=owner(request),name=body.name,size=body.size,chunk_size=chunk,received={},fingerprint=body.fingerprint,selected_series=body.selected_series)
        save(p,m)
        return status(identity,m)


@router.get('')
def pending_uploads(request:Request):
    with LOCK:
        cleanup();items=[]
        for p in base().iterdir():
            try: m=json.loads((p/'session.json').read_text(encoding='utf-8'))
            except (OSError,ValueError): continue
            if m['owner']==owner(request) and not m.get('study_id'):
                items.append(dict(id=p.name,name=m['name'],size=m['size'],updated=m['updated']))
        return items


@router.get('/{identity}/status')
def get_status(identity:str,request:Request):
    with LOCK:
        p,m=load(identity,owner(request))
        if not m.get('study_id') and identity not in FINALIZING:
            missing=[i for i in m['received'] if not (p/f'{i}.part').is_file()]
            for i in missing: m['received'].pop(i)
            if missing: save(p,m)
        return status(identity,m)


@router.put('/{identity}/chunks/{index}')
async def put_chunk(identity:str,index:int,request:Request):
    digest=request.headers.get('x-chunk-sha256','')
    if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest): raise HTTPException(400,'Требуется SHA-256 части')
    key=(identity,index)
    with LOCK:
        p,m=load(identity,owner(request))
        if m.get('study_id') or identity in FINALIZING: raise HTTPException(409,'Загрузка уже завершается')
        if (storage.study_dir(identity)/'input.zip').is_file():
            try: storage.get_study(identity)
            except KeyError: pass
            else: raise HTTPException(409,'Исследование уже принято; завершите загрузку')
        if index<0 or index*m['chunk_size']>=m['size']: raise HTTPException(400,'Некорректный номер части')
        expected=min(m['chunk_size'],m['size']-index*m['chunk_size'])
        length=request.headers.get('content-length')
        if length is not None and length!=str(expected): raise HTTPException(400,'Неверный размер части')
        if key in ACTIVE or len(ACTIVE)>=MAX_ACTIVE or sum(k[0]==identity for k in ACTIVE)>=4: raise HTTPException(429,'Повторите передачу части')
        if m['received'].get(str(index))==digest and (p/f'{index}.part').is_file(): return {'ok':True}
        if shutil.disk_usage(p).free<expected+64*MIB: raise HTTPException(507,'Недостаточно места')
        ACTIVE.add(key)
    temp=p/f'{index}.{uuid4().hex}.tmp';total=0;h=hashlib.sha256()
    try:
        with temp.open('xb') as out:
            async for data in request.stream():
                total+=len(data)
                if total>expected: raise HTTPException(413,'Часть превышает допустимый размер')
                h.update(data);await asyncio.to_thread(out.write,data)
            if total!=expected or h.hexdigest()!=digest: raise HTTPException(422,'Размер или SHA-256 части не совпадает')
            await asyncio.to_thread(out.flush)
            await asyncio.to_thread(os.fsync,out.fileno())
        with LOCK:
            _,m=load(identity,owner(request));temp.replace(p/f'{index}.part')
            m['received'][str(index)]=digest;save(p,m)
        return {'ok':True}
    finally:
        temp.unlink(missing_ok=True)
        with LOCK: ACTIVE.discard(key)


class Complete(BaseModel):
    manifest_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


@router.post('/{identity}/complete',status_code=202)
def complete(identity:str,body:Complete,request:Request):
    with LOCK:
        p,m=load(identity,owner(request))
        if m.get('study_id'):
            if body.manifest_sha256!=m['manifest_sha256']: raise HTTPException(409,'Контрольная сумма файла не совпадает')
            return dict(id=m['study_id'],sha256=m['sha256'])
        if identity in FINALIZING or any(k[0]==identity for k in ACTIVE): raise HTTPException(409,'Загрузка ещё выполняется')
        count=(m['size']+m['chunk_size']-1)//m['chunk_size']
        if len(m['received'])!=count or any(str(i) not in m['received'] for i in range(count)): raise HTTPException(409,'Получены не все части')
        manifest=hashlib.sha256(''.join(m['received'][str(i)] for i in range(count)).encode('ascii')).hexdigest()
        if manifest!=body.manifest_sha256: raise HTTPException(422,'Контрольная сумма последовательности частей не совпадает')
        FINALIZING.add(identity)
    assembled=p/'assembled.zip';root=storage.study_dir(identity)
    try:
        # Study UUID doubles as the idempotency key, including after process restart.
        try: existing=storage.get_study(identity)
        except KeyError: existing=None
        if existing is not None:
            if existing['owner']!=m['owner']: raise HTTPException(404,'Загрузка не найдена')
            digest=storage.digest_file(root/'input.zip')
        else:
            if shutil.disk_usage(p).free<m['size']+64*MIB: raise HTTPException(507,'Недостаточно места для сборки')
            full=hashlib.sha256()
            with assembled.open('wb') as out:
                for i in range(count):
                    h=hashlib.sha256();n=0
                    with (p/f'{i}.part').open('rb') as src:
                        for block in iter(lambda:src.read(MIB),b''):
                            n+=len(block);h.update(block);full.update(block);out.write(block)
                    if n!=min(m['chunk_size'],m['size']-i*m['chunk_size']) or h.hexdigest()!=m['received'][str(i)]:
                        with LOCK:
                            m['received'].pop(str(i),None);save(p,m)
                        raise HTTPException(422,'Повреждённая часть: повторите загрузку')
                out.flush();os.fsync(out.fileno())
            digest=full.hexdigest()
            # Extraction limits and traversal checks remain enforced by the existing worker.
            if not zipfile.is_zipfile(assembled): raise HTTPException(422,'Файл не является ZIP-архивом')
            with storage.database() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute("SELECT count(*) FROM studies WHERE state IN ('queued','running','uploading')").fetchone()[0]>=3:
                    raise HTTPException(409,'Очередь анализа заполнена. Повторите завершение позже.')
                root.mkdir(parents=True,exist_ok=True)
                job_preferences(root)
                if m.get('selected_series'):
                    storage.write_json(root/'selected_series.json',dict(code=m['selected_series'],source='desktop_dialog',selected_at=storage.now()))
                assembled.replace(root/'input.zip')
                db.execute('INSERT INTO studies(id,name,state,created,owner) VALUES(?,?,?,?,?)',
                           (identity,m['name'][:180],'queued',storage.now(),m['owner']))
        with LOCK:
            m.update(study_id=identity,sha256=digest,manifest_sha256=manifest);save(p,m)
            for f in p.glob('*.part'): f.unlink(missing_ok=True)
        return dict(id=identity,sha256=digest)
    except FileNotFoundError as exc:
        raise HTTPException(409,'Отсутствует часть архива; повторите загрузку') from exc
    finally:
        assembled.unlink(missing_ok=True)
        with LOCK: FINALIZING.discard(identity)


@router.delete('/{identity}')
def cancel(identity:str,request:Request):
    with LOCK:
        p,m=load(identity,owner(request))
        if m.get('study_id') or identity in FINALIZING or any(k[0]==identity for k in ACTIVE): raise HTTPException(409,'Загрузка занята или завершена')
        if not erase_uncommitted_root(identity): raise HTTPException(409,'Исследование уже принято; завершите загрузку')
        from .lifecycle import erase_tree
        erase_tree('chunk_uploads',identity)
        return {'ok':True}
