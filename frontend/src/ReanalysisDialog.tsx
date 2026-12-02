import {useEffect,useRef,useState} from 'react';
import type {KeyboardEvent} from 'react';
import {api,post} from './api';
import type {Study} from './types';
import './reanalysis.css';

type Region={x_min:number;x_max:number;z_min:number;z_max:number};
type Plan={study_id:string;name:string;parent_version:number;next_version:number;model_name:string;model_sha256:string;
 source_kind:'DICOM'|'prepared_HU';plan_token:string;selected_series:{code:string}|null;
 settings:{device:string;image_count:number;native_only:boolean;detection:{confidence:Record<string,number>;right:Region;left:Region}}};
const classes=['Левая почка','Камень','Правая почка','Левая почка: пиелоэктазия','Правая почка: пиелоэктазия','Коралловидный камень'];

export default function ReanalysisDialog({study,onClose,onCreated}:{study:Pick<Study,'id'|'name'>;onClose:()=>void;onCreated:(id:string)=>void}){
 const [plan,setPlan]=useState<Plan>();const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const [loading,setLoading]=useState(true);const [reload,setReload]=useState(0);const panel=useRef<HTMLElement>(null);
 useEffect(()=>{const abort=new AbortController();setLoading(true);setPlan(undefined);
  void api<Plan>(`/studies/${study.id}/reprocess`,{signal:abort.signal}).then(value=>{if(!abort.signal.aborted)setPlan(value)})
   .catch(e=>{if(!abort.signal.aborted)setError(String(e))}).finally(()=>{if(!abort.signal.aborted)setLoading(false)});
  return()=>abort.abort()},[study.id,reload]);
 useEffect(()=>{const previous=document.activeElement as HTMLElement|null;panel.current?.querySelector<HTMLButtonElement>('button')?.focus();return()=>previous?.focus()},[]);
 async function start(){
  if(!plan||busy)return;setBusy(true);setError('');
  try{const next=await post<{id:string}>(`/studies/${study.id}/reprocess`,{plan_token:plan.plan_token});onCreated(next.id)}
  catch(e){setError(String(e));setPlan(undefined)}finally{setBusy(false)}
 }
 function keys(event:KeyboardEvent){
  if(event.key==='Escape'&&!busy){event.stopPropagation();onClose()}
  if(event.key==='Tab'){
   const fields=[...panel.current!.querySelectorAll<HTMLElement>('button:not(:disabled),[href],input,select,[tabindex="0"]')];
   const first=fields[0],last=fields.at(-1);
   if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
   if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
  }
 }
 return <div className="modal-backdrop" onKeyDown={keys}><section ref={panel} className="laser-modal reanalysis-dialog" role="dialog" aria-modal="true" aria-labelledby="reanalysis-title" aria-busy={busy||loading}>
  <header><div><span className="eyebrow">НОВАЯ ВЕРСИЯ РЕЗУЛЬТАТА</span><h2 id="reanalysis-title">Повторить анализ</h2></div><button aria-label="Закрыть повторный анализ" disabled={busy} onClick={onClose}>×</button></header>
  <p className="reanalysis-source">{study.name}</p>
  <p className="reanalysis-explanation">Будет создана отдельная версия: поиск почек и камней, сборка объектов и расчёт параметров. Предыдущие результаты и отметки сохранятся. Находки новой версии нужно проверить заново.</p>
  {loading&&<p role="status">Чтение модели и параметров…</p>}
  {error&&<p className="reanalysis-error" role="alert">{error}</p>}
  {plan&&<>
   <div className="reanalysis-summary"><div><span>Версия анализа</span><strong>{plan.parent_version} → {plan.next_version}</strong></div><div><span>Модель YOLO26</span><strong>{plan.model_name}</strong></div><div><span>Устройство</span><strong>{plan.settings.device}</strong></div></div>
   <p className="reanalysis-input">{plan.source_kind==='DICOM'?'Источник: сохранённый архив DICOM. Повторная загрузка не требуется.':'Источник: сохранённый HU-объём импортированного исследования; исходного архива DICOM нет.'}
    {plan.selected_series&&' Сохранённый выбор серии будет использован повторно.'}</p>
   <div className="reanalysis-parameters"><section><h3>Уверенность объектов</h3><dl>{classes.map((label,i)=><div key={label}><dt>{label}</dt><dd>{plan.settings.detection.confidence[String(i)]!.toFixed(6)}</dd></div>)}</dl></section>
    <section><h3>Параметры обработки</h3><dl><div><dt>Корональных изображений</dt><dd>{plan.settings.image_count}</dd></div><div><dt>Предпочтение Native</dt><dd>{plan.settings.native_only?'Включено':'Отключено'}</dd></div></dl><p className="hint">Проверяется центр объекта внутри области почки. Если потребуется уточнить серию, новая версия предложит выбор.</p></section></div>
   <div className="reanalysis-regions"><h3>Области почек · координаты 0–1</h3><table><thead><tr><th>Почка</th>{['X_MIN','X_MAX','Z_MIN','Z_MAX'].map(key=><th key={key}>{key}</th>)}</tr></thead><tbody>{(['right','left'] as const).map(side=><tr key={side}><th>{side==='right'?'Правая':'Левая'}</th>{(['x_min','x_max','z_min','z_max'] as const).map(key=><td key={key}>{plan.settings.detection[side][key].toFixed(8)}</td>)}</tr>)}</tbody></table></div>
   <details className="reanalysis-model"><summary>Контрольная сумма модели</summary><code>{plan.model_sha256}</code><p>Для новой версии сохраняется копия этих весов и параметров, используемая при запуске из очереди.</p></details>
  </>}
  {busy&&<p role="status">Подготовка новой версии: сохранение исходных данных и модели…</p>}
  <footer><button disabled={busy} onClick={onClose}>Отмена</button><button disabled={busy||loading} onClick={()=>{setError('');setReload(v=>v+1)}}>Обновить параметры</button><button className="primary" disabled={busy||!plan||loading} onClick={()=>void start()}>{busy?'Подготовка…':`Запустить${plan?' версию '+plan.next_version:''}`}</button></footer>
 </section></div>;
}

export function AnalysisVersions({study,studies,onSelect}:{study:Study;studies:Study[];onSelect:(id:string)=>void}){
 const family=study.analysis_root||study.id;
 const versions=studies.filter(s=>(s.analysis_root||s.id)===family).sort((a,b)=>(a.analysis_version||1)-(b.analysis_version||1));
 if(versions.length<2&&!study.parent_id)return null;
 return <div className="analysis-versions"><label>Версия анализа <select aria-label="Версия анализа" value={study.id} onChange={e=>onSelect(e.target.value)}>{versions.map(s=><option key={s.id} value={s.id} disabled={s.state==='archived'||!!s.deletion_pending}>Версия {s.analysis_version||1} · {new Date(s.created).toLocaleString('ru-RU')}{s.archived_at?' · архив':s.state==='complete'?' · готово':' · '+s.state}</option>)}</select></label><span>Отметки находок принадлежат выбранной версии.</span></div>;
}
