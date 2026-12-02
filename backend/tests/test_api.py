import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from io import BytesIO
from PIL import Image
from unittest.mock import patch,MagicMock
import numpy as np
from fastapi.testclient import TestClient
from sudnext import accounts, storage
from sudnext.core.models import AnalysisResult
from sudnext.core.analysis import analyze
from sudnext.server import app
from sudnext.viewer import volume_for
from test_core import fixture,geometry


class APITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=storage.DATA
        storage.DATA=Path(self.tmp.name);storage.initialize();accounts.initialize()
        accounts.add_account('admin',None,'synthetic-test-password',admin=True)
        self.identity,root=storage.create_study('Synthetic unit test',state='complete')
        volume,findings=fixture();g=geometry()
        kidneys,stones,masks,warnings=analyze(volume,g,findings)
        export=root/'export';(export/'volume').mkdir(parents=True)
        np.save(export/'volume/hu.npy',volume)
        storage.write_json(export/'geometry/geometry.json',dict(canonical_volume=dict(
            path='volume/hu.npy',shape_zyx=list(volume.shape),index_xyz_to_lps=g.affine)))
        storage.write_json(root/'export.json',dict(path='export'))
        self.result=AnalysisResult(study_id=self.identity,patient_id='SYNTHETIC',study_date='20261128',series='fixture',
            shape_zyx=g.shape_zyx,spacing_xyz_mm=tuple(g.spacing_xyz),index_xyz_to_lps=g.affine,
            source_digest='test',model_sha256='test',findings=findings,kidneys=kidneys,stones=stones,
            warnings=warnings,timings_seconds={'total':0})
        storage.write_json(root/'run/result.json',self.result.model_dump(mode='json'))
        for key,value in masks.items():
            (root/'run/masks').mkdir(exist_ok=True)
            np.save(root/'run/masks'/f'{key}.npy',value)
        self.client=TestClient(app)
        response=self.client.post('/api/login',json=dict(username='admin',password='synthetic-test-password'))
        self.assertEqual(response.status_code,200)
        self.base=f'/api/studies/{self.identity}'
    def tearDown(self):
        self.client.close();volume_for.cache_clear();storage.DATA=self.old;self.tmp.cleanup()
    def test_users_cannot_list_or_open_another_users_studies(self):
        other = TestClient(app)
        try:
            self.assertEqual(other.get(self.base+'/report.pdf').status_code,401)
            self.assertEqual(other.post('/api/register',json=dict(
                username='other',email='other@example.org',password='other-fixture-password',
                consent=True)).status_code,201)
            self.assertEqual(other.post('/api/login',json=dict(
                username='other',password='other-fixture-password')).status_code,200)
            self.assertEqual(other.get('/api/studies').json(),[])
            for url in ('','/report.pdf','/image/coronal/15','/meshes/right-1','/voxels/right-1','/log','/archive'):
                self.assertEqual(other.get(self.base+url).status_code,404,url)
            self.assertEqual(other.get('/api/admin/users').status_code,403)
            own, _ = storage.create_study('Owned fixture',state='complete',owner='other')
            self.assertEqual(other.delete('/api/studies/'+own).status_code,200)
            self.assertEqual(other.get('/api/studies').json(),[])
            self.assertIsNotNone(storage.get_study(own)['archived_at'])
        finally:
            other.close()

    def test_administrator_reset_revokes_session_and_token_is_single_use(self):
        accounts.add_account('other','other@example.org','other-fixture-password')
        other = TestClient(app)
        try:
            self.assertEqual(other.post('/api/login',json=dict(
                username='other',password='other-fixture-password')).status_code,200)
            response=self.client.post('/api/admin/users/other/reset-password')
            self.assertEqual(response.status_code,200)
            token=response.json()['reset_path'].split('=',1)[1]
            self.assertEqual(other.get('/api/me').status_code,401)
            payload=dict(token=token,password='replacement-fixture-password')
            self.assertEqual(other.post('/api/password/reset',json=payload).status_code,200)
            self.assertEqual(other.post('/api/password/reset',json=payload).status_code,400)
        finally:
            other.close()

    def test_reset_requires_new_password_without_granting_access(self):
        accounts.add_account('other','other@example.org','other-fixture-password')
        self.client.post('/api/admin/users/other/reset-password')
        other=TestClient(app)
        try:
            challenge=other.post('/api/login',json=dict(username='other',password='other-fixture-password'))
            self.assertTrue(challenge.json()['requires_password_change'])
            self.assertEqual(other.get('/api/studies').status_code,401)
            self.assertEqual(other.post('/api/password/reset',json=dict(token=challenge.json()['reset_token'],password='replacement-fixture-password')).status_code,200)
            self.assertEqual(other.post('/api/login',json=dict(username='other',password='other-fixture-password')).status_code,401)
            self.assertIn('username',other.post('/api/login',json=dict(username='other',password='replacement-fixture-password')).json())
        finally:other.close()

    def test_duplicate_login_email_and_account_deletion_removes_studies(self):
        payload=dict(username='other',email='other@example.org',password='other-fixture-password',consent=True)
        self.assertEqual(self.client.post('/api/admin/users',json=payload).status_code,201)
        self.assertEqual(self.client.post('/api/register',json=payload).status_code,409)
        own,_=storage.create_study('Owned',state='complete',owner='other')
        self.assertEqual(self.client.get('/api/admin/users').json()[1]['study_count'],1)
        self.assertEqual(self.client.delete('/api/admin/users/other').status_code,400)
        self.assertEqual(self.client.delete('/api/admin/users/other',headers={'X-Confirm-Delete':'other'}).status_code,200)
        with self.assertRaises(KeyError):storage.get_study(own)
        self.assertEqual(self.client.get('/api/studies').status_code,200)

    def test_email_reset_uses_configured_url_and_revokes_old_password(self):
        accounts.add_account('other','other@example.org','other-fixture-password')
        with patch.dict('os.environ',dict(SUDNEXT_SMTP_HOST='smtp.example.org',SUDNEXT_SMTP_USER='sender@example.org',SUDNEXT_SMTP_PASSWORD='test-only',SUDNEXT_PUBLIC_URL='http://127.0.0.1:8093')):
            with patch.object(accounts.smtplib,'SMTP_SSL') as smtp:
                response=self.client.post('/api/password/forgot',json={'email':'other@example.org'})
                self.assertEqual(response.status_code,202)
                message=smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
                self.assertIn('http://127.0.0.1:8093/#reset=',message.get_content())
                self.assertNotIn('other-fixture-password',message.get_content())

    def test_admin_archives_without_purging_derived_paths_and_reprocesses(self):
        root=storage.study_dir(self.identity)
        with zipfile.ZipFile(root/'input.zip','w') as archive:archive.writestr('DICOMDIR',b'fixture')
        expected=(root/'input.zip').read_bytes()
        (root/'unusual_import_folder').mkdir()
        self.assertEqual(self.client.delete(self.base).status_code,200)
        self.assertTrue(root.exists())
        self.assertIsNotNone(storage.get_study(self.identity)['archived_at'])
        self.assertEqual(self.client.get(self.base+'/archive').content,expected)
        plan=self.client.get(self.base+'/reprocess').json()
        again=self.client.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']})
        self.assertEqual(again.status_code,202)
        self.assertEqual((storage.study_dir(again.json()['id'])/'input.zip').read_bytes(),expected)

    def test_prepared_study_without_original_archive_is_preserved(self):
        self.assertEqual(self.client.delete(self.base).status_code,200)
        from sudnext.archiving import archive_path
        self.assertEqual(self.client.get(self.base+'/archive').status_code,200)
        with zipfile.ZipFile(archive_path(self.identity)) as archive:
            self.assertIn('sudnext-export.json',archive.namelist())
            self.assertIn('prepared/volume/hu.npy',archive.namelist())

    def test_series_choice_validates_state_and_identifier(self):
        storage.write_json(storage.study_dir(self.identity)/'series_candidates.json',[dict(code='V001')])
        self.assertEqual(self.client.post(self.base+'/series',json={'code':'V001'}).status_code,409)
        storage.state(self.identity,'awaiting_series')
        self.assertEqual(self.client.post(self.base+'/series',json={'code':'../bad'}).status_code,400)
        self.assertEqual(self.client.post(self.base+'/series',json={'code':'V001'}).status_code,202)
        self.assertEqual(storage.get_study(self.identity)['state'],'queued')

    def test_disabled_series_cannot_be_selected_through_api(self):
        storage.write_json(storage.study_dir(self.identity)/'series_candidates.json',
                           [dict(code='V001',eligible=False,native_fallback=True)])
        storage.state(self.identity,'awaiting_series')
        response=self.client.post(self.base+'/series',json={'code':'V001'})
        self.assertEqual(response.status_code,400)
        self.assertEqual(storage.get_study(self.identity)['state'],'awaiting_series')
        self.assertFalse((storage.study_dir(self.identity)/'selected_series.json').exists())

    def test_kidney_surfaces_and_cut_stone_keep_lps_geometry(self):
        response=self.client.get(self.base+'/kidneys/right')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['envelope']['vertices'])
        self.assertEqual(response.json()['threshold_hu'],160)
        self.assertTrue(response.json()['dense']['vertices'])
        full=self.client.get(self.base+'/meshes/right-1').json()
        cut=self.client.get(self.base+'/meshes/right-1?cut=true').json()
        self.assertEqual(cut['cut_fraction'],.15)
        full_bounds=np.array(full['vertices']);cut_bounds=np.array(cut['vertices'])
        np.testing.assert_allclose(full_bounds.min(0),cut_bounds.min(0),atol=.0001)
        self.assertTrue(np.all(cut_bounds.max(0)<full_bounds.max(0)))
        original=np.load(storage.study_dir(self.identity)/'run/masks/right-1.npy')
        self.assertEqual(int((original>160).sum()),48)

    def test_result_and_three_physical_projections(self):
        response=self.client.get(self.base)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['result']['stones'][0]['metrics']['volume_mm3'],288)
        for plane,index in (('coronal',15),('axial',26),('sagittal',20)):
            response=self.client.get(self.base+f'/image/{plane}/{index}?stone=right-1')
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.content.startswith(b'\x89PNG'))
    def test_outside_voxel_and_incomplete_result(self):
        self.assertEqual(self.client.get(self.base+'/voxel?x=10000&y=1&z=1').status_code,400)
        storage.state(self.identity,'running')
        self.assertEqual(self.client.get(self.base+'/meshes/right-1').status_code,409)
        self.assertEqual(self.client.get(self.base+'/voxels/right-1').status_code,409)

    def test_voxel_api_returns_original_hu_with_physical_geometry(self):
        import base64
        root=storage.study_dir(self.identity)
        path=root/'run/masks/right-1.npy';original=path.read_bytes()
        response=self.client.get(self.base+'/voxels/right-1')
        self.assertEqual(response.status_code,200,response.text[:200])
        data=response.json();values=np.frombuffer(base64.b64decode(data['hu']),dtype='<f4').reshape(data['shape_zyx'])
        self.assertEqual(data['source_voxel_count'],48)
        np.testing.assert_array_equal(values,np.load(path))
        self.assertEqual(data['extent_xyz_mm'],[4,8,9])
        self.assertEqual(data['index_xyz_to_lps'],[list(r) for r in geometry().affine])
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(self.client.get(self.base+'/voxels/unknown-stone').status_code,404)
    def test_review_and_multiple_undo_do_not_toggle_last_undo(self):
        for revision,status in ((0,'confirmed'),(1,'excluded')):
            self.assertEqual(self.client.post(self.base+'/reviews',json=dict(stone_id='right-1',status=status,revision=revision)).status_code,200)
        self.assertEqual(self.client.post(self.base+'/undo',json={'revision':2}).status_code,200)
        self.assertEqual(self.client.get(self.base).json()['decisions']['right-1'],'confirmed')
        self.assertEqual(self.client.post(self.base+'/undo',json={'revision':3}).status_code,200)
        self.assertEqual(self.client.get(self.base).json()['decisions']['right-1'],'unreviewed')
        self.assertEqual(self.client.post(self.base+'/undo',json={'revision':4}).status_code,400)
    def test_conflict_unknown_stone_and_cross_origin(self):
        payload=dict(stone_id='right-1',status='confirmed',revision=0)
        self.assertEqual(self.client.post(self.base+'/reviews',json=payload).status_code,200)
        self.assertEqual(self.client.post(self.base+'/reviews',json=payload).status_code,409)
        payload.update(stone_id='not-existing',revision=1)
        self.assertEqual(self.client.post(self.base+'/reviews',json=payload).status_code,404)
        self.assertEqual(self.client.post(self.base+'/reviews',json=payload,headers={'Origin':'https://elsewhere.invalid'}).status_code,403)
    def test_report_and_model_use_same_mass(self):
        response=self.client.get(self.base+'/report.pdf')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.content.startswith(b'%PDF'))
        table=self.client.get(self.base+'/laser/right-1').json()
        self.assertAlmostEqual(table['mass_g'],self.result.stones[0].metrics.mass_g)
    def test_mesh_is_in_same_lps_frame(self):
        response=self.client.get(self.base+'/meshes/right-1')
        self.assertEqual(response.status_code,200)
        points=np.array(response.json()['vertices'])
        np.testing.assert_allclose(points.min(axis=0),geometry().to_lps(np.array([18,14,25])-.5),atol=.0001)
        np.testing.assert_allclose(points.max(axis=0),geometry().to_lps(np.array([22,18,28])-.5),atol=.0001)

    def test_png_and_jpeg_exports_keep_internal_lossless_images(self):
        root=storage.study_dir(self.identity);path=root/'export/images/coronal/fixture_cor_20.png'
        path.parent.mkdir(parents=True);Image.new('L',(16,16),150).save(path)
        original=path.read_bytes()
        for format,signature in [('png',b'\x89PNG'),('jpg',b'\xff\xd8')]:
            response=self.client.get(self.base+'/images.zip?format='+format)
            self.assertEqual(response.status_code,200,response.text[:200] if response.status_code!=200 else '')
            with zipfile.ZipFile(BytesIO(response.content)) as archive:
                image=next(n for n in archive.namelist() if n.endswith('.'+format))
                self.assertTrue(archive.read(image).startswith(signature))
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(self.client.get(self.base+'/images.zip?format=exe').status_code,400)


if __name__=='__main__': unittest.main()
