import {useEffect,useRef,useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import type {Mesh,Result,Side} from './types';
import {api} from './api';
import StoneVoxelPanel from './StoneVoxelPanel';

type KidneyMesh={envelope:Mesh;dense:Mesh};

export default function VolumeScene({result,selected,stoneOnly=false}:{result:Result;selected:string;stoneOnly?:boolean}){
 const selectionKey=result.study_id+'/'+selected;
 const selectedSide=result.stones.find(s=>s.id===selected)?.side??'both';
 const [choice,setChoice]=useState<{key:string;side:Side|'both'}>();
 // Scope a manual choice to the current stone. Use the default immediately on
 // selection, before effects run, to avoid fetching the previous kidney first.
 const side=choice?.key===selectionKey?choice.side:selectedSide;
 useEffect(()=>setChoice(undefined),[selectionKey]);
 const [opacity,setOpacity]=useState(.4);
 const [reset,setReset]=useState(0);
 if(stoneOnly){const stone=result.stones.find(s=>s.id===selected);return stone?<StoneVoxelPanel key={result.study_id+stone.id} result={result} stone={stone} layer={stone.layer}/>:<p>Выберите камень</p>}
 return <section className="volume-workspace" data-kidney-side={side}>
  <div className="volume-tools">
   <label>Почка <select aria-label="Отображаемая почка" value={side} onChange={e=>setChoice({key:selectionKey,side:e.target.value as Side|'both'})}><option value="both">Обе</option><option value="right">Правая</option><option value="left">Левая</option></select></label>
   <label>Непрозрачность <input aria-label="Непрозрачность почки" type="range" min=".1" max=".8" step=".05" value={opacity} onChange={e=>setOpacity(Number(e.target.value))}/></label>
  <button onClick={()=>setReset(v=>v+1)}>Вид спереди ↺</button></div>
  <Scene key={`${result.study_id}/${selected}/${side}/${reset}`} result={result} selected={selected} side={side} opacity={opacity}/>
  <p className="volume-note">По умолчанию показана почка выбранного камня. Розовый: приближённая оболочка тканей в ROI детектора, не сегментация почки. Оранжевый: участки HU &gt;160 (включая другие плотные ткани). Жёлтый: выбранный камень. Геометрия LPS, мм. Начальный вид соответствует корональному снимку: X вправо, Z вверх.</p>
 </section>;
}

function Scene({result,selected,side,opacity}:{result:Result;selected:string;side:Side|'both';opacity:number}){
 const host=useRef<HTMLDivElement>(null);const [error,setError]=useState('');const [loading,setLoading]=useState(true);
 const alpha=useRef(opacity);alpha.current=opacity;
 const envelopes=useRef<THREE.MeshStandardMaterial[]>([]);
 useEffect(()=>{envelopes.current.forEach(m=>{m.opacity=opacity})},[opacity]);
 useEffect(()=>{
  const element=host.current;if(!element)return;
  let closed=false,raf=0;const abort=new AbortController();let renderer:THREE.WebGLRenderer|undefined,observer:ResizeObserver|undefined;
  const views:{scene:THREE.Scene;group:THREE.Group;camera:THREE.OrthographicCamera;controls:OrbitControls;node:HTMLDivElement}[]=[];
  envelopes.current=[];
  const world=(p:number[])=>new THREE.Vector3(...[0,1,2].map(i=>result.index_xyz_to_lps[i]!.slice(0,3).reduce((s,v,j)=>s+v*p[j]!,result.index_xyz_to_lps[i]![3]!)) as [number,number,number]);
  const bounds=new THREE.Box3();
  const rois=result.kidneys.filter(k=>side==='both'||k.side===side);
  rois.forEach(k=>{for(let c=0;c<8;c++)bounds.expandByPoint(world([0,1,2].map(a=>(((c>>a)&1)?k.upper_xyz[a]!:k.lower_xyz[a]!)-.5))) });
  function add(group:THREE.Group,data:Mesh,color:number,transparency=1){
   if(!data.vertices.length)return;
   const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(data.vertices.flat(),3));geometry.setIndex(data.triangles.flat());geometry.computeVertexNormals();
   const material=new THREE.MeshStandardMaterial({color,roughness:.55,metalness:0,transparent:transparency<1,opacity:transparency,depthWrite:transparency===1,side:THREE.DoubleSide});
   group.add(new THREE.Mesh(geometry,material));return material;
  }
  async function start(){try{
   if(bounds.isEmpty())throw Error('Почка не найдена');
   renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setClearColor(0x000000,0);renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));element!.prepend(renderer.domElement);
   const center=bounds.getCenter(new THREE.Vector3()),span=Math.max(...bounds.getSize(new THREE.Vector3()).toArray(),1);
   for(let i=0;i<1;i++){
    const scene=new THREE.Scene();const group=new THREE.Group();scene.add(group);
    scene.add(new THREE.HemisphereLight(0xf5f8ff,0x8793a5,1.2));
    const light=new THREE.DirectionalLight(0xfff3ec,2);light.position.copy(center).add(new THREE.Vector3(-span,-span*2,span*3));scene.add(light);
    const fill=new THREE.DirectionalLight(0xdcecff,.8);fill.position.copy(center).add(new THREE.Vector3(span*2,span,span));scene.add(fill);
    const camera=new THREE.OrthographicCamera(-span,span,span,-span,.01,span*20);camera.up.set(0,0,1);camera.position.copy(center).add(new THREE.Vector3(0,-span*3,0));camera.lookAt(center);
    const node=document.createElement('div');node.className='scene-control';node.style.left='0';node.style.width='100%';element!.appendChild(node);
    const label=document.createElement('span');label.className='scene-caption';label.textContent=side==='both'?'Обе почки · HU >160':`${side==='right'?'Правая':'Левая'} почка · HU >160`;node.appendChild(label);
    const controls=new OrbitControls(camera,node);controls.target.copy(center);controls.enableDamping=false;controls.update();
    views.push({scene,group,camera,controls,node});
    controls.addEventListener('change',()=>{for(const other of views)if(other.controls!==controls){other.camera.position.copy(camera.position);other.camera.quaternion.copy(camera.quaternion);other.camera.zoom=camera.zoom;other.controls.target.copy(controls.target);other.camera.updateProjectionMatrix()}});
   }
   {
    await Promise.all(result.kidneys.filter(k=>side==='both'||k.side===side).map(async k=>{
     const data=await api<KidneyMesh>(`/studies/${result.study_id}/kidneys/${k.side}`,{signal:abort.signal});if(closed)return;
     const m=add(views[0]!.group,data.envelope,0xe9a6b9,alpha.current);if(m)envelopes.current.push(m);
     add(views[0]!.group,data.dense,0xdf8d39);
    }));
    await Promise.all(result.stones.filter(s=>side==='both'||s.side===side).map(async s=>{
     const data=await api<Mesh>(`/studies/${result.study_id}/meshes/${s.id}`,{signal:abort.signal});if(!closed)add(views[0]!.group,data,s.id===selected?0xffe369:0xf6b24b);
    }));
   }
   if(closed)return;
   const resize=()=>{
    const width=element!.clientWidth,height=Math.max(element!.clientHeight,1);renderer!.setSize(width,height);
    for(const v of views){const aspect=width/views.length/height,half=span*.64*Math.max(1,1/aspect);v.camera.left=-half*aspect;v.camera.right=half*aspect;v.camera.top=half;v.camera.bottom=-half;v.camera.updateProjectionMatrix()}
   };observer=new ResizeObserver(resize);observer.observe(element!);resize();setLoading(false);
   const animate=()=>{if(closed)return;const width=element!.clientWidth,height=element!.clientHeight;renderer!.setScissorTest(true);views.forEach((v,i)=>{renderer!.setViewport(i*width/views.length,0,width/views.length,height);renderer!.setScissor(i*width/views.length,0,width/views.length,height);renderer!.render(v.scene,v.camera)});raf=requestAnimationFrame(animate)};animate();
  }catch(e){if(!closed){setError(e instanceof Error?e.message:String(e));setLoading(false)}}}
  void start();return()=>{closed=true;abort.abort();cancelAnimationFrame(raf);observer?.disconnect();views.forEach(v=>{v.controls.dispose();v.node.remove();v.group.traverse(o=>{if(o instanceof THREE.Mesh){o.geometry.dispose();(o.material as THREE.Material).dispose()}})});envelopes.current=[];renderer?.dispose();renderer?.domElement.remove()};
 },[result.study_id,selected,side]);
 return <div className="scene kidney-scene" ref={host} data-kidney-ready={!loading&&!error} data-active-side={side}>{loading&&<div className="scene-message">Построение поверхностей…</div>}{error&&<div className="scene-message error">{error}</div>}</div>;
}
