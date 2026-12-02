"""Access, retention, recovery and permanent deletion of managed studies."""
import io
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from fastapi.testclient import TestClient
from sudnext import accounts, storage, lifecycle, chunked_upload as cu
from sudnext.server import app


class StudyLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=storage.DATA
        storage.DATA=Path(self.tmp.name);storage.initialize();accounts.initialize()
        self.clients={}
        for name in ('admin','alice','bob'):
            accounts.add_account(name,None if name=='admin' else f'{name}@example.org','test-password-123',admin=name=='admin')
            c=TestClient(app);self.clients[name]=c
            self.assertEqual(c.post('/api/login',json={'username':name,'password':'test-password-123'}).status_code,200)
        self.admin,self.alice,self.bob=(self.clients[n] for n in ('admin','alice','bob'))
        self.a=self.make_study('alice');self.b=self.make_study('bob')

    def tearDown(self):
        for c in self.clients.values():c.close()
        storage.DATA=self.old;self.tmp.cleanup()

    def make_study(self,owner,state='failed'):
        identity,root=storage.create_study('Тест КТ.zip',state=state,owner=owner)
        with zipfile.ZipFile(root/'input.zip','w') as archive:archive.writestr('DICOMDIR',b'fixture')
        (root/'derived.bin').write_bytes(b'keep me')
        storage.review(identity,'stone','confirmed',0)
        return identity

    def path(self,identity=None):return '/api/studies/'+(identity or self.a)
    def delete_account(self,name='alice'):return self.admin.delete('/api/admin/users/'+name,headers={'X-Confirm-Delete':name})

    def test_owner_and_admin_download_exact_bytes_foreign_user_denied(self):
        expected=(storage.study_dir(self.a)/'input.zip').read_bytes()
        for c in (self.alice,self.admin):
            r=c.get(self.path()+'/archive');self.assertEqual(r.status_code,200,r.text if r.status_code!=200 else '')
            self.assertEqual(r.content,expected);self.assertEqual(r.headers['cache-control'],'no-store')
            self.assertIn('filename*=',r.headers['content-disposition'])
            partial=c.get(self.path()+'/archive',headers={'Range':'bytes=0-9'})
            self.assertEqual(partial.status_code,206);self.assertEqual(partial.content,expected[:10])
        self.assertEqual(self.bob.get(self.path()+'/archive').status_code,404)

    def test_archive_restore_and_isolation(self):
        self.assertEqual(self.bob.post(self.path()+'/archive').status_code,404)
        self.assertEqual(self.alice.post(self.path()+'/archive').status_code,200)
        row=storage.get_study(self.a);self.assertEqual(row['state'],'failed');self.assertTrue(row['archived_at'])
        self.assertEqual(self.alice.get('/api/studies').json(),[])
        self.assertEqual([r['id'] for r in self.alice.get('/api/studies?include_archived=true').json()],[self.a])
        self.assertEqual(self.alice.get(self.path()).status_code,200)
        self.assertTrue((storage.study_dir(self.a)/'derived.bin').is_file())
        self.assertEqual(storage.decisions(self.a)[0],{'stone':'confirmed'})
        self.assertEqual(self.bob.post(self.path()+'/restore').status_code,404)
        self.assertEqual(self.alice.post(self.path()+'/restore').status_code,200)
        self.assertIsNone(storage.get_study(self.a)['archived_at'])
        self.assertEqual(len(self.alice.get('/api/studies').json()),1)

    def test_legacy_archive_download_but_no_false_restore(self):
        from sudnext.archiving import retain_source,purge_derived
        expected=(storage.study_dir(self.a)/'input.zip').read_bytes()
        retain_source(self.a);purge_derived(self.a)
        with storage.database() as db:db.execute("UPDATE studies SET state='archived',archived_at=? WHERE id=?",(storage.now(),self.a))
        self.assertEqual(self.alice.get(self.path()+'/archive').content,expected)
        self.assertEqual(self.alice.post(self.path()+'/restore').status_code,409)
        self.assertEqual(self.bob.get(self.path()+'/archive').status_code,404)

    def test_delete_user_removes_studies_reviews_sources_sessions_and_uploads(self):
        from sudnext.archiving import retain_source
        retain_source(self.a)
        self.assertEqual(self.alice.post(self.path()+'/archive').status_code,200)
        pending=self.alice.post('/api/uploads/init',json={'name':'pending.zip','size':1024}).json()['id']
        other=self.bob.post('/api/uploads/init',json={'name':'bob.zip','size':1024}).json()['id']
        payload=b'a'*1024
        self.assertEqual(self.alice.put(f'/api/uploads/{pending}/chunks/0',content=payload,headers={'X-Chunk-SHA256':hashlib.sha256(payload).hexdigest()}).status_code,200)
        with storage.database() as db:accounts.issue_reset(db,'alice')
        self.assertEqual(self.admin.delete('/api/admin/users/alice').status_code,400)
        self.assertEqual(self.bob.delete('/api/admin/users/alice',headers={'X-Confirm-Delete':'alice'}).status_code,403)
        self.assertEqual(self.delete_account().status_code,200)
        for category,id_ in [('studies',self.a),('archive',self.a),('chunk_uploads',pending)]:self.assertFalse((storage.DATA/category/id_).exists())
        self.assertTrue(storage.study_dir(self.b).exists());self.assertTrue(cu.directory(other).exists())
        with storage.database() as db:
            for table,column in [('accounts','username'),('account_sessions','username'),('account_resets','username'),('studies','owner')]:
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table} WHERE {column}=?',('alice',)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM reviews WHERE study_id=?',(self.a,)).fetchone()[0],0)
        self.assertEqual(self.alice.get('/api/me').status_code,401)
        self.assertEqual(self.admin.get(self.path()+'/archive').status_code,404)
        self.assertEqual(self.delete_account('admin').status_code,404)
        self.assertEqual(self.alice.post('/api/register',json={'username':'alice','email':'alice@example.org','password':'test-password-123','consent':True}).status_code,201)

    def test_active_job_blocks_delete_and_archive(self):
        for state in ('queued','running','uploading','cancelling','awaiting_series'):
            storage.state(self.a,state)
            self.assertEqual(self.delete_account().status_code,409)
            self.assertEqual(self.alice.post(self.path()+'/archive').status_code,409)
            self.assertEqual(self.admin.delete(self.path()+'/permanent',headers={'X-Confirm-Delete':self.a}).status_code,409)
        self.assertTrue(storage.study_dir(self.a).exists());self.assertEqual(self.alice.get('/api/me').status_code,200)

    def test_filesystem_failure_revokes_access_and_can_retry(self):
        with patch.object(lifecycle,'erase_tree',side_effect=OSError('synthetic failure')):
            self.assertEqual(self.delete_account().status_code,500)
        self.assertEqual(self.alice.get('/api/me').status_code,401)
        self.assertEqual(self.admin.get(self.path()+'/archive').status_code,404)
        self.assertEqual(self.delete_account().status_code,200)
        self.assertTrue(storage.study_dir(self.b).exists())

    def test_permanent_study_delete_requires_confirmation_and_owner(self):
        self.assertEqual(self.admin.delete(self.path()+'/permanent').status_code,400)
        self.assertEqual(self.bob.delete(self.path()+'/permanent',headers={'X-Confirm-Delete':self.a}).status_code,404)
        self.assertEqual(self.alice.delete(self.path()+'/permanent',headers={'X-Confirm-Delete':self.a}).status_code,403)
        self.assertEqual(self.admin.delete(self.path()+'/permanent',headers={'X-Confirm-Delete':self.a}).status_code,200)
        with self.assertRaises(KeyError):storage.get_study(self.a)
        self.assertTrue(storage.study_dir(self.b).exists());self.assertEqual(self.alice.get('/api/me').status_code,200)

    def test_reject_incomplete_zip(self):
        (storage.study_dir(self.a)/'input.zip').write_bytes(b'not a zip')
        self.assertEqual(self.alice.get(self.path()+'/archive').status_code,404)
