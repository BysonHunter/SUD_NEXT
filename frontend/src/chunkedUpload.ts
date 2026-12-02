interface Session {id:string;chunk_size:number;size:number;received:Record<string,string>;study_id?:string|null;sha256?:string|null;manifest_sha256?:string|null;finalizing?:boolean}
interface Result {id:string;sha256:string}
class UploadError extends Error {status:number;constructor(status:number,message:string){super(message);this.status=status}}
async function request<T>(path:string,init:RequestInit={},signal?:AbortSignal,timeout=120000):Promise<T>{
 const controller=new AbortController();const abort=()=>controller.abort();signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted)abort();
 const timer=setTimeout(abort,timeout);
 try{const res=await fetch('/api/uploads'+path,{...init,signal:controller.signal});if(!res.ok){let msg=`Ошибка ${res.status}`;try{const detail=(await res.json()).detail;msg=typeof detail==='string'?detail:JSON.stringify(detail)||msg}catch{}throw new UploadError(res.status,msg)}return await res.json() as T}
 finally{clearTimeout(timer);signal?.removeEventListener('abort',abort)}
}
async function sha(blob:Blob):Promise<string>{const hash=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer());return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('')}
async function retry<T>(fn:()=>Promise<T>,signal:AbortSignal):Promise<T>{
 for(let i=0;;i++){try{return await fn()}catch(e){if(signal.aborted||i===4||(e instanceof UploadError&&![408,429,500,502,503,504].includes(e.status)))throw e;await new Promise(r=>setTimeout(r,500*2**i))}}
}
export async function uploadArchive(file:File,user:string,progress:(percent:number)=>void,signal:AbortSignal):Promise<Result>{
 if(!globalThis.crypto?.subtle)throw new Error('Для безопасной загрузки требуется HTTPS или localhost.');
 const fingerprint=await sha(new Blob([JSON.stringify([user,file.name,file.size,file.lastModified]),file.slice(0,65536),file.slice(Math.max(0,file.size-65536))]));const key='sudnext.upload.'+fingerprint;
 const remembered=localStorage.getItem(key);let session:Session|undefined;
 if(remembered){try{session=await request<Session>(`/${remembered}/status`,{},signal)}catch(e){if(!(e instanceof UploadError)||e.status!==404)throw e;localStorage.removeItem(key)}}
 async function start(chunkSize?:number){const s=await retry(()=>request<Session>('/init',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:file.name,size:file.size,chunk_size:chunkSize,fingerprint})},signal),signal);localStorage.setItem(key,s.id);return s}
 session??=await start();
 for(;;){
  const s=session;const count=Math.ceil(file.size/s.chunk_size);let next=0,done=0;let failure:unknown;const hashes:string[]=new Array(count);progress(0);
  async function worker(){while(!failure&&!signal.aborted){const i=next++;if(i>=count)return;try{
   const blob=file.slice(i*s.chunk_size,Math.min(file.size,(i+1)*s.chunk_size));const digest=await sha(blob);hashes[i]=digest;
   if(!s.study_id&&s.received[String(i)]!==digest)await retry(()=>request(`/${s.id}/chunks/${i}`,{method:'PUT',headers:{'Content-Type':'application/octet-stream','X-Chunk-SHA256':digest},body:blob},signal),signal);
   done+=blob.size;progress(Math.min(98,Math.floor(done/file.size*100)));
  }catch(e){if(!failure||(e instanceof UploadError&&e.status===413))failure=e}}}
  await Promise.all(Array.from({length:4},()=>worker()));if(signal.aborted)throw new Error('Загрузка приостановлена. Выберите тот же файл для продолжения.');
  if(failure){if(failure instanceof UploadError&&failure.status===413&&s.chunk_size>256*1024){await request(`/${s.id}`,{method:'DELETE'},signal);session=await start(Math.max(256*1024,Math.floor(s.chunk_size/2)));continue}throw failure}
  const manifest=await sha(new Blob([hashes.join('')]));
  if(s.study_id){if(s.manifest_sha256!==manifest){session=await start();continue}localStorage.removeItem(key);progress(100);return {id:s.study_id,sha256:s.sha256||''}}
  progress(99);
  // Completion may outlive a reverse-proxy timeout; poll the idempotent session.
  let result:Result|undefined;
  for(let i=0;i<30&&!result;i++){
   try{result=await request<Result>(`/${s.id}/complete`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({manifest_sha256:manifest})},signal,600000)}
   catch(e){if(signal.aborted||(e instanceof UploadError&&![409,408,429,500,502,503,504].includes(e.status)))throw e;
    const current=await retry(()=>request<Session>(`/${s.id}/status`,{},signal),signal);
    if(current.study_id){if(current.manifest_sha256!==manifest)throw new Error('Контрольная сумма файла не совпадает');result={id:current.study_id,sha256:current.sha256||''}}
    else if(!current.finalizing&&e instanceof UploadError&&e.status===409)throw e;
    else await new Promise(r=>setTimeout(r,2000));
   }
  }
  if(!result)throw new Error('Сборка ещё не завершена');progress(100);localStorage.removeItem(key);return result;
 }
}
