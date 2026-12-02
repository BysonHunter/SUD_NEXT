import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash} from 'node:crypto';
import {uploadArchive} from '../src/chunkedUpload.ts';
const sha=b=>createHash('sha256').update(b).digest('hex');
const json=(body,status=200)=>new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}});
const M=1024**2;
function fixture({proxyLimit=Infinity,failOnce=false,preloaded=false}={}){
 const file=new File([new Uint8Array(2*M+33).map((_,i)=>i%251)],'test.zip',{lastModified:1});
 const map=new Map();globalThis.localStorage={getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
 const sessions=new Map();let sequence=0,active=0,peak=0,puts=0,failures=0,deletes=0;
 globalThis.fetch=async(path,init)=>{
  const method=init.method||'GET';const bits=path.split('/');const id=bits[3];
  if(id==='init'){
   const b=JSON.parse(init.body);const s={id:`s${++sequence}`,size:b.size,chunk_size:b.chunk_size||M,received:{}};sessions.set(s.id,s);
   if(preloaded&&sequence===1){const bytes=Buffer.from(await file.slice(0,s.chunk_size).arrayBuffer());s.received[0]=sha(bytes)}
   return json(s,201);
  }
  const s=sessions.get(id);if(!s)return json({},404);
  if(method==='DELETE'){deletes++;sessions.delete(id);return json({ok:true})}
  if(bits[4]==='status')return json(s);
  if(bits[4]==='chunks'){
   puts++;active++;peak=Math.max(peak,active);
   try{await new Promise(r=>setTimeout(r,10));const bytes=Buffer.from(await init.body.arrayBuffer());
    if(bytes.length>proxyLimit)return json({},413);
    if(failOnce&&failures===0){failures++;return json({},503)}
    const digest=sha(bytes);assert.equal(digest,init.headers['X-Chunk-SHA256']);s.received[bits[5]]=digest;return json({ok:true});
   }finally{active--}
  }
  if(bits[4]==='complete'){
   const hashes=[];for(let i=0;i<Math.ceil(file.size/s.chunk_size);i++)hashes.push(sha(Buffer.from(await file.slice(i*s.chunk_size,(i+1)*s.chunk_size).arrayBuffer())));
   assert.deepEqual(Object.keys(s.received).length,hashes.length);assert.equal(JSON.parse(init.body).manifest_sha256,sha(hashes.join('')));
   return json({id:'study',sha256:sha(Buffer.from(await file.arrayBuffer()))},202);
  }
  throw Error(path);
 };
 return {file,stats:()=>({sequence,peak,puts,failures,deletes})};
}
test('parallel transfer retries temporary failure and verifies ordered digest',async()=>{
 const {file,stats}=fixture({failOnce:true});const p=[];
 const r=await uploadArchive(file,'alice',v=>p.push(v),new AbortController().signal);
 assert.equal(r.id,'study');assert.equal(p.at(-1),100);assert.ok(stats().peak>=2);assert.equal(stats().failures,1);assert.equal(stats().puts,4);
});
test('413 automatically negotiates smaller blocks',async()=>{
 const {file,stats}=fixture({proxyLimit:M/2});await uploadArchive(file,'alice',()=>{},new AbortController().signal);
 assert.equal(stats().sequence,2);assert.equal(stats().deletes,1);
});
test('already received block is hashed locally and skipped',async()=>{
 const {file,stats}=fixture({preloaded:true});await uploadArchive(file,'alice',()=>{},new AbortController().signal);assert.equal(stats().puts,2);
});

test('pause retains session and reselecting the same file resumes received blocks',async()=>{
 const {file,stats}=fixture();const controller=new AbortController(),original=globalThis.fetch;
 globalThis.fetch=async(path,init)=>{const response=await original(path,init);if(path.includes('/chunks/'))controller.abort();return response};
 await assert.rejects(uploadArchive(file,'alice',()=>{},controller.signal),/приостановлена/);
 const sent=stats().puts;globalThis.fetch=original;
 const result=await uploadArchive(file,'alice',()=>{},new AbortController().signal);
 assert.equal(result.id,'study');assert.equal(stats().puts,sent);assert.equal(stats().sequence,1);
});
