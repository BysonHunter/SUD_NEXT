"""Isolated Qt + HTTP + PDF check using synthetic CT and a temporary account.

No existing user database, study or password is read or changed.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from unittest.mock import patch

import pymupdf as fitz
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog
from sudnext.config import ROOT
from sudnext import storage
from sudnext.desktop import Window

sys.path.insert(0,str(ROOT/'backend/tests'))
import test_api

output = ROOT/'data/verification/branding'
output.mkdir(parents=True,exist_ok=True)
probe = socket.socket();probe.bind(('127.0.0.1',0))
port = probe.getsockname()[1];probe.close()
url = f'http://127.0.0.1:{port}'
fixture = test_api.APITests();fixture.setUp()
errors=[];checks={};stage='dark';busy=False;started=time.monotonic();suggested=[]
process=None
try:
    fixture.result=fixture.result.model_copy(update={'patient_id':'QA/Пациент-4503'})
    storage.write_json(storage.study_dir(fixture.identity)/'run/result.json',fixture.result.model_dump(mode='json'))
    env=dict(os.environ,SUDNEXT_DATA=str(storage.DATA),PYTHONPATH=str(ROOT/'backend/src'),
             PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1',MPLBACKEND='Agg')
    env.pop('SUDNEXT_DESKTOP_TOKEN',None)
    with (output/'server.log').open('wb') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1',
            '--port',str(port),'--no-access-log'],env=env,stdout=log,stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        import urllib.request
        for attempt in range(100):
            try:urllib.request.urlopen(url+'/api/health',timeout=1).close();break
            except OSError:time.sleep(.15)
        else:raise RuntimeError('Temporary backend did not start')
        app=QApplication(sys.argv[:1])
        window=Window(url,output/'qt-profile',
                      'sudnext_session='+fixture.client.cookies.get('sudnext_session'))
        window.showMaximized()

        def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
        def capture(name):window.grab().save(str(output/(name+'.png')))
        def save_dialog(parent,title,path,*args):
            name=Path(path).name;suggested.append(name)
            return str(output/name),'PDF (*.pdf)'

        def inspect(raw):
            global stage,busy
            try:
                state=json.loads(raw)
                if time.monotonic()-started>80:raise RuntimeError('Timeout at '+stage)
                if not state.get('loaded'):return
                assert state['natural']==[2172,724],state
                assert abs(state['ratio']-3)<.01,state
                assert state['background']=='rgb(255, 255, 255)',state
                assert not state.get('errors'),state
                if stage=='dark' and state.get('study'):
                    js("document.documentElement.dataset.theme='dark'")
                    stage='dark-shot'
                elif stage=='dark-shot':
                    capture('desktop-dark');checks['dark_logo']=state
                    js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes('Светлая тема'))?.click()")
                    stage='wait-light'
                elif stage=='wait-light' and state.get('theme')=='light':
                    stage='light-shot'
                elif stage=='light-shot' and state.get('theme')=='light':
                    capture('desktop-light');checks['light_logo']=state
                    js("document.querySelector('.top-actions a.primary').click()")
                    stage='download'
                elif stage=='download' and suggested and (output/suggested[-1]).exists():
                    path=output/suggested[-1]
                    assert 'QA_Пациент-4503_' in path.name,path.name
                    assert path.name.endswith('.pdf')
                    with fitz.open(path) as doc:
                        text=doc[0].get_text()
                        assert 'Дата формирования:' in text and 'UTC' in text,text
                        assert 'QA/Пациент-4503' in text,text
                        assert any(i['width']==2172 and i['height']==724 for i in doc[0].get_image_info())
                        for number,page in enumerate(doc):
                            page.get_pixmap(matrix=fitz.Matrix(1,1)).save(output/f'pdf-page-{number+1}.png')
                        checks['pdf']={'filename':path.name,'pages':len(doc),
                            'images_per_page':[len(p.get_image_info()) for p in doc]}
                    checks['native_suggested_filename']=path.name
                    js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent==='Выйти').click()")
                    stage='login'
                elif stage=='login' and state.get('login'):
                    capture('login');checks['login_logo']=state
                    stage='done';timer.stop();window.close()
            except Exception as exc:errors.append(repr(exc));timer.stop();window.close()
            finally:busy=False

        def poll():
            global busy
            if busy:return
            busy=True
            js("""(()=>{const img=document.querySelector('.brand img'),box=img?.getBoundingClientRect();
              return JSON.stringify({loaded:!!img?.complete&&img.naturalWidth>0,
                natural:img?[img.naturalWidth,img.naturalHeight]:null,ratio:box?box.width/box.height:0,
                background:img&&getComputedStyle(img.parentElement).backgroundColor,
                study:document.querySelector('.app-shell')?.dataset.studyId,
                login:!!document.querySelector('.account-card'),theme:document.documentElement.dataset.theme,
                errors:[...document.querySelectorAll('.error-banner')].map(x=>x.textContent)})})()""",inspect)
        timer=QTimer(window);timer.timeout.connect(poll);timer.start(650)
        QTimer.singleShot(85000,window.close)
        with patch.object(QFileDialog,'getSaveFileName',side_effect=save_dialog):app.exec()
        assert stage=='done' and not errors,(stage,errors)
finally:
    if process:
        process.terminate()
        try:process.wait(timeout=15)
        except subprocess.TimeoutExpired:process.kill();process.wait()
    fixture.tearDown()
    (output/'result.json').write_text(json.dumps(dict(stage=stage,checks=checks,errors=errors),
        ensure_ascii=False,indent=2),encoding='utf-8')
print('Branding: native Qt, login, both themes, Unicode PDF download and report pages: PASS')
