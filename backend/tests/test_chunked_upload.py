import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sudnext import accounts, storage, chunked_upload as cu
from sudnext.server import app


class ChunkUploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old=storage.DATA
        storage.DATA=Path(self.tmp.name);storage.initialize();accounts.initialize()
        for name in ('alice','bobby'):
            accounts.add_account(name,name+'@example.org','test-fixture-password')
        self.client=TestClient(app);self.other=TestClient(app)
        for c,n in ((self.client,'alice'),(self.other,'bobby')):
            self.assertEqual(c.post('/api/login',json=dict(username=n,password='test-fixture-password')).status_code,200)
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive: archive.writestr('DICOMDIR',b'x'*800000)
        self.data=stream.getvalue();self.chunk=256*1024
    def tearDown(self):
        self.client.close();self.other.close();storage.DATA=self.old;self.tmp.cleanup()
    def start(self):
        r=self.client.post('/api/uploads/init',json=dict(name='study.zip',size=len(self.data),chunk_size=self.chunk))
        self.assertEqual(r.status_code,201,r.text);return '/api/uploads/'+r.json()['id']
    def send(self,url,i,wrong=False):
        part=self.data[i*self.chunk:(i+1)*self.chunk]
        return self.client.put(f'{url}/chunks/{i}',content=part,headers={'X-Chunk-SHA256':'0'*64 if wrong else hashlib.sha256(part).hexdigest()})
    def finish(self,url,manifest=None):
        manifest=manifest or hashlib.sha256(''.join(hashlib.sha256(self.data[i:i+self.chunk]).hexdigest() for i in range(0,len(self.data),self.chunk)).encode('ascii')).hexdigest()
        return self.client.post(url+'/complete',json={'manifest_sha256':manifest})
    def test_parallel_resume_and_exact_reconstruction(self):
        url=self.start()
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual([r.status_code for r in pool.map(lambda i:self.send(url,i),[2,0,3])],[200]*3)
        self.assertEqual(set(self.client.get(url+'/status').json()['received']),{'0','2','3'})
        self.assertEqual(self.finish(url).status_code,409)
        self.assertEqual(self.send(url,0).status_code,200)
        self.assertEqual(self.send(url,1).status_code,200)
        self.assertEqual(self.finish(url,'0'*64).status_code,422)
        r=self.finish(url);self.assertEqual(r.status_code,202,r.text)
        result=r.json();self.assertEqual(result['sha256'],hashlib.sha256(self.data).hexdigest())
        self.assertEqual((storage.study_dir(result['id'])/'input.zip').read_bytes(),self.data)
        self.assertEqual(storage.get_study(result['id'])['state'],'queued')
        self.assertEqual(self.finish(url).json(),result)
        self.assertEqual(len(storage.studies()),1)
    def test_owner_auth_and_cancel(self):
        url=self.start()
        for c in (self.other,TestClient(app)):
            self.assertIn(c.get(url+'/status').status_code,(401,404))
            self.assertIn(c.delete(url).status_code,(401,404))
        self.assertEqual(self.client.delete(url).status_code,200)
        self.assertEqual(self.client.get(url+'/status').status_code,404)
    def test_hash_and_limits(self):
        url=self.start();self.assertEqual(self.send(url,0,True).status_code,422)
        self.assertEqual(self.client.get(url+'/status').json()['received'],{})
        self.assertEqual(self.send(url,9).status_code,400)
        self.assertEqual(self.client.post('/api/uploads/init',json=dict(name='too.zip',size=cu.LIMIT+1)).status_code,413)

    def test_multi_gigabyte_session_is_not_subject_to_legacy_two_gib_limit(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        with patch.object(cu.shutil,'disk_usage',return_value=SimpleNamespace(free=100*1024**3)):
            response=self.client.post('/api/uploads/init',json=dict(name='large.zip',size=3*1024**3))
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.json()['size'],3*1024**3)
        self.assertLessEqual(response.json()['chunk_size'],8*1024**2)
        self.assertEqual(self.client.delete('/api/uploads/'+response.json()['id']).status_code,200)
    def test_corrupt_on_disk(self):
        url=self.start()
        for i in range(4):self.assertEqual(self.send(url,i).status_code,200)
        (cu.directory(url.split('/')[-1])/'1.part').write_bytes(b'bad')
        self.assertEqual(self.finish(url).status_code,422)
        self.assertNotIn('1',self.client.get(url+'/status').json()['received'])
        self.assertEqual(self.send(url,1).status_code,200)
        self.assertEqual(self.finish(url).status_code,202)
    def test_missing_part_recovery(self):
        url=self.start();self.send(url,0)
        (cu.directory(url.split('/')[-1])/'0.part').unlink()
        self.assertNotIn('0',self.client.get(url+'/status').json()['received'])
    def test_resume_fingerprint_and_owner_listing(self):
        data=dict(name='study.zip',size=len(self.data),chunk_size=self.chunk,fingerprint='a'*64)
        one=self.client.post('/api/uploads/init',json=data).json()
        self.assertEqual(self.client.post('/api/uploads/init',json=data).json()['id'],one['id'])
        self.assertEqual(len(self.client.get('/api/uploads').json()),1)
        self.assertEqual(self.other.get('/api/uploads').json(),[])
    def test_expired_upload(self):
        url=self.start();p=cu.directory(url.split('/')[-1]);self.send(url,0)
        import json,time
        m=json.loads((p/'session.json').read_text());m['updated']=time.time()-cu.TTL-1
        storage.write_json(p/'session.json',m)
        self.assertEqual(self.client.get(url+'/status').status_code,404)
        cu.cleanup();self.assertFalse(p.exists())

    def test_native_client_uploads_parts_and_preserves_series_selection(self):
        from sudnext.upload_client import upload_archive,UploadError
        from unittest.mock import patch
        import json
        path=storage.DATA/'native-input.zip';path.write_bytes(self.data)
        def request(method,url,data=b'',headers=None):
            response=self.client.request(method,'/api/uploads'+url,content=data,headers=headers)
            if response.status_code>=400:raise UploadError(response.status_code,str(response.json()))
            return response.json()
        selected='S'+'a'*16
        body=dict(name='desktop.zip',size=len(self.data),selected_series=selected)
        self.assertEqual(self.client.post('/api/uploads/init',json=body).status_code,403)
        with patch.dict('os.environ',{'SUDNEXT_DESKTOP_TOKEN':'test-only'}),patch.object(cu,'CHUNK',self.chunk):
            progress=[]
            result=upload_archive(path,'desktop.zip',request,progress.append,selected)
        root=storage.study_dir(result['id'])
        self.assertEqual((root/'input.zip').read_bytes(),self.data)
        self.assertEqual(json.loads((root/'selected_series.json').read_text())['code'],selected)
        self.assertEqual(progress[-1],100)
        self.assertTrue(path.is_file())
