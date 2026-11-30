from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
from sudnext import accounts,storage
from sudnext.archiving import archive_path
from sudnext.preferences import Preferences,read_preferences,save_preferences
from sudnext.server import app
import test_api as api_fixtures


class ReanalysisTests(unittest.TestCase):
    def setUp(self):
        api_fixtures.APITests.setUp(self)
        self.model=storage.DATA/'fixture.pt';self.model.write_bytes(b'immutable-fixture-model')
        save_preferences(Preferences(model_path=str(self.model),output_folder=str(storage.DATA/'output')))
        accounts.add_account('owner','owner@example.org','owner-fixture-password')
        accounts.add_account('stranger','stranger@example.org','stranger-fixture-password')
        with storage.database() as db:db.execute("UPDATE studies SET owner='owner' WHERE id=?",(self.identity,))
        self.owner=TestClient(app);self.stranger=TestClient(app)
        self.owner.post('/api/login',json={'username':'owner','password':'owner-fixture-password'})
        self.stranger.post('/api/login',json={'username':'stranger','password':'stranger-fixture-password'})
        self.root=storage.study_dir(self.identity)
        with zipfile.ZipFile(self.root/'input.zip','w') as archive:archive.writestr('DICOMDIR',b'fixture')
        self.original={p.relative_to(self.root).as_posix():storage.digest_file(p) for p in self.root.rglob('*') if p.is_file()}

    def tearDown(self):
        self.owner.close();self.stranger.close();api_fixtures.APITests.tearDown(self)

    def plan(self,client=None):
        response=(client or self.owner).get(self.base+'/reprocess')
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def start(self,plan=None,client=None):
        response=(client or self.owner).post(self.base+'/reprocess',json={'plan_token':(plan or self.plan(client))['plan_token']})
        self.assertEqual(response.status_code,202,response.text)
        return response.json()['id']

    def unchanged(self):
        self.assertEqual({p.relative_to(self.root).as_posix():storage.digest_file(p) for p in self.root.rglob('*') if p.is_file()},self.original)

    def test_owner_creates_independent_version_and_preserves_old_reviews(self):
        storage.review(self.identity,'right-1','confirmed',0)
        plan=self.plan();created=self.start(plan);root=storage.study_dir(created);row=storage.get_study(created)
        self.assertEqual((row['analysis_root'],row['parent_id'],row['analysis_version']),(self.identity,self.identity,2))
        self.assertEqual((row['owner'],row['requested_by'],row['state']),('owner','owner','queued'))
        self.assertEqual(storage.decisions(created),({},[]))
        self.assertEqual(storage.decisions(self.identity)[0],{'right-1':'confirmed'})
        self.assertEqual((root/'input.zip').read_bytes(),(self.root/'input.zip').read_bytes())
        options=json.loads((root/'options.json').read_text())
        self.assertEqual(Path(options['model_path']),root/'model.pt')
        self.assertEqual(storage.digest_file(root/'model.pt'),plan['model_sha256'])
        self.assertEqual(options['detection'],plan['settings']['detection'])
        self.assertEqual(len(self.owner.get('/api/studies').json()),2)
        self.unchanged()

    def test_other_user_is_denied_both_plan_and_start_and_admin_keeps_owner(self):
        plan=self.plan()
        self.assertEqual(self.stranger.get(self.base+'/reprocess').status_code,404)
        self.assertEqual(self.stranger.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']}).status_code,404)
        created=self.start(plan,self.client)
        row=storage.get_study(created)
        self.assertEqual((row['owner'],row['requested_by']),('owner','admin'))

    def test_changed_settings_or_weights_invalidate_reviewed_plan(self):
        for change in ('settings','weights'):
            with self.subTest(change=change):
                plan=self.plan()
                if change=='settings':
                    options=read_preferences();options.detection.confidence['1']=.876543;save_preferences(options)
                else:self.model.write_bytes(b'replacement-model')
                response=self.owner.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']})
                self.assertEqual(response.status_code,409,response.text)
                self.assertEqual(len(storage.studies()),1)
        self.unchanged()

    def test_queued_weights_and_options_are_pinned_and_series_is_retained(self):
        selection={'code':'S0123456789abcdef','source':'series_dialog','parent_code':'S0011223344556677'}
        storage.write_json(self.root/'selected_series.json',selection)
        created=self.start();root=storage.study_dir(created)
        weights=(root/'model.pt').read_bytes();options=(root/'options.json').read_bytes()
        self.model.write_bytes(b'new-global-model')
        settings=read_preferences();settings.detection.right.x_min=.25;save_preferences(settings)
        self.assertEqual((root/'model.pt').read_bytes(),weights)
        self.assertEqual((root/'options.json').read_bytes(),options)
        self.assertEqual(json.loads((root/'selected_series.json').read_text()),dict(selection,source='reanalysis'))
        self.assertEqual(json.loads((self.root/'selected_series.json').read_text()),selection)

    def test_duplicate_requests_and_active_family_do_not_create_extra_versions(self):
        plan=self.plan();created=self.start(plan)
        self.assertEqual(self.owner.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']}).status_code,409)
        fresh=self.plan()
        self.assertEqual(self.owner.post(self.base+'/reprocess',json={'plan_token':fresh['plan_token']}).status_code,409)
        self.assertEqual(len(storage.studies()),2)
        storage.state(created,'failed')
        third=self.start()
        self.assertEqual(storage.get_study(third)['analysis_version'],3)

    def test_branching_from_previous_version_keeps_one_family(self):
        second=self.start();storage.state(second,'failed')
        base='/api/studies/'+second+'/reprocess'
        plan=self.owner.get(base).json()
        response=self.owner.post(base,json={'plan_token':plan['plan_token']})
        self.assertEqual(response.status_code,202,response.text)
        row=storage.get_study(response.json()['id'])
        self.assertEqual((row['analysis_root'],row['parent_id'],row['analysis_version']),(self.identity,second,3))

    def test_admin_can_repeat_removed_or_archived_owner_study(self):
        self.assertEqual(self.owner.delete(self.base).status_code,200)
        self.assertEqual(self.owner.get(self.base+'/reprocess').status_code,404)
        self.assertEqual(self.client.delete(self.base).status_code,200)
        plan=self.plan(self.client);created=self.start(plan,self.client)
        self.assertEqual(storage.get_study(created)['owner'],'owner')
        self.assertTrue(archive_path(self.identity).is_file())
        self.assertIsNone(storage.get_study(created)['removed_at'])

    def test_prepared_hu_preview_is_read_only_and_replay_is_explicit(self):
        (self.root/'input.zip').unlink()
        plan=self.plan();self.assertEqual(plan['source_kind'],'prepared_HU')
        self.assertFalse(archive_path(self.identity).exists())
        created=self.start(plan)
        with zipfile.ZipFile(storage.study_dir(created)/'input.zip') as archive:
            self.assertIn('prepared/volume/hu.npy',archive.namelist())
        self.assertEqual(json.loads((storage.study_dir(created)/'reanalysis.json').read_text())['source_kind'],'prepared_HU')

    def test_running_source_missing_inputs_and_queue_limits_are_guarded(self):
        plan=self.plan()
        for state in ('queued','running','cancelling','awaiting_series','uploading'):
            storage.state(self.identity,state)
            self.assertEqual(self.owner.get(self.base+'/reprocess').status_code,409)
        storage.state(self.identity,'complete')
        for i in range(3):storage.create_study('Other job '+str(i),state='queued',owner='owner')
        self.assertEqual(self.owner.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']}).status_code,409)
        (self.root/'input.zip').unlink();(self.root/'export.json').unlink()
        self.assertEqual(self.owner.get(self.base+'/reprocess').status_code,404)

    def test_copy_failure_does_not_touch_previous_result_or_queue_partial_job(self):
        real_copy=shutil.copyfile
        def copy(source,target):
            if Path(target).name=='model.pt':raise OSError('synthetic disk failure')
            return real_copy(source,target)
        with patch('sudnext.reanalysis.shutil.copyfile',side_effect=copy):
            response=self.owner.post(self.base+'/reprocess',json={'plan_token':self.plan()['plan_token']})
        self.assertEqual(response.status_code,500,response.text)
        self.assertEqual(storage.studies()[0]['state'],'failed')
        self.assertEqual(storage.get_study(self.identity)['state'],'complete')
        self.unchanged()

    def test_concurrent_submissions_allocate_one_version(self):
        plan=self.plan()
        def submit(_):return self.owner.post(self.base+'/reprocess',json={'plan_token':plan['plan_token']}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:codes=list(pool.map(submit,range(2)))
        self.assertEqual(sorted(codes),[202,409])
        self.assertEqual(sorted(s['analysis_version'] for s in storage.studies()),[1,2])
