import {useId,useState} from 'react';
import type {Plane,Result} from './types';

const titles={coronal:'Корональная',axial:'Аксиальная',sagittal:'Сагиттальная'};

function MetricGrid({w,h,left,top,viewW,viewH,step}:{w:number;h:number;left:number;top:number;viewW:number;viewH:number;step:number}){
 const major:string[]=[],minor:string[]=[];
 // Coordinates remain in millimetres; stroke thickness stays in screen pixels.
 // Explicit paths avoid subpixel rasterisation of a faint SVG pattern tile.
 for(let x=Math.max(step,Math.ceil(left/step)*step);x<Math.min(w,left+viewW);x+=step){
  (x%5===0?major:minor).push(`M ${x} ${Math.max(0,top)} V ${Math.min(h,top+viewH)}`);
 }
 // The horizontal grid is anchored at the bottom edge (zero height).
 for(let mm=Math.max(step,Math.ceil((h-top-viewH)/step)*step);mm<h-top;mm+=step){
  const y=h-mm;
  (mm%5===0?major:minor).push(`M ${Math.max(0,left)} ${y} H ${Math.min(w,left+viewW)}`);
 }
 return <g data-mm-grid="true" data-step-mm={step} aria-hidden="true" pointerEvents="none" fill="none">
  {minor.length>0&&<><path d={minor.join(' ')} stroke="#001820" strokeWidth="1" strokeOpacity=".16" vectorEffect="non-scaling-stroke"/><path d={minor.join(' ')} stroke="#c9f4f0" strokeWidth=".5" strokeOpacity=".22" vectorEffect="non-scaling-stroke"/></>}
  <path d={major.join(' ')} stroke="#001820" strokeWidth="1.3" strokeOpacity=".28" vectorEffect="non-scaling-stroke"/>
  <path d={major.join(' ')} stroke="#d6f6f3" strokeWidth=".75" strokeOpacity=".42" vectorEffect="non-scaling-stroke"/>
 </g>;
}
export default function PlaneView({result,plane,xyz,onCursor,center,width,selected,grid,boxes}:{result:Result;plane:Plane;xyz:number[];onCursor:(p:number[])=>void;center:number;width:number;selected:string;grid:boolean;boxes:boolean}){
 const [zoom,setZoom]=useState(1);
 const clipId=useId();
 const [nz,ny,nx]=result.shape_zyx as [number,number,number];const [sx,sy,sz]=result.spacing_xyz_mm as [number,number,number];
 const axis=plane==='coronal'?1:plane==='axial'?2:0;const index=xyz[axis]!;const count=[nx,ny,nz][axis]!;
 const w=plane==='sagittal'?ny*sy:nx*sx;const h=plane==='axial'?ny*sy:nz*sz;
 const u=plane==='sagittal'?(xyz[1]!+.5)*sy:(xyz[0]!+.5)*sx;
 const v=plane==='axial'?(xyz[1]!+.5)*sy:(nz-xyz[2]!-.5)*sz;
 const viewW=w/zoom,viewH=h/zoom;const left=Math.max(0,Math.min(w-viewW,u-viewW/2));const top=Math.max(0,Math.min(h-viewH,v-viewH/2));
 const source=`/api/studies/${result.study_id}/image/${plane}/${index}?center=${center}&width=${width}${selected?'&stone='+selected:''}`;
 const step=zoom>1.1?1:5;
 return <section className={'plane '+plane}>
  <div className="plane-head"><span><i className="dot"/>{titles[plane]}</span><div><button title="Уменьшить" onClick={()=>setZoom(Math.max(1,zoom/1.4))}>−</button><button title="Увеличить" onClick={()=>setZoom(Math.min(6,zoom*1.4))}>+</button><button title="Полный вид" onClick={()=>setZoom(1)}>⤢</button></div></div>
  <svg className="ct-image" role="img" aria-label={`${titles[plane]} проекция, слой ${index}`} viewBox={`${left} ${top} ${viewW} ${viewH}`} onClick={event=>{
   const svg=event.currentTarget;const point=new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM()!.inverse());
   if(point.x<left||point.x>left+viewW||point.y<top||point.y>top+viewH)return;
   const next=[...xyz];if(plane==='coronal'){next[0]=Math.max(0,Math.min(nx-1,Math.floor(point.x/sx)));next[2]=Math.max(0,Math.min(nz-1,nz-1-Math.floor(point.y/sz)))}
   else if(plane==='axial'){next[0]=Math.max(0,Math.min(nx-1,Math.floor(point.x/sx)));next[1]=Math.max(0,Math.min(ny-1,Math.floor(point.y/sy)))}
   else {next[1]=Math.max(0,Math.min(ny-1,Math.floor(point.x/sy)));next[2]=Math.max(0,Math.min(nz-1,nz-1-Math.floor(point.y/sz)))}onCursor(next);
  }}>
   <defs><clipPath id={clipId}><rect x={left} y={top} width={viewW} height={viewH}/></clipPath></defs>
   <g clipPath={`url(#${clipId})`}>
   <image href={source} x="0" y="0" width={w} height={h} preserveAspectRatio="none"/>
   {grid&&<MetricGrid w={w} h={h} left={left} top={top} viewW={viewW} viewH={viewH} step={step}/>}
   {boxes&&plane==='coronal'&&result.findings.filter(d=>d.layer===index).map((d,i)=><g key={i} fill="none" stroke={d.class_id===1||d.class_id===5?'#ffbd54':'#2ae0c9'} strokeWidth={.9/zoom}><rect x={(d.x-d.width/2)*w} y={(d.y-d.height/2)*h} width={d.width*w} height={d.height*h}/><text x={(d.x-d.width/2)*w} y={(d.y-d.height/2)*h-2} fill="currentColor" stroke="none" fontSize={5/zoom}>{(d.confidence*100).toFixed(0)}%</text></g>)}
   <line x1={u} x2={u} y1={top} y2={top+viewH} stroke="#45ddce" strokeWidth={.45/zoom} opacity=".75"/>
   <line y1={v} y2={v} x1={left} x2={left+viewW} stroke="#45ddce" strokeWidth={.45/zoom} opacity=".75"/>
   <circle cx={u} cy={v} r={2.5/zoom} fill="none" stroke="#fff" strokeWidth={.55/zoom}/>
   </g>
  </svg>
  <div className="plane-footer"><span>Слой {index} / {count-1}{grid?` · Сетка ${step} мм`:''}</span><span>{viewW.toFixed(1)} × {viewH.toFixed(1)} мм</span></div>
  <input aria-label={`Слой: ${titles[plane]}`} className="slice-range" type="range" min="0" max={count-1} value={index} onChange={e=>{const next=[...xyz];next[axis]=Number(e.target.value);onCursor(next)}}/>
 </section>;
}
