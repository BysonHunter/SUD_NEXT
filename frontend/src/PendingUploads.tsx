import {useEffect,useState} from 'react';
import {api} from './api';
interface Pending {id:string;name:string;size:number;updated:number}
export default function PendingUploads({active,onError}:{active:boolean;onError:(message:string)=>void}){
 const [items,setItems]=useState<Pending[]>([]);
 useEffect(()=>{if(active)return;let mounted=true;void api<Pending[]>('/uploads').then(v=>{if(mounted)setItems(v)}).catch(()=>{});return()=>{mounted=false}},[active]);
 if(active||!items.length)return null;
 async function remove(item:Pending){if(!window.confirm('Удалить незавершённую загрузку и её части?'))return;
  try{await api('/uploads/'+item.id,{method:'DELETE'});setItems(v=>v.filter(x=>x.id!==item.id))}catch(e){onError(String(e))}}
 return <div className="upload-status pending-uploads"><small>Незавершённые загрузки. Выберите тот же ZIP для продолжения.</small>{items.map(item=><div key={item.id}><small title={item.name}>{item.name} · {(item.size/1024**2).toFixed(1)} МиБ</small><button onClick={()=>void remove(item)}>Удалить части</button></div>)}</div>;
}
