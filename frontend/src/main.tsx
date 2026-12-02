import {StrictMode,Suspense,lazy,useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {api,post} from './api';
import {uploadArchive} from './chunkedUpload';
import PendingUploads from './PendingUploads';
import type {Study,ReviewStatus,Stone} from './types';
import PlaneView from './PlaneView';
import ReanalysisDialog,{AnalysisVersions} from './ReanalysisDialog';
import LaserTable from './LaserTable';
import {AccountGate,AccountPanel} from './Accounts';
import Brand from './Brand';
import type {Account} from './Accounts';
import './accounts.css';
const VolumeScene=lazy(()=>import('./VolumeScene'));
const StoneVoxelPanel=lazy(()=>import('./StoneVoxelPanel'));
import './style.css';
import './scene.css';
import './laser.css';
import './clinical.css';

// Apply the saved theme before the account gate is rendered.
document.documentElement.dataset.theme=localStorage.getItem('sudnext.theme')==='dark'?'dark':'light';

const states={uploading:'Загрузка',queued:'В очереди',running:'Обработка',complete:'Готово',failed:'Требует внимания',cancelling:'Остановка',cancelled:'Отменено',awaiting_series:'Выбор серии',archiving:'Архивирование',archived:'Архив'};
const sides={right:'Правая почка',left:'Левая почка'};
function App({user,logout}:{user:Account;logout:()=>Promise<void>}){
 const [accountPanel,setAccountPanel]=useState(false);
 const [archiveView,setArchiveView]=useState(false);
 const isArchived=(s:Study)=>!!(s.archived_at||s.removed_at||s.state==='archived');
 const [repeat,setRepeat]=useState<Pick<Study,'id'|'name'>|null>(null);
 const [studies,setStudies]=useState<Study[]>([]);const [identity,setIdentity]=useState('');const [study,setStudy]=useState<Study|null>(null);
 const [error,setError]=useState('');const [theme,setTheme]=useState(()=>localStorage.getItem('sudnext.theme')==='dark'?'dark':'light');
 const [xyz,setXYZ]=useState<number[]>([0,0,0]);const [selected,setSelected]=useState('');const [grid,setGrid]=useState(true);const [boxes,setBoxes]=useState(true);
 const [planeLayout,setPlaneLayout]=useState(()=>localStorage.getItem('sudnext.planeLayout')==='stacked'?'stacked':'side');
 useEffect(()=>{localStorage.setItem('sudnext.planeLayout',planeLayout)},[planeLayout]);
 const [view,setView]=useState<'slices'|'3d'|'stone'>('slices');const [center,setCenter]=useState(40);const [width,setWidth]=useState(400);
 useEffect(()=>{const opened=(event:Event)=>{setArchiveView(false);setIdentity((event as CustomEvent<string>).detail);setError('');setView('slices')};window.addEventListener('sudnext:study',opened);return()=>window.removeEventListener('sudnext:study',opened)},[]);
 const [laser,setLaser]=useState(false);
 const [voxel,setVoxel]=useState<{hu:number;lps_mm:number[]}|null>(null);const [upload,setUpload]=useState<number|null>(null);const [busy,setBusy]=useState(false);
 const input=useRef<HTMLInputElement>(null);const previous=useRef('');
 useEffect(()=>{const changed=(event:Event)=>{const value=(event as CustomEvent<{theme:string}>).detail;if(value?.theme==='light'||value?.theme==='dark')setTheme(value.theme)};
  window.addEventListener('sudnext:preferences',changed);
  void api<{theme:string;managed:boolean}>('/preferences').then(value=>{if(value.managed&&(value.theme==='light'||value.theme==='dark'))setTheme(value.theme)}).catch(()=>{});
  return()=>window.removeEventListener('sudnext:preferences',changed)},[]);
 useEffect(()=>{document.documentElement.dataset.theme=theme;localStorage.setItem('sudnext.theme',theme)},[theme]);
 useEffect(()=>{let active=true;async function refresh(){try{const values=await api<Study[]>('/studies?include_archived=true');if(active){setStudies(values);if(identity&&!values.some(s=>s.id===identity)){setIdentity('');setStudy(null);previous.current=''}else if(!identity&&values.length&&!archiveView)setIdentity((values.find(s=>!isArchived(s)&&!s.deletion_pending)?.id||''))}}catch(e){if(active)setError(String(e))}}void refresh();const timer=setInterval(()=>void refresh(),1800);return()=>{active=false;clearInterval(timer)}},[identity,archiveView]);
 useEffect(()=>{if(!identity)return;let active=true;async function refresh(){try{const value=await api<Study>(`/studies/${identity}`);if(active){setStudy(value);if(value.result&&previous.current!==identity){previous.current=identity;const first=value.result.stones[0];setSelected(first?.id||'');setXYZ(first?.center_xyz||[Math.floor(value.result.shape_zyx[2]!/2),Math.floor(value.result.shape_zyx[1]!/2),Math.floor(value.result.shape_zyx[0]!/2)]);setCenter(value.window?.center||40);setWidth(value.window?.width||400)}}}catch(e){if(active)setError(String(e))}}setStudy(null);void refresh();const timer=setInterval(()=>void refresh(),1600);return()=>{active=false;clearInterval(timer)}},[identity]);
 useEffect(()=>{if(!study?.result)return;const abort=new AbortController();void api<{hu:number;lps_mm:number[]}>(`/studies/${identity}/voxel?x=${xyz[0]}&y=${xyz[1]}&z=${xyz[2]}`,{signal:abort.signal}).then(setVoxel).catch(()=>{});return()=>abort.abort()},[identity,xyz,!!study?.result]);
 async function refreshStudy(){setStudy(await api<Study>(`/studies/${identity}`))}
 async function review(status:ReviewStatus){if(!study||!selected||busy)return;setBusy(true);try{await post(`/studies/${identity}/reviews`,{stone_id:selected,status,revision:study.revision});await refreshStudy()}catch(e){setError(String(e))}finally{setBusy(false)}}
 function choose(stone:Stone){setSelected(stone.id);setXYZ(stone.center_xyz)}
 const uploadControl=useRef<AbortController|null>(null);
 async function uploadFile(file:File){if(uploadControl.current)return;const controller=new AbortController();uploadControl.current=controller;setError('');setUpload(0);
  try{const value=await uploadArchive(file,user.username,setUpload,controller.signal);setArchiveView(false);setIdentity(value.id)}catch(e){setError(controller.signal.aborted?'Загрузка приостановлена. Выберите тот же архив для продолжения.':`${String(e)}. Для продолжения выберите тот же архив.`)}finally{uploadControl.current=null;setUpload(null)}}
 useEffect(()=>()=>uploadControl.current?.abort(),[]);
 async function studyAction(s:Study,action:'archive'|'restore'|'permanent'){
  if(action==='permanent'&&!window.confirm('Безвозвратно удалить исследование, исходный ZIP и результаты?'))return;
  if(action==='archive'&&!window.confirm('Переместить исследование в архив? Результаты сохранятся.'))return;
  try{
   if(action==='permanent')await api(`/studies/${s.id}/permanent`,{method:'DELETE',headers:{'X-Confirm-Delete':s.id}});
   else await post(`/studies/${s.id}/${action}`,{});
   setStudies(await api<Study[]>('/studies?include_archived=true'));
   if(s.id===identity){setIdentity('');setStudy(null);previous.current=''}
   if(action==='restore')setArchiveView(false);
   if(action==='archive')setArchiveView(true);
  }catch(e){setError(String(e))}
 }
 function openStudy(id:string){const entry=studies.find(s=>s.id===id);if(entry)setArchiveView(isArchived(entry));if(id!==identity){setStudy(null);setSelected('');setIdentity(id)}setView('slices');setLaser(false);setError('')}
 const visibleStudies=studies.filter(s=>isArchived(s)===archiveView);
 const result=study?.result;const stone=result?.stones.find(s=>s.id===selected);const status=study?.decisions?.[selected]||'unreviewed';
 return <div className="app-shell" data-study-id={result?identity:''}>
  <aside className="sidebar"><Brand/>
   <div className="sidebar-section">РАБОЧЕЕ ПРОСТРАНСТВО</div><button className="upload-button" onClick={()=>input.current?.click()} disabled={upload!==null}><span>＋</span>{upload!==null?`Загрузка ${upload}%`:'Загрузить исследование'}</button>
   {upload!==null&&<div className="upload-status"><progress max={100} value={upload}/><small>{upload===99?'Проверка и сборка архива…':`Подтверждено сервером: ${upload}%`}</small><button onClick={()=>uploadControl.current?.abort()}>Приостановить</button></div>}
   <PendingUploads active={upload!==null} onError={setError}/>
   <input ref={input} type="file" accept=".zip" hidden onChange={e=>{const file=e.target.files?.[0];if(file)uploadFile(file);e.target.value=''}}/>
   <div className="study-list-head"><span>Исследования</span><span>{visibleStudies.length}</span></div>
   <div className="segmented study-tabs" aria-label="Раздел исследований">{[false,true].map(archived=><button key={String(archived)} className={archiveView===archived?'selected':''} aria-pressed={archiveView===archived} onClick={()=>{setArchiveView(archived);setIdentity('');setStudy(null);previous.current=''}}>{archived?'Архив':'Текущие'} · {studies.filter(s=>isArchived(s)===archived).length}</button>)}</div>
   <nav className="study-list">{visibleStudies.map((s,i)=>{
    const terminal=['complete','failed','cancelled','archived'].includes(s.state),legacy=s.state==='archived';
    return <div key={s.id} className={'study-record '+(identity===s.id?'active':'')}>
     <button className="study-item" disabled={legacy||!!s.deletion_pending} onClick={()=>openStudy(s.id)}><span className="study-number">{String(visibleStudies.length-i).padStart(2,'0')}</span><span><strong>{s.name}</strong><small>{s.deletion_pending?'Удаление не завершено':s.removed_at?'Удалено пользователем':legacy?'Архив без результатов':states[s.state]}{user.admin&&s.owner?' · '+s.owner:''}{(s.analysis_version||1)>1?' · версия '+s.analysis_version:''}</small></span></button>
     <div className="study-actions study-record-actions">
      {!s.deletion_pending&&s.state!=='uploading'&&<a href={'/api/studies/'+s.id+'/archive'} title="Скачать сохранённый ZIP">↓ ZIP</a>}
      {!s.deletion_pending&&s.state==='complete'&&<a href={'/api/studies/'+s.id+'/report.pdf'}>PDF</a>}
      {!s.deletion_pending&&legacy&&<button onClick={()=>setRepeat({id:s.id,name:s.name})}>Обработать</button>}
      {!s.deletion_pending&&terminal&&!legacy&&<button onClick={()=>void studyAction(s,isArchived(s)?'restore':'archive')}>{isArchived(s)?'Вернуть':'В архив'}</button>}
      {!!user.admin&&terminal&&<button className="danger-action" onClick={()=>void studyAction(s,'permanent')} title="Удалить окончательно">Удалить</button>}
     </div>
    </div>})}{!visibleStudies.length&&<p className="notice">{archiveView?'Архив пуст':'Нет текущих исследований'}</p>}</nav>
   <div className="sidebar-bottom"><button className="theme-button" onClick={()=>setAccountPanel(true)}>{user.username} · аккаунт</button><button className="theme-button" onClick={()=>void logout().catch(e=>setError(String(e)))}>Выйти</button><div className="local-badge"><i className="dot"/>Локальное хранилище<small>Данные остаются на этом компьютере</small></div><button className="theme-button" onClick={()=>setTheme(theme==='dark'?'light':'dark')}>{theme==='dark'?'☼ Светлая тема':'☾ Тёмная тема'}</button><div className="version">SUD Next / 0.1 · Исследовательская версия</div></div>
  </aside>
  <main><header className="topbar"><div><span className="eyebrow">АНАЛИЗ КТ / ЛОКАЛЬНО</span><h1>{result?'Исследование '+result.patient_id:'Исследования'}</h1></div><div className="top-actions"><span className="engine-pill"><i className="dot"/>YOLO26 · LPS</span>{study&&['complete','failed','cancelled'].includes(study.state)&&<button onClick={()=>void studyAction(study,isArchived(study)?'restore':'archive')}>{isArchived(study)?'Восстановить':'Архивировать'}</button>}{study&&['queued','running','awaiting_series'].includes(study.state)&&<button onClick={()=>void post('/studies/'+study.id+'/cancel',{}).then(refreshStudy).catch(e=>setError(String(e)))}>Отменить обработку</button>}{study&&['complete','failed','cancelled'].includes(study.state)&&<button data-reanalysis-action onClick={()=>setRepeat({id:study.id,name:study.name})}>↻ Повторить анализ</button>}{result&&<a className="primary" href={`/api/studies/${identity}/report.pdf`}>↓ Отчёт PDF</a>}</div></header>
   {error&&<div className="error-banner" role="alert">{error}<button onClick={()=>setError('')}>×</button></div>}
   {study&&<AnalysisVersions study={study} studies={studies} onSelect={openStudy}/>}
   {!study&&(archiveView?<div className="welcome"><div className="welcome-orbit">▤</div><span className="eyebrow">АРХИВ ИССЛЕДОВАНИЙ</span><h2>Сохранённые анализы</h2><p>Выберите исследование слева, чтобы посмотреть результаты, скачать ZIP или PDF, либо вернуть его в текущие.</p></div>:<div className="welcome"><div className="welcome-orbit">✧</div><span className="eyebrow">НОВОЕ ИССЛЕДОВАНИЕ</span><h2>От снимка — к проверяемому результату</h2><p>Загрузите ZIP-архив с DICOM. Система построит объём в координатах пациента, найдёт почки и камни и рассчитает физические параметры.</p><button className="primary" disabled={upload!==null} onClick={()=>input.current?.click()}>＋ Выбрать DICOM-архив</button><div className="welcome-steps"><span>01 <b>Импорт DICOM</b></span><span>02 <b>Обнаружение и измерения</b></span><span>03 <b>Проверка и отчёт</b></span></div></div>)}
   {study?.state==='awaiting_series'&&<SeriesSelection identity={identity} onSelected={()=>void refreshStudy()} onError={setError}/>}
   {study&&!result&&<div className="processing"><div className="welcome-orbit">{study.state==='failed'?'!':'◌'}</div><span className="eyebrow">{states[study.state]}</span><h2>{study.progress?.stage||'Исследование принято'}</h2><p>{study.error||'Каждое исследование обрабатывается в отдельном процессе.'}</p><progress max="100" value={study.progress?.percent||0}/><span>{study.progress?.percent||0}%</span>{study.state==='failed'&&<a href={`/api/studies/${identity}/log`} target="_blank" rel="noreferrer">Открыть журнал обработки ↗</a>}</div>}
   {result&&study&&<>
    <div className="study-meta"><span>{result.study_date} <i/> {result.series}</span><span>{result.kidneys.length} почки · {result.stones.length} объектов</span><span className="complete-badge">✓ Анализ завершён</span></div>
    <div className="workspace"><div className="viewer-column"><div className="viewer-toolbar"><div className="segmented"><button className={view==='slices'?'selected':''} onClick={()=>setView('slices')}>Срезы КТ</button><button className={view==='3d'?'selected':''} onClick={()=>setView('3d')}>3D · почки</button><button className={view==='stone'?'selected':''} disabled={!selected} onClick={()=>setView('stone')}>3D · камень</button></div><div className="view-tools">{view==='slices'&&<label>Проекции <select aria-label="Компоновка проекций" value={planeLayout} onChange={e=>setPlaneLayout(e.target.value)}><option value="side">Корональная слева</option><option value="stacked">Корональная сверху</option></select></label>}<button aria-pressed={grid} onClick={()=>setGrid(!grid)}>▦ Сетка {grid?'вкл.':'выкл.'}</button><button aria-pressed={boxes} onClick={()=>setBoxes(!boxes)}>▣ Рамки</button></div></div>
     {view==='slices'?<div className={'viewer-grid '+planeLayout}>{(['coronal','axial','sagittal'] as const).map(plane=><PlaneView key={identity+plane} result={result} plane={plane} xyz={xyz} onCursor={setXYZ} center={center} width={width} selected={selected} grid={grid} boxes={boxes}/>)}</div>:<Suspense fallback={<div className="scene">Загрузка 3D…</div>}><VolumeScene result={result} selected={selected} stoneOnly={view==='stone'}/></Suspense>}
     <div className="telemetry"><span><i className="dot"/>LPS {voxel?.lps_mm.map(v=>v.toFixed(1)).join(' / ')} мм</span><strong>{voxel?.hu.toFixed(0)} <small>HU</small></strong><span>Воксель {result.spacing_xyz_mm.map(v=>v.toFixed(2)).join(' × ')} мм</span></div>
     <div className="window-controls"><span>Окно HU</span><label>Центр <input aria-label="Центр окна HU" type="number" min="-2000" max="3000" value={center} onChange={e=>setCenter(Number(e.target.value))}/></label><label>Ширина <input aria-label="Ширина окна HU" type="number" min="1" max="10000" value={width} onChange={e=>setWidth(Math.max(1,Number(e.target.value)))}/></label><button onClick={()=>{setCenter(study.window?.center||40);setWidth(study.window?.width||400)}}>Из DICOM ↺</button><span className="hint">Нажмите на срез, чтобы связать три проекции</span></div>
     {view==='slices'&&stone&&<Suspense fallback={<p className="notice">Загрузка визуализации камня…</p>}><StoneVoxelPanel key={identity+stone.id} result={result} stone={stone} layer={xyz[1]!} compact onExpand={()=>{setView('stone');document.querySelector('.viewer-column')?.scrollIntoView({behavior:'smooth',block:'start'})}}/></Suspense>}
    </div>
    <aside className="findings"><div className="panel-title"><h2>Находки</h2><span>{result.stones.length}</span></div><div className="findings-list">{(['right','left'] as const).map(side=><div key={side}><div className="side-label">{sides[side]}<span>{result.stones.filter(s=>s.side===side).length}</span></div>{result.stones.filter(s=>s.side===side).map((s,i)=><button className={'finding '+(selected===s.id?'active':'')} key={s.id} onClick={()=>choose(s)}><span className="stone-icon">◇</span><span><b>Камень {i+1}</b><small>{s.metrics.dimensions_mm.map(v=>v.toFixed(1)).join(' × ')} мм</small></span><i className={'review-dot '+(study.decisions?.[s.id]||'unreviewed')}/></button>)}</div>)}</div>
     {stone?<><div className="metrics-head"><span>ПАРАМЕТРЫ ОБЪЕКТА</span><b>{(stone.confidence*100).toFixed(0)}%<small> confidence</small></b></div><dl className="metrics"><div><dt>Размеры X × Y × Z</dt><dd>{stone.metrics.dimensions_mm.map(v=>v.toFixed(2)).join(' × ')}<small>мм</small></dd></div><div><dt>Объём</dt><dd>{stone.metrics.volume_mm3.toFixed(2)}<small>мм³</small></dd></div><div><dt>Масса по HU-модели</dt><dd>{stone.metrics.mass_g.toFixed(4)}<small>г</small></dd></div><div><dt>Средняя HU</dt><dd>{stone.metrics.hu_mean.toFixed(0)}</dd></div><div><dt>Диапазон HU</dt><dd>{stone.metrics.hu_min.toFixed(0)} — {stone.metrics.hu_max.toFixed(0)}</dd></div></dl>
      <div className={'review-status '+status}>{status==='confirmed'?'✓ Подтверждено пользователем':status==='excluded'?'× Исключено из отчёта':'○ Ожидает проверки'}</div><div className="review-actions"><button onClick={()=>setView('stone')}>◇ 3D выбранного камня</button><button onClick={()=>setLaser(true)}>◷ Расчёт времени разрушения</button><button className="primary" disabled={busy} onClick={()=>void review('confirmed')}>✓ Подтвердить находку</button><button disabled={busy} onClick={()=>void review('excluded')}>Исключить из отчёта</button><button disabled={busy||!study.events?.length} onClick={()=>{setBusy(true);void post(`/studies/${identity}/undo`,{revision:study.revision}).then(refreshStudy).catch(e=>setError(String(e))).finally(()=>setBusy(false))}}>↶ Отменить действие</button></div>{stone.warnings.map(w=><p className="notice" key={w}>{w}</p>)}</>:<p className="notice">Выберите объект. Если маски не сформированы, проверьте сообщения анализа.</p>}
     <details className="quality"><summary>Геометрия и воспроизводимость</summary><p>Массив ZYX: {result.shape_zyx.join(' × ')}<br/>Физические координаты LPS, мм.<br/>Алгоритм: {result.algorithm_version}<br/>Ревизия проверки: {study.revision}</p><p>Время анализа: {result.timings_seconds.total?.toFixed(1)} с</p>{result.warnings.map(w=><p key={w}>{w}</p>)}</details>
    </aside></div>
   </>}
  </main>{accountPanel&&<AccountPanel user={user} logout={logout} close={()=>setAccountPanel(false)}/>}
  {repeat&&<ReanalysisDialog key={repeat.id} study={repeat} onClose={()=>setRepeat(null)} onCreated={id=>{setRepeat(null);setArchiveView(false);openStudy(id);void api<Study[]>('/studies?include_archived=true').then(setStudies).catch(e=>setError(String(e)))}}/>}
  {laser&&selected&&<LaserTable identity={identity} stone={selected} onClose={()=>setLaser(false)}/>}
 </div>;
}
function SeriesSelection({identity,onSelected,onError}:{identity:string;onSelected:()=>void;onError:(s:string)=>void}){
 const [series,setSeries]=useState<{code:string;description:string;patient_id:string;date:string;slices:number;eligible?:boolean;native_fallback?:boolean;disabled_reason?:string;status?:{series_number:string}}[]>([]);
 const [busy,setBusy]=useState(false);
 useEffect(()=>{void api<typeof series>(`/studies/${identity}/series`).then(setSeries).catch(e=>onError(String(e)))},[identity]);
 const fallback=series.some(s=>s.native_fallback);
 return <section className="series-choice"><h2>{fallback?'Серия Native не найдена':'Выберите серию DICOM'}</h2><p>{fallback?'Выберите серию КТ для обработки. Автоматическая замена Native не выполняется.':'Найдено несколько подходящих серий. Их данные не будут смешиваться.'}</p>{series.map(s=><button key={s.code} disabled={busy||s.eligible===false} onClick={()=>{setBusy(true);void post(`/studies/${identity}/series`,{code:s.code}).then(onSelected).catch(e=>onError(String(e))).finally(()=>setBusy(false))}}><strong>{s.patient_id} · {s.date} · серия {s.status?.series_number||s.code}</strong><span>{s.description||'Без описания'} · {s.slices} срезов{s.eligible===false?' · '+(s.disabled_reason||'Не поддерживается'):' · Обработать'}</span></button>)}</section>;
}
createRoot(document.getElementById('root')!).render(<StrictMode><AccountGate>{(user,logout)=><App user={user} logout={logout}/>}</AccountGate></StrictMode>);
