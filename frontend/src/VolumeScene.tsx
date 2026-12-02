import {useEffect,useRef,useState} from 'react';
import type {Result,Side} from './types';
import StoneVoxelPanel from './StoneVoxelPanel';
import KidneyVoxelScene from './KidneyVoxelScene';
import './kidney-voxels.css';

export default function VolumeScene({result,selected,stoneOnly=false}:{result:Result;selected:string;stoneOnly?:boolean}){
 const selectionKey=result.study_id+'/'+selected;
 const selectedSide=result.stones.find(s=>s.id===selected)?.side??'both';
 const [choice,setChoice]=useState<{key:string;side:Side|'both'}>();
 const side=choice?.key===selectionKey?choice.side:selectedSide;
 useEffect(()=>setChoice(undefined),[selectionKey]);
 const [experiment,setExperiment]=useState({study:result.study_id,on:true});
 const segmented=experiment.study!==result.study_id||experiment.on;
 const [density,setDensity]=useState(.5),[showDense,setShowDense]=useState(true);
 const [surface,setSurface]=useState(.35);
 const front=useRef(()=>{});
 if(stoneOnly){const stone=result.stones.find(s=>s.id===selected);return stone?<StoneVoxelPanel key={result.study_id+stone.id} result={result} stone={stone} layer={stone.layer}/>:<p>Выберите камень</p>}
 return <section className="volume-workspace" data-kidney-side={side}>
  <div className="volume-tools">
   <label>Почка <select aria-label="Отображаемая почка" value={side} onChange={e=>setChoice({key:selectionKey,side:e.target.value as Side|'both'})}><option value="both">Обе</option><option value="right">Правая</option><option value="left">Левая</option></select></label>
   <label>Непрозрачность <input aria-label="Непрозрачность почки" type="range" min=".05" max="1.2" step=".05" value={density} onChange={e=>setDensity(Number(e.target.value))}/></label>
   <label>Поверхность {Math.round(surface*100)}% <input aria-label="Непрозрачность поверхности почек и камней" type="range" min="0" max=".65" step=".05" value={surface} onChange={e=>setSurface(Number(e.target.value))}/></label>
   <label><input aria-label="Экспериментальная сегментация" type="checkbox" checked={segmented} onChange={e=>setExperiment({study:result.study_id,on:e.target.checked})}/> Экспериментальная маска</label>
   <label><input aria-label="Плотные ткани HU больше 160" type="checkbox" checked={showDense} onChange={e=>setShowDense(e.target.checked)}/> HU &gt;160</label>
   <button onClick={()=>front.current()}>Вид спереди ↺</button>
  </div>
  <KidneyVoxelScene key={`${result.study_id}/${selected}/${side}`} result={result} selected={selected} side={side} density={density} segmented={segmented} showDense={showDense} surface={surface} front={front}/>
  <p className="volume-note">Оболочки построены по отображаемым HU-маскам, 0 отключает поверхность. Розовый: воксели тканей почки в области детектора; оттенок меняется по HU. Камни показаны отдельными HU-вокселями поверх полупрозрачного контекста, оранжевый: другие участки HU &gt;160. Объёмы имеют общую геометрию LPS (мм), полный размер камней сохранён. Экспериментальная маска включена по умолчанию; её можно отключить. Она не используется в расчётах или PDF. Ткани ROI и экспериментальная маска не являются подтверждённой анатомической сегментацией.</p>
 </section>;
}
