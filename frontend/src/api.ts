export async function api<T>(path:string,init?:RequestInit):Promise<T>{
  const response=await fetch('/api'+path,init);
  if(!response.ok){let message=`Ошибка ${response.status}`;try{const body=await response.json();message=typeof body.detail==='string'?body.detail:JSON.stringify(body.detail)}catch{/* response need not be JSON */}throw new Error(message)}
  return response.json() as Promise<T>;
}
export function post<T>(path:string,data:unknown):Promise<T>{return api<T>(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})}
