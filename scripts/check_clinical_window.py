"""Isolated native Qt check of pink kidney voxels and experiment controls."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sudnext.config import ROOT
from sudnext import storage
from sudnext.desktop import Window

sys.path.insert(0,str(ROOT/'backend/tests'))
import test_api

output=ROOT/'data/verification/clinical-ui';output.mkdir(parents=True,exist_ok=True)
fixture=test_api.APITests();fixture.setUp()
probe=socket.socket();probe.bind(('127.0.0.1',0));port=probe.getsockname()[1];probe.close()
url=f'http://127.0.0.1:{port}';process=None
stage='open';busy=False;errors=[];checks={};started=time.monotonic()
try:
    # A synthetic ellipsoid strictly within the detector ROI, with one HU stone.
    roi=fixture.result.kidneys[0];lo=np.array(roi.lower_xyz);hi=np.array(roi.upper_xyz)
    z,y,x=np.ogrid[tuple(slice(n) for n in fixture.result.shape_zyx)]
    center=(lo+hi-1)/2;radii=(hi-lo)*.36
    tissue=sum(((a-c)/r)**2 for a,c,r in zip((x,y,z),center,radii))<1
    path=storage.study_dir(fixture.identity)/'export/volume/hu.npy'
    original=np.load(path);volume=np.full_like(original,-100);volume[tissue]=45;volume[original>160]=original[original>160]
    np.save(path,volume)
    env=dict(os.environ,SUDNEXT_DATA=str(storage.DATA),PYTHONPATH=str(ROOT/'backend/src'),
             PYTHONIOENCODING='utf-8',MPLBACKEND='Agg')
    env.pop('SUDNEXT_DESKTOP_TOKEN',None)
    with (output/'server.log').open('wb') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1',
            '--port',str(port),'--no-access-log'],env=env,stdout=log,stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        import urllib.request
        for attempt in range(100):
            try:urllib.request.urlopen(url+'/api/health',timeout=1).close();break
            except OSError:time.sleep(.15)
        else:raise RuntimeError('Temporary server failed')
        app=QApplication(sys.argv[:1]);window=Window(url,output/'profile',
            'sudnext_session='+fixture.client.cookies.get('sudnext_session'));window.showMaximized()
        def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
        def click_tab(index):js(f"document.querySelectorAll('.viewer-toolbar .segmented button')[{index}].click()")
        def field(label,value):
            code="""(()=>{const f=[...document.querySelectorAll('[aria-label]')].find(e=>e.getAttribute('aria-label')===__LABEL__);
            Object.getOwnPropertyDescriptor(f instanceof HTMLSelectElement?HTMLSelectElement.prototype:HTMLInputElement.prototype,'value').set.call(f,__VALUE__);
            f.dispatchEvent(new Event('input',{bubbles:true}));f.dispatchEvent(new Event('change',{bubbles:true}));})()"""
            js(code.replace('__LABEL__',json.dumps(label)).replace('__VALUE__',json.dumps(str(value))))
        def inspect(raw):
            global busy,stage
            try:
                s=json.loads(raw)
                if time.monotonic()-started>140:raise RuntimeError('Timeout: '+stage)
                assert not s['errors'],s
                if stage=='open' and s.get('study'):
                    js("window.qaMessages=0;window.qaSurfaces=0;const p=Worker.prototype.postMessage;Worker.prototype.postMessage=function(...a){window.qaMessages++;return p.apply(this,a)};const f=window.fetch;window.fetch=function(...a){if(String(a[0]).includes('/stone-surfaces/'))window.qaSurfaces++;return f.apply(this,a)}")
                    click_tab(1);stage='kidney'
                elif stage=='kidney' and s.get('ready') and s.get('status')=='right:available' and s.get('surface'):
                    checks['default_shell']=s;window.grab().save(str(output/'kidney-default.png'))
                    field('Непрозрачность поверхности почек и камней',.15);stage='kidney-surface'
                elif stage=='kidney-surface' and s.get('surface'):
                    assert s['messages']==checks['default_shell']['messages'] and s['camera']==checks['default_shell']['camera'],s
                    checks['kidney_surface']=s;window.grab().save(str(output/'kidney-shell.png'))
                    field('Непрозрачность поверхности почек и камней',0);stage='kidney-off'
                elif stage=='kidney-off' and not s.get('surface'):
                    assert s['messages']==checks['kidney_surface']['messages'],s
                    click_tab(2);stage='stone'
                elif stage=='stone' and s.get('stoneReady') and s.get('stoneSurface'):
                    assert s['mode']=='compare' and len(json.loads(s['stoneCamera']))==2,s
                    checks['comparison']=s;window.grab().save(str(output/'stone-comparison.png'))
                    field('Непрозрачность поверхности камня',.15);stage='stone-shell'
                elif stage=='stone-shell' and s.get('stoneSurface'):
                    assert s['surfaceRequests']==checks['comparison']['surfaceRequests'],s
                    checks['stone_shell']=s
                    field('Режим 3D камня','single');stage='single'
                elif stage=='single' and s.get('mode')=='single':
                    assert len(json.loads(s['stoneCamera']))==1 and json.loads(s['stoneCamera'])[0]==json.loads(checks['comparison']['stoneCamera'])[0],s
                    js("document.querySelector('[aria-label=\"Срез 15%\"]').click()");stage='cut'
                elif stage=='cut' and s.get('cut') and s.get('stoneSurface'):
                    assert s['messages']==checks['stone_shell']['messages'],s
                    assert s['surfaceRequests']==checks['stone_shell']['surfaceRequests'],s
                    checks['cached_cut']=s;window.grab().save(str(output/'stone-single-cut.png'))
                    field('Непрозрачность поверхности камня',0);stage='off'
                elif stage=='off' and not s.get('stoneSurface'):
                    assert s['messages']==checks['cached_cut']['messages'],s
                    click_tab(0);stage='planes'
                elif stage=='planes' and s.get('planes')==3:
                    assert s['layout']=='side',s
                    checks['side_layout']=s;window.grab().save(str(output/'slices-side.png'))
                    field('Компоновка проекций','stacked');stage='stacked'
                elif stage=='stacked' and s.get('layout')=='stacked':
                    assert s['planeRects'][0]['y']<s['planeRects'][1]['y'] and s['planeRects'][1]['y']==s['planeRects'][2]['y'],s
                    checks['stacked_layout']=s;window.grab().save(str(output/'slices-stacked.png'))
                    js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes('Тёмная тема'))?.click()");stage='dark'
                elif stage=='dark' and s['theme']=='dark':
                    stage='dark-shot'
                elif stage=='dark-shot' and s['theme']=='dark':
                    checks['dark']=s;window.grab().save(str(output/'slices-dark.png'))
                    js("window.confirm=()=>true;[...document.querySelectorAll('.top-actions button')].find(x=>x.textContent==='Архивировать').click()")
                    stage='archive'
                elif stage=='archive' and s.get('archiveView') and s.get('records')==1:
                    assert s['zipDownload'],s
                    checks['archive']=s;window.grab().save(str(output/'archive.png'))
                    js("document.querySelector('.study-record .study-item').click()");stage='archive-open'
                elif stage=='archive-open' and s.get('study') and s.get('planes')==3:
                    checks['archive_result']=s
                    js("[...document.querySelectorAll('.top-actions button')].find(x=>x.textContent==='Восстановить').click()")
                    stage='restore'
                elif stage=='restore' and not s.get('archiveView') and s.get('records')==1:
                    checks['restored']=s
                    js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent==='Выйти').click()");stage='login'
                elif stage=='login' and s.get('login'):
                    checks['login']=s;window.grab().save(str(output/'login-dark.png'))
                    js("document.querySelector('.auth-theme').click()");stage='login-light'
                elif stage=='login-light' and s.get('theme')=='light':
                    stage='login-light-shot'
                elif stage=='login-light-shot' and s.get('theme')=='light':
                    checks['login_light']=s;window.grab().save(str(output/'login-light.png'))
                    stage='done';timer.stop();window.close()
            except Exception as exc:errors.append(repr(exc));timer.stop();window.close()
            finally:busy=False
        def poll():
            global busy
            if busy:return
            busy=True
            js("""(()=>{let k=document.querySelector('.kidney-scene'),v=document.querySelector('.voxel-scene');return JSON.stringify({
             study:document.querySelector('.app-shell')?.dataset.studyId,ready:k?.dataset.kidneyReady==='true',
             status:document.querySelector('.kidney-status')?.dataset.segmentationState,camera:k?.dataset.camera,
             surface:k?.dataset.surfaceOverlay==='true',stoneSurface:v?.dataset.surfaceOverlay==='true',
             stoneReady:v?.dataset.voxelReady==='true',stoneCamera:v?.dataset.cameras,mode:v?.dataset.viewMode,
             cut:document.querySelector('[aria-label=\"Срез 15%\"]')?.checked,theme:document.documentElement.dataset.theme,messages:window.qaMessages||0,surfaceRequests:window.qaSurfaces||0,
             login:!!document.querySelector('.account-card'),planes:document.querySelectorAll('.plane').length,layout:document.querySelector('.viewer-grid')?.className.split(' ').pop(),
             archiveView:document.querySelector('.study-tabs .selected')?.textContent.includes('Архив'),records:document.querySelectorAll('.study-record').length,
             zipDownload:!!document.querySelector('.study-record a[href$=\"/archive\"]'),
             planeRects:[...document.querySelectorAll('.plane')].map(e=>e.getBoundingClientRect().toJSON()),
             errors:[...document.querySelectorAll('[role=alert],.error-banner')].map(e=>e.textContent)})})()""",inspect)
        timer=QTimer(window);timer.timeout.connect(poll);timer.start(800)
        QTimer.singleShot(150000,window.close);app.exec()
        assert stage=='done' and not errors,(stage,errors)
finally:
    if process:
        process.terminate()
        try:process.wait(timeout=15)
        except subprocess.TimeoutExpired:process.kill();process.wait()
    (output/'result.json').write_text(json.dumps(dict(stage=stage,checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
    from sudnext.viewer import volume_for
    if volume_for.cache_info().currsize:
        volume_for(fixture.identity)[1]._mmap.close()
    # Windows may release an mmap handle shortly after the test server exits.
    # Retry only cleanup of this fixture's own TemporaryDirectory.
    for cleanup_attempt in range(10):
        try:
            fixture.tearDown();break
        except (PermissionError,NotADirectoryError):
            if cleanup_attempt==9:raise
            import gc
            gc.collect();time.sleep(.2)
print('Clinical Qt: cached smooth surfaces, both 3D modes, cut, layouts and themes: PASS')
