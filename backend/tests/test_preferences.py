import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sudnext import accounts,storage
from sudnext.core.models import Finding
from sudnext.inference import accepted
from sudnext.preferences import Preferences,DetectionSettings,job_preferences,read_preferences,save_preferences
from sudnext.server import app


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.data=patch.object(storage,'DATA',self.root/'data');self.data.start()
        storage.initialize();accounts.initialize()
        self.model=self.root/'model.pt';self.model.write_bytes(b'checkpoint-fixture')
        self.value=Preferences(model_path=str(self.model),output_folder=str(self.root/'output'))
        self.env=patch.dict(os.environ,{'SUDNEXT_DESKTOP_TOKEN':'test-launcher-only'});self.env.start()
        accounts.add_account('admin',None,'fixture-password-long',admin=True)
        self.client=TestClient(app);self.client.post('/api/login',json={'username':'admin','password':'fixture-password-long'})

    def tearDown(self):
        self.client.close();self.env.stop();self.data.stop();self.tmp.cleanup()

    def test_admin_precision_persistence_and_immutable_job_options(self):
        payload=self.value.model_dump();payload['detection']['right']['x_min']=.2109385
        payload['detection']['confidence']['2']=.456789
        response=self.client.put('/api/settings',json=payload)
        self.assertEqual(response.status_code,200,response.text)
        stored=read_preferences();self.assertEqual(stored.detection.right.x_min,.2109385)
        self.assertEqual(stored.detection.confidence['2'],.456789)
        identity,root=storage.create_study('Queued immutable options')
        original=job_preferences(root)
        payload['detection']['confidence']['2']=.999999
        self.assertEqual(self.client.put('/api/settings',json=payload).status_code,200)
        self.assertEqual(job_preferences(root),original)
        self.assertNotEqual(read_preferences().detection,original.detection)
        self.assertTrue(self.client.get('/api/settings').json()['can_edit_detection'])

    def test_desktop_normal_and_other_admin_cannot_change_detection(self):
        save_preferences(self.value)
        for name,role in [('reader',False),('manager',True),('desktop',True)]:
            accounts.add_account(name,None,'fixture-password-long',admin=role)
            with TestClient(app) as other:
                other.post('/api/login',json={'username':name,'password':'fixture-password-long'})
                response=other.get('/api/settings')
                self.assertEqual(response.status_code,200)
                self.assertFalse(response.json()['can_edit_detection'])
                payload=response.json()['settings'];payload['theme']='light'
                self.assertEqual(other.put('/api/settings',json=payload).status_code,200)
                payload['detection']['left']['x_min']+=.000001
                self.assertEqual(other.put('/api/settings',json=payload).status_code,403)
        self.assertEqual(read_preferences().detection,self.value.detection)

    def test_web_admin_has_no_desktop_settings_api(self):
        with patch.dict(os.environ,{'SUDNEXT_DESKTOP_TOKEN':''}):
            self.assertEqual(self.client.get('/api/settings').status_code,403)
            self.assertEqual(self.client.put('/api/settings',json=self.value.model_dump()).status_code,403)
            self.assertEqual(self.client.post('/api/desktop/admin',json={'password':'fixture-password-long'}).status_code,403)

    def test_legacy_admin_login_name_alone_does_not_grant_detection_access(self):
        with storage.database() as db:db.execute("UPDATE accounts SET admin=0 WHERE username='admin'")
        self.assertEqual(self.client.get('/api/me').json()['username'],'admin')
        self.assertFalse(self.client.get('/api/settings').json()['can_edit_detection'])
        self.assertEqual(self.client.get('/api/desktop/admin-state').json(),{'exists':True,'available':False})
        payload=self.value.model_dump();payload['detection']['confidence']['2']=.456789
        self.assertEqual(self.client.put('/api/settings',json=payload).status_code,403)
        # A deliberate local role repair takes effect for the existing session.
        with storage.database() as db:db.execute("UPDATE accounts SET admin=1 WHERE username='admin'")
        self.assertTrue(self.client.get('/api/settings').json()['can_edit_detection'])
        self.assertTrue(self.client.get('/api/desktop/admin-state').json()['available'])

    def test_invalid_regions_thresholds_and_paths_are_rejected(self):
        save_preferences(self.value)
        for key,new in [('x_min',.9),('z_min',-.1),('z_max',1.1)]:
            payload=self.value.model_dump();payload['detection']['right'][key]=new
            self.assertEqual(self.client.put('/api/settings',json=payload).status_code,422)
        for new in [1.000001,-.000001]:
            payload=self.value.model_dump();payload['detection']['confidence']['1']=new
            self.assertEqual(self.client.put('/api/settings',json=payload).status_code,422)
        payload=self.value.model_dump();payload['detection']['confidence'].pop('5')
        self.assertEqual(self.client.put('/api/settings',json=payload).status_code,422)
        payload=self.value.model_dump();payload['model_path']=str(self.root/'missing.pt')
        self.assertEqual(self.client.put('/api/settings',json=payload).status_code,422)
        with self.assertRaises(ValidationError):DetectionSettings.model_validate({'right':{'x_min':float('nan'),'x_max':1,'z_min':0,'z_max':1}})
        self.assertEqual(read_preferences(),self.value)

    def test_reserved_names_and_bootstrap_once(self):
        with storage.database() as db:db.execute("DELETE FROM accounts WHERE username='admin'")
        for name in ['admin','desktop']:
            response=self.client.post('/api/register',json={'username':name,'email':name+'@example.org','password':'fixture-password-long','consent':True})
            self.assertEqual(response.status_code,409)
        response=self.client.post('/api/desktop/session',headers={'X-Desktop-Token':'test-launcher-only'})
        self.assertEqual(response.status_code,200)
        self.assertFalse(self.client.get('/api/desktop/admin-state').json()['exists'])
        self.assertEqual(self.client.post('/api/desktop/admin',json={'password':'new-admin-fixture-password'}).status_code,201)
        self.assertEqual(self.client.post('/api/desktop/admin',json={'password':'other-fixture-password'}).status_code,409)
        self.assertEqual(self.client.post('/api/login',json={'username':'admin','password':'new-admin-fixture-password'}).status_code,200)
        self.assertTrue(self.client.get('/api/settings').json()['can_edit_detection'])

    def test_upload_snapshots_settings_before_it_is_queued(self):
        save_preferences(self.value)
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as archive:archive.writestr('fixture',b'test')
        response=self.client.post('/api/studies',content=buffer.getvalue(),headers={'X-Filename':'fixture.zip','Content-Type':'application/zip'})
        self.assertEqual(response.status_code,202,response.text)
        root=storage.study_dir(response.json()['id'])
        self.assertEqual(job_preferences(root),self.value)

    def test_native_dialog_choice_header_is_bounded_and_desktop_only(self):
        save_preferences(self.value)
        headers={'X-Filename':'fixture.zip','Content-Type':'application/zip','X-Dicom-Series':'S0123456789abcdef'}
        response=self.client.post('/api/studies',content=b'zip-fixture',headers=headers)
        self.assertEqual(response.status_code,202,response.text)
        selection=json.loads((storage.study_dir(response.json()['id'])/'selected_series.json').read_text())
        self.assertEqual(selection['code'],headers['X-Dicom-Series'])
        self.assertEqual(selection['source'],'desktop_dialog')
        headers['X-Dicom-Series']='../unsafe'
        self.assertEqual(self.client.post('/api/studies',content=b'zip-fixture',headers=headers).status_code,400)
        with patch.dict(os.environ,{'SUDNEXT_DESKTOP_TOKEN':''}):
            self.assertEqual(self.client.post('/api/studies',content=b'zip-fixture',headers=headers).status_code,403)

    def test_each_class_confidence_and_changed_center_regions_reach_filter(self):
        settings=DetectionSettings()
        for class_id in range(6):
            side='left' if class_id in (0,3) else 'right'
            region=getattr(settings,side)
            d=Finding(layer=20,class_id=class_id,x=(region.x_min+region.x_max)/2,
                      y=1-(region.z_min+region.z_max)/2,width=.9,height=.9,confidence=.65)
            self.assertTrue(accepted(d,config=settings))  # corners may be outside; the center is the criterion
            raised=settings.model_copy(deep=True);raised.confidence[str(class_id)]=.650001
            self.assertFalse(accepted(d,config=raised))
            moved=settings.model_copy(deep=True)
            moved.right.x_min=.05;moved.right.x_max=.1;moved.left.x_min=.8;moved.left.x_max=.9
            self.assertFalse(accepted(d,config=moved))
            self.assertTrue(accepted(d,center_gate=False,config=moved))
