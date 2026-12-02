"""Bounded parallel upload client for native folder imports; no Qt dependency."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit


class UploadError(ValueError):
    def __init__(self,status,message):
        super().__init__(message);self.status=status


def transport(url,cookie):
    endpoint=urlsplit(url)
    if endpoint.scheme not in ('http','https'):raise ValueError('Некорректный адрес сервера')
    def request(method,path,data=b'',headers=None):
        cls=http.client.HTTPSConnection if endpoint.scheme=='https' else http.client.HTTPConnection
        connection=cls(endpoint.hostname,endpoint.port,timeout=600)
        try:
            connection.request(method,'/api/uploads'+path,body=data,
                headers=dict({'Cookie':cookie,'Origin':url},**(headers or {})))
            response=connection.getresponse();raw=response.read()
            try:body=json.loads(raw)
            except ValueError:body={}
            if response.status>=400:raise UploadError(response.status,str(body.get('detail',f'Ошибка загрузки {response.status}')))
            return body
        finally:connection.close()
    return request


def upload_archive(path,name,request,progress=lambda _:None,selected_series=None):
    path=Path(path);size=path.stat().st_size
    with path.open('rb') as stream:
        first=stream.read(65536);stream.seek(max(0,size-65536));last=stream.read(65536)
    fingerprint=hashlib.sha256(json.dumps([name,size,selected_series]).encode()+first+last).hexdigest()
    def retry(fn):
        for attempt in range(5):
            try:return fn()
            except (OSError,http.client.HTTPException,UploadError) as exc:
                if attempt==4 or isinstance(exc,UploadError) and exc.status not in (408,429,500,502,503,504):raise
                time.sleep(min(.5*2**attempt,4))
    def start(chunk_size=None):
        body=dict(name=name,size=size,fingerprint=fingerprint,selected_series=selected_series)
        if chunk_size:body['chunk_size']=chunk_size
        return retry(lambda:request('POST','/init',json.dumps(body).encode(),{'Content-Type':'application/json'}))
    session=start()
    while True:
        identity=session['id'];chunk=session['chunk_size'];count=(size+chunk-1)//chunk
        hashes=['']*count;done=0;lock=threading.Lock()
        def part(index):
            nonlocal done
            with path.open('rb') as stream:stream.seek(index*chunk);data=stream.read(min(chunk,size-index*chunk))
            digest=hashlib.sha256(data).hexdigest();hashes[index]=digest
            if session['received'].get(str(index))!=digest:
                retry(lambda:request('PUT',f'/{identity}/chunks/{index}',data,{'Content-Type':'application/octet-stream','X-Chunk-SHA256':digest}))
            with lock:done+=len(data);progress(min(98,done*100//size))
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(part,range(count)))
        except UploadError as exc:
            if exc.status!=413 or chunk<=256*1024:raise
            request('DELETE','/'+identity);session=start(max(256*1024,chunk//2));continue
        manifest=hashlib.sha256(''.join(hashes).encode('ascii')).hexdigest();progress(99)
        body=json.dumps(dict(manifest_sha256=manifest)).encode()
        # A timed-out completion may still have committed: retry its UUID, not init.
        result=retry(lambda:request('POST',f'/{identity}/complete',body,{'Content-Type':'application/json'}))
        progress(100);return result
