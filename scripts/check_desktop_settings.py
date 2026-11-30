"""Exercise real Qt settings + HTTP persistence and Native folder -> YOLO workflow.

Uses a separate temporary desktop profile, synthetic DICOM and localhost:8094.
Never reads or changes user accounts, preferences or studies of the main app.
"""
import argparse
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
from PySide6.QtWidgets import QApplication,QDialogButtonBox
from sudnext.config import ROOT
from sudnext.desktop import Window
from sudnext.desktop_settings import SettingsDialog
from sudnext.desktop_series import SeriesDialog

sys.path.insert(0,str(ROOT/'backend/tests'))
from test_dicom_selection import indexed_fixture

parser=argparse.ArgumentParser();parser.add_argument('--no-native',action='store_true');args=parser.parse_args()
output=ROOT/('data/verification/desktop-fallback' if args.no_native else 'data/verification/desktop-settings');output.mkdir(parents=True,exist_ok=True)
url='http://127.0.0.1:8094'
probe=socket.socket();probe.bind(('127.0.0.1',8094));probe.close()
errors=[];checks={}
with tempfile.TemporaryDirectory(prefix='sudnext-settings-qa-') as temporary:
    root=Path(temporary);source=indexed_fixture(root,descriptions=['Plain abdomen','Venous abdomen','Arterial abdomen'] if args.no_native else None)
    token=secrets.token_urlsafe(32);password=secrets.token_urlsafe(24)
    env=dict(os.environ,SUDNEXT_DESKTOP_TOKEN=token,SUDNEXT_DATA=str(root/'profile'),
             PYTHONPATH=str(ROOT/'backend/src'),PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1',
             OMP_NUM_THREADS='2',MKL_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2',MPLBACKEND='Agg',
             YOLO_CONFIG_DIR=str(root/'yolo'),MPLCONFIGDIR=str(root/'matplotlib'))
    with (output/'server.log').open('wb') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','sudnext.server:app','--host','127.0.0.1','--port','8094','--no-access-log'],
            env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        try:
            for attempt in range(100):
                try:
                    request=urllib.request.Request(url+'/api/desktop/session',data=b'',method='POST',headers={'X-Desktop-Token':token})
                    with urllib.request.urlopen(request,timeout=1) as response:cookie=response.headers['Set-Cookie'].split(';',1)[0]
                    break
                except OSError:time.sleep(.15)
            else:raise RuntimeError('QA backend did not start')
            app=QApplication(sys.argv[:1]);window=Window(url,output/'web-profile',cookie,
                                                      smoke_output=str(output/'import-native.png'))
            window.showMaximized()
            # API bootstrap requires the real native local profile. Use a fresh,
            # random QA password; do not persist it in a file or test output.
            window.api('desktop/admin',{'password':password})
            window.api('login',{'username':'admin','password':password})
            window.refresh_preferences()
            selection_phase=0

            def retry_import():
                try:
                    assert window.api('studies')==[]
                    checks['cancelled_before_upload']=True
                    window.import_folder(str(source))
                except Exception as exc:errors.append(repr(exc));window.close()

            def check_series_choice():
                global selection_phase
                dialog=app.activeModalWidget()
                if not isinstance(dialog,SeriesDialog):return
                try:
                    assert dialog.table.rowCount()==3
                    if selection_phase==0:
                        selection_phase=1
                        dialog.reject();QTimer.singleShot(400,retry_import);return
                    row=next(i for i,c in enumerate(dialog.candidates) if c['description']=='Venous abdomen')
                    dialog.table.selectRow(row)
                    checks['chosen_code']=dialog.selected_code()
                    dialog.grab().save(str(output/'series-choice.png'))
                    selection_phase=2;series_poll.stop()
                    dialog.buttons.button(QDialogButtonBox.Open).click()
                    checks['native_absent_dialog_shown']=True
                except Exception as exc:
                    errors.append(repr(exc));dialog.reject();window.close()

            series_poll=QTimer(window);series_poll.timeout.connect(check_series_choice)
            if args.no_native:series_poll.start(120)

            def check_admin():
                try:
                    dialog=app.activeModalWidget();assert isinstance(dialog,SettingsDialog)
                    assert len(dialog.detection_fields)==14
                    spin=dialog.detection_fields['right_x_min'];before=spin.value();spin.stepUp()
                    assert abs(spin.value()-before-.000001)<1e-12
                    checks['coordinate_step']=spin.singleStep();checks['coordinate_value']=spin.value()
                    dialog.detection_fields['confidence_2'].setValue(.456789)
                    dialog.count.setValue(6);dialog.fields['dicom_input'].setText(str(source))
                    dialog.grab().save(str(output/'admin-settings.png'))
                    from PySide6.QtWidgets import QScrollArea
                    scroll=dialog.findChild(QScrollArea)
                    scroll.ensureWidgetVisible(dialog.detection_fields['left_z_max'])
                    dialog.grab().save(str(output/'admin-regions.png'))
                    dialog.commit()
                except Exception as exc:
                    errors.append(repr(exc));dialog.reject()

            def check_readonly():
                try:
                    dialog=app.activeModalWidget();assert isinstance(dialog,SettingsDialog)
                    assert not dialog.detection_fields
                    dialog.grab().save(str(output/'local-settings.png'));dialog.reject()
                    checks['local_profile_no_detection_fields']=True
                except Exception as exc:
                    errors.append(repr(exc));dialog.reject()

            def execute():
                try:
                    QTimer.singleShot(500,check_admin);window.open_settings()
                    persisted=window.api('settings')['settings']
                    assert persisted['detection']['confidence']['2']==.456789
                    assert persisted['detection']['right']['x_min']==checks['coordinate_value']
                    assert persisted['image_count']==6
                    checks['saved_via_api']=True
                    window.cookie=cookie;window.refresh_preferences()
                    QTimer.singleShot(500,check_readonly);window.open_settings()
                    window.import_folder(str(source))
                except Exception as exc:
                    errors.append(repr(exc));window.close()
            QTimer.singleShot(2000,execute);QTimer.singleShot(150000,window.close)
            app.exec()
            study=json.loads((output/'import-native.json').read_text(encoding='utf-8'))
            assert study['state']=='complete',study
            work=root/'profile/studies'/study['id']
            inventory=json.loads((work/'dicom_inventory.json').read_text(encoding='utf-8'))
            assert inventory['image_headers_read']==6,inventory
            assert study['result']['series']==('Venous abdomen' if args.no_native else 'Native synthetic')
            provenance=json.loads((work/'run/provenance.json').read_text(encoding='utf-8'))
            assert provenance['settings']['detection']['confidence']['2']==.456789
            if args.no_native:
                assert provenance['dicom_selection']['code']==checks['chosen_code']
                assert provenance['dicom_selection']['source']=='desktop_dialog'
                assert checks['cancelled_before_upload'] and checks['native_absent_dialog_shown']
            checks.update(real_yolo_import_complete=True,series=study['result']['series'],
                          image_headers_loaded=inventory['image_headers_read'],
                          all_series=len(inventory['series_catalog']),shape=study['result']['shape_zyx'])
        finally:
            process.terminate()
            try:process.wait(timeout=20)
            except subprocess.TimeoutExpired:process.kill();process.wait()
(output/'result.json').write_text(json.dumps(dict(checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
if errors:raise SystemExit(str(errors))
print('Real Qt settings, admin-only controls and selected-series -> YOLO workflow: PASS',checks)
