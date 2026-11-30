"""Real Qt -> DICOM import -> YOLO -> repeat -> version switch, isolated profile.

Synthetic DICOM and random, temporary credentials only. Existing data is not read.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sudnext.config import ROOT
from sudnext.desktop import Window

sys.path.insert(0,str(ROOT/'backend/tests'))
from test_dicom_selection import indexed_fixture

output=ROOT/'data/verification/reanalysis';output.mkdir(parents=True,exist_ok=True)
url='http://127.0.0.1:8094'
probe=socket.socket();probe.bind(('127.0.0.1',8094));probe.close()
errors=[];checks={};cookie='';stage='import';busy=False;started=time.monotonic()
with tempfile.TemporaryDirectory(prefix='sudnext-reanalysis-qa-') as temporary:
    root=Path(temporary);source=indexed_fixture(root)
    launch_token=secrets.token_urlsafe(32);admin_password=secrets.token_urlsafe(24);owner_password=secrets.token_urlsafe(24)
    env=dict(os.environ,SUDNEXT_DATA=str(root/'profile'),SUDNEXT_DESKTOP_TOKEN=launch_token,
             SUDNEXT_PUBLIC_URL=url,PYTHONPATH=str(ROOT/'backend/src'),PYTHONIOENCODING='utf-8',
             PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',
             MPLBACKEND='Agg',YOLO_CONFIG_DIR=str(root/'yolo'),MPLCONFIGDIR=str(root/'matplotlib'))
    def api(path,data=None,headers=None,raw=False,method=None):
        global cookie
        request=urllib.request.Request(url+'/api/'+path,data=json.dumps(data).encode() if data is not None else None,
            method=method,headers={'Cookie':cookie,'Origin':url,'Content-Type':'application/json',**(headers or {})})
        with urllib.request.urlopen(request,timeout=10) as response:
            if response.headers.get('Set-Cookie'):cookie=response.headers['Set-Cookie'].split(';',1)[0]
            return response.read() if raw else json.load(response)
    with (output/'server.log').open('wb') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1','--port','8094','--no-access-log'],
            env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        try:
            for attempt in range(100):
                try:api('desktop/session',{},headers={'X-Desktop-Token':launch_token});break
                except OSError:time.sleep(.15)
            else:raise RuntimeError('QA backend did not start')
            api('desktop/admin',{'password':admin_password})
            api('login',{'username':'admin','password':admin_password})
            api('admin/users',{'username':'owner','email':'owner@example.org','password':owner_password,'consent':False})
            api('login',{'username':'owner','password':owner_password})
            options=api('settings')['settings'];options['image_count']=6
            api('settings',options,method='PUT')
            app=QApplication(sys.argv[:1]);window=Window(url,output/'web-profile',cookie);window.showMaximized()
            old_id=None;new_id=None;old_hashes={}
            def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
            def capture(name):window.grab().save(str(output/(name+'.png')))
            def original_hashes():
                base=root/'profile/studies'/old_id
                return {p.relative_to(base).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*') if p.is_file()}
            def select_version(identity):
                js("(()=>{const field=document.querySelector('[aria-label=\"Версия анализа\"]');field.value="+json.dumps(identity)+";field.dispatchEvent(new Event('change',{bubbles:true}))})()")
            def inspect(raw):
                global stage,busy,old_id,new_id,old_hashes
                try:
                    ui=json.loads(raw)
                    if time.monotonic()-started>150:raise RuntimeError('QA timeout at '+stage)
                    studies=api('studies')
                    if stage=='import':
                        if studies and studies[0]['state']=='failed':raise RuntimeError(api('studies/'+studies[0]['id']))
                        if studies and studies[0]['state']=='complete' and ui.get('action'):
                            old_id=studies[0]['id'];old_hashes=original_hashes()
                            js("document.querySelector('[data-reanalysis-action]').click()")
                            stage='cancel-preview'
                    elif stage=='cancel-preview' and ui.get('planReady'):
                        assert len(studies)==1
                        capture('preview-dark');checks['preview_does_not_launch']=True
                        js("[...document.querySelectorAll('.reanalysis-dialog footer button')].find(x=>x.textContent==='Отмена').click()")
                        stage='open-light'
                    elif stage=='open-light' and not ui.get('dialog'):
                        assert len(studies)==1
                        js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes('Светлая тема'))?.click();document.querySelector('[data-reanalysis-action]').click()")
                        stage='launch'
                    elif stage=='launch' and ui.get('planReady'):
                        capture('preview-light')
                        js("document.querySelector('.reanalysis-dialog footer .primary').click()")
                        stage='await-result'
                    elif stage=='await-result':
                        newer=next((s for s in studies if s.get('analysis_version')==2),None)
                        if newer and newer['state']=='failed':raise RuntimeError(api('studies/'+newer['id']))
                        if newer and newer['state']=='complete' and ui.get('study')==newer['id'] and ui.get('versions')==2:
                            new_id=newer['id'];new_root=root/'profile/studies'/new_id
                            detail=api('studies/'+new_id)
                            assert newer['owner']==newer['requested_by']=='owner'
                            assert newer['analysis_root']==newer['parent_id']==old_id
                            assert detail['decisions']=={} and detail['revision']==0
                            assert original_hashes()==old_hashes
                            provenance=json.loads((new_root/'run/provenance.json').read_text(encoding='utf-8'))
                            assert provenance['analysis']['version']==2 and provenance['analysis']['parent_id']==old_id
                            assert provenance['settings']['image_count']==6
                            assert provenance['dicom_selection']['source']=='reanalysis'
                            assert provenance['model_sha256']==hashlib.sha256((new_root/'model.pt').read_bytes()).hexdigest()
                            assert api('studies/'+new_id+'/report.pdf',raw=True).startswith(b'%PDF')
                            capture('version-2');checks.update(real_yolo_completed_twice=True,old_files_unchanged=True,
                                owner_preserved=True,fresh_reviews=True,pinned_weights=True,pdf=True)
                            select_version(old_id);stage='old-version'
                    elif stage=='old-version' and ui.get('study')==old_id and ui.get('version')==old_id:
                        capture('version-1');checks['old_version_selectable']=True
                        select_version(new_id);stage='new-version'
                    elif stage=='new-version' and ui.get('study')==new_id and ui.get('version')==new_id:
                        checks['new_version_selectable']=True;stage='done';timer.stop();window.close()
                    if ui.get('error'):raise RuntimeError(ui['error'])
                except Exception as exc:errors.append(repr(exc));timer.stop();window.close()
                finally:busy=False
            def poll():
                global busy
                if busy:return
                busy=True
                js("JSON.stringify({study:document.querySelector('.app-shell')?.dataset.studyId,action:!!document.querySelector('[data-reanalysis-action]'),dialog:!!document.querySelector('.reanalysis-dialog'),planReady:!!document.querySelector('.reanalysis-dialog footer .primary:not(:disabled)'),versions:document.querySelector('[aria-label=\"Версия анализа\"]')?.options.length,version:document.querySelector('[aria-label=\"Версия анализа\"]')?.value,error:document.querySelector('.reanalysis-error,.error-banner')?.textContent})",inspect)
            timer=QTimer(window);timer.timeout.connect(poll);timer.start(600)
            QTimer.singleShot(1700,lambda:window.import_folder(str(source)))
            QTimer.singleShot(160000,window.close)
            app.exec()
            assert stage=='done' and not errors,(stage,errors)
        finally:
            try:
                for study in api('studies'):
                    if study['state'] in ('queued','running'):api('studies/'+study['id']+'/cancel',{})
            except OSError:pass
            process.terminate()
            try:process.wait(timeout=20)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            (output/'result.json').write_text(json.dumps(dict(stage=stage,checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
if errors:raise SystemExit(str(errors))
print('Qt DICOM -> YOLO -> reviewed repeat -> YOLO -> old/new version switching: PASS',checks)
