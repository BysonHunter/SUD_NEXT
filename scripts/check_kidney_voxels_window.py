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

output=ROOT/'data/verification/kidney-experiment';output.mkdir(parents=True,exist_ok=True)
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
        def inspect(raw):
            global busy,stage
            try:
                s=json.loads(raw)
                if time.monotonic()-started>100:raise RuntimeError('Timeout: '+stage)
                if s['errors']:raise RuntimeError(str(s['errors']))
                if stage=='open' and s.get('study'):
                    js("[...document.querySelectorAll('.viewer-toolbar .segmented button')][1].click()")
                    stage='default'
                elif stage=='default' and s['ready'] and s['status']=='right:available':
                    assert s['side']=='right',s
                    window.grab().save(str(output/'pink-default.png'));checks['default_enabled']=s
                    js("document.querySelector('.kidney-scene canvas').dataset.qa='retained'; document.querySelectorAll('.volume-tools input[type=checkbox]')[0].click()")
                    stage='base'
                elif stage=='base' and s['ready']:
                    if s['status']!='disabled':return
                    assert s['side']=='right' and s['status']=='disabled',s
                    assert s['retained'] and s['camera']==checks['default_enabled']['camera'],s
                    window.grab().save(str(output/'pink-context.png'));checks['baseline']=s
                    js("document.querySelector('.kidney-scene canvas').dataset.qa='retained'; document.querySelectorAll('.volume-tools input[type=checkbox]')[0].click()")
                    stage='experiment'
                elif stage=='experiment' and s['status']=='right:available':
                    assert s['retained'] and s['camera']==checks['baseline']['camera'],s
                    window.grab().save(str(output/'pink-experiment.png'));checks['experiment']=s
                    js("document.querySelectorAll('.volume-tools input[type=checkbox]')[1].click();document.documentElement.dataset.theme='light'")
                    stage='dense'
                elif stage=='dense' and s['theme']=='light' and not s['dense']:
                    assert s['retained'] and s['camera']==checks['baseline']['camera'],s
                    window.grab().save(str(output/'pink-light.png'));checks['dense_toggle']=s
                    js("[...document.querySelectorAll('.viewer-toolbar .segmented button')][2].click()")
                    stage='stone'
                elif stage=='stone' and s['stoneReady']:
                    window.grab().save(str(output/'stone-voxels.png'));checks['stone']=s
                    stage='done';timer.stop();window.close()
            except Exception as exc:errors.append(repr(exc));timer.stop();window.close()
            finally:busy=False
        def poll():
            global busy
            if busy:return
            busy=True
            js("""(()=>{let k=document.querySelector('.kidney-scene'),c=k?.querySelector('canvas');return JSON.stringify({
             study:document.querySelector('.app-shell')?.dataset.studyId,ready:k?.dataset.kidneyReady==='true',
             side:k?.dataset.activeSide,status:document.querySelector('.kidney-status')?.dataset.segmentationState,
             camera:k?.dataset.camera,retained:c?.dataset.qa==='retained',theme:document.documentElement.dataset.theme,
             dense:document.querySelectorAll('.volume-tools input[type=checkbox]')[1]?.checked,
             stoneReady:document.querySelector('.voxel-scene')?.dataset.voxelReady==='true',
             errors:[...document.querySelectorAll('[role=alert],.error-banner')].map(e=>e.textContent)})})()""",inspect)
        timer=QTimer(window);timer.timeout.connect(poll);timer.start(800)
        QTimer.singleShot(110000,window.close);app.exec()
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
    fixture.tearDown()
print('Native Qt pink voxel scene, experiment, retained camera, dense toggle, stone shader: PASS')
