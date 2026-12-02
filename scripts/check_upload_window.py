"""Real Qt web UI: chunk upload, pause/resume, YOLO, exact ZIP download, archive."""
import base64
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sudnext.config import ROOT
from sudnext import accounts,storage
from sudnext.desktop import Window

sys.path.insert(0,str(ROOT/'backend/tests'))
import test_api

output=ROOT/'data/verification/chunk-upload-ui';output.mkdir(parents=True,exist_ok=True)
fixture=test_api.APITests();fixture.setUp()
process=None;stage='open';busy=False;errors=[];checks={};started=time.monotonic()
probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
url=f'http://127.0.0.1:{port}'
try:
    source=ROOT/'data/verification/synthetic_dicom.zip'
    if not source.exists():subprocess.run([sys.executable,str(ROOT/'scripts/create_synthetic_dicom.py')],check=True,capture_output=True)
    stream=BytesIO()
    with zipfile.ZipFile(source) as src,zipfile.ZipFile(stream,'w') as dst:
        for item in src.infolist():dst.writestr(item,src.read(item))
        dst.writestr('upload-padding.bin',os.urandom(3*1024**2))
    original=stream.getvalue();expected=hashlib.sha256(original).hexdigest()
    # Keep real inference in this transport test bounded to six coronal slices.
    from sudnext.preferences import Preferences,save_preferences
    save_preferences(Preferences(image_count=6))
    accounts.add_account('uploader','uploader@example.org','synthetic-test-password')
    fixture.client.post('/api/login',json=dict(username='uploader',password='synthetic-test-password'))
    cookie='sudnext_session='+fixture.client.cookies.get('sudnext_session')
    env=dict(os.environ,SUDNEXT_DATA=str(storage.DATA),PYTHONPATH=str(ROOT/'backend/src'),
        PYTHONIOENCODING='utf-8',SUDNEXT_UPLOAD_CHUNK_SIZE=str(256*1024),
        OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='2',MPLBACKEND='Agg',
        YOLO_CONFIG_DIR=str(storage.DATA/'yolo'),MPLCONFIGDIR=str(storage.DATA/'matplotlib'))
    env.pop('SUDNEXT_DESKTOP_TOKEN',None)
    with (output/'server.log').open('wb') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1',
            '--port',str(port),'--no-access-log'],env=env,stdout=log,stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        for _ in range(100):
            try:urllib.request.urlopen(url+'/api/health',timeout=1).close();break
            except OSError:time.sleep(.15)
        app=QApplication(sys.argv[:1]);window=Window(url,output/'profile',cookie);window.showMaximized()
        def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
        def select():js("(()=>{const d=new DataTransfer();d.items.add(window.qaFile);const f=document.querySelector('input[type=file]');f.files=d.files;f.dispatchEvent(new Event('change',{bubbles:true}))})()")
        def inspect(raw):
            global busy,stage
            try:
                s=json.loads(raw)
                (output/'live.json').write_text(json.dumps(dict(stage=stage,state=s),ensure_ascii=False),encoding='utf-8')
                if time.monotonic()-started>180:raise RuntimeError('Timeout: '+stage)
                if stage=='open' and s.get('logged'):
                    code="""window.confirm=()=>true;window.qaPuts=0;window.qaPaused=false;
                    const real=window.fetch;window.fetch=async(...args)=>{const response=await real(...args);
                    if(String(args[0]).includes('/chunks/')){window.qaPuts++;if(!window.qaPaused&&response.ok){window.qaPaused=true;
                    [...document.querySelectorAll('button')].find(x=>x.textContent==='Приостановить')?.click()}}return response};
                    window.qaFile=new File([Uint8Array.from(atob(__DATA__),c=>c.charCodeAt(0))],'synthetic-large.zip',{lastModified:1});"""
                    js(code.replace('__DATA__',json.dumps(base64.b64encode(original).decode())))
                    stage='select'
                elif stage=='select':select();stage='pause'
                elif stage=='pause' and s.get('paused') and 'приостановлена' in s.get('error',''):
                    checks['paused']=s;window.grab().save(str(output/'paused.png'));stage='resume-wait'
                elif stage=='resume-wait':select();stage='complete'
                elif stage=='complete' and s.get('study') and s.get('planes')==3:
                    assert not s.get('error'),s
                    assert s['records']==1 and not s['permanent'],s
                    request=urllib.request.Request(url+'/api/studies/'+s['study']+'/archive',headers={'Cookie':cookie})
                    with urllib.request.urlopen(request,timeout=10) as response:data=response.read()
                    assert hashlib.sha256(data).hexdigest()==expected
                    assert s['puts']>4 and s['puts']<20,s
                    checks['completed']=s;checks['download_sha256_matches']=True
                    window.grab().save(str(output/'uploaded.png'))
                    js("[...document.querySelectorAll('.top-actions button')].find(x=>x.textContent==='Архивировать').click()")
                    stage='archive'
                elif stage=='archive' and s.get('archive') and s.get('records')==1:
                    assert s['zip'] and not s['permanent'],s
                    checks['archived']=s;window.grab().save(str(output/'owner-archive.png'))
                    stage='done';timer.stop();window.close()
                elif s.get('error') and stage not in ('pause','resume-wait','complete'):
                    raise AssertionError(s)
            except Exception as exc:errors.append(str(exc));window.grab().save(str(output/'failure.png'));timer.stop();window.close()
            finally:busy=False
        def poll():
            global busy
            if busy:return
            busy=True
            js("""JSON.stringify({logged:!!document.querySelector('.app-shell'),
            study:document.querySelector('.app-shell')?.dataset.studyId,planes:document.querySelectorAll('.plane').length,
            paused:window.qaPaused,puts:window.qaPuts||0,error:document.querySelector('.error-banner')?.textContent||'',
            records:document.querySelectorAll('.study-record').length,
            permanent:[...document.querySelectorAll('.study-record button')].some(b=>b.textContent==='Удалить'),
            zip:!!document.querySelector('.study-record a[href$="/archive"]'),
            archive:document.querySelector('.study-tabs .selected')?.textContent.includes('Архив')})""",inspect)
        timer=QTimer(window);timer.timeout.connect(poll);timer.start(900)
        QTimer.singleShot(190000,window.close);app.exec()
        assert stage=='done' and not errors,(stage,errors)
finally:
    if process:
        if os.name=='nt':
            # The venv launcher and worker can be separate child processes.
            # Terminate only the tree launched by this isolated test.
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        else:process.terminate()
        try:process.wait(timeout=15)
        except subprocess.TimeoutExpired:process.kill();process.wait()
    (output/'result.json').write_text(json.dumps(dict(stage=stage,checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
    for attempt in range(10):
        try:fixture.tearDown();break
        except (PermissionError,NotADirectoryError):
            if attempt==9:raise
            time.sleep(.2)
print('Qt web upload: real pause/resume -> chunks -> YOLO -> identical ZIP -> owner archive: PASS')
