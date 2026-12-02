import {useEffect,useRef,useState} from 'react';
import type {MutableRefObject} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import {api} from './api';
import type {Result,Side} from './types';
import {decode,volumeMatrix,voxelMaterial} from './stoneVoxels';
import type {VoxelData,VoxelGrid} from './stoneVoxels';
import {addSurfaceLights,disposeSurface} from './voxelSurface';
import type {SurfaceMesh} from './voxelSurface';
import {kidneySurface,kidneyPalette} from './kidneySurface';
import {stoneSurface} from './stoneSurface';

type Volume={status:'disabled'|'available'|'rejected'|'failed';warnings:string[];tissue:VoxelData|null;dense:VoxelData|null};
type Asset={shell?:SurfaceMesh;surfacePath?:string|undefined;stonePath?:string|undefined;pending?:boolean;failed?:boolean;data:VoxelGrid;color:number;order:number;surfaceEnabled:boolean;mesh:THREE.Mesh;material:THREE.RawShaderMaterial;volume:THREE.Data3DTexture;palette:THREE.DataTexture};
type Layers={base?:Asset|undefined;experiment?:Asset|undefined;dense?:Asset|undefined;stones:Asset[]};
const sides={right:'Правая почка',left:'Левая почка'};

export default function KidneyVoxelScene({result,selected,side,density,segmented,showDense,surface,front}:{
 result:Result;selected:string;side:Side|'both';density:number;segmented:boolean;showDense:boolean;surface:number;front:MutableRefObject<()=>void>
}){
 const host=useRef<HTMLDivElement>(null),update=useRef(()=>{});
 const options=useRef({density,segmented,showDense,surface});options.current={density,segmented,showDense,surface};
 const volumes=useRef<Partial<Record<Side,Volume>>>({}),experiments=useRef<Partial<Record<Side,Volume>>>({});
 const [surfaceWarning,setSurfaceWarning]=useState('');
 const [surfacesReady,setSurfacesReady]=useState(false),[surfaceLoading,setSurfaceLoading]=useState(false);
 const [ready,setReady]=useState(false),[error,setError]=useState(''),[attempt,setAttempt]=useState(0);
 const [status,setStatus]=useState<Partial<Record<Side,Volume|{status:'loading';warnings:string[]}>>>({});
 useEffect(()=>update.current(),[density,segmented,showDense,surface]);
 useEffect(()=>{
  if(!segmented)return;
  const abort=new AbortController();
  result.kidneys.filter(k=>side==='both'||k.side===side).forEach(k=>{
   const cached=experiments.current[k.side];if(cached&&cached.status!=='failed'){setStatus(v=>({...v,[k.side]:cached}));return}
   setStatus(v=>({...v,[k.side]:{status:'loading',warnings:['Выделение экспериментальной HU-маски…']}}));
   void api<Volume>(`/studies/${result.study_id}/kidneys/${k.side}/volume?experimental=true`,{signal:abort.signal})
    .then(data=>{if(abort.signal.aborted)return;experiments.current[k.side]=data;setStatus(v=>({...v,[k.side]:data}));update.current()})
    .catch(()=>{if(!abort.signal.aborted){const data:Volume={status:'failed',warnings:['Не удалось загрузить эксперимент; показаны прежние ткани ROI.'],tissue:null,dense:null};experiments.current[k.side]=data;setStatus(v=>({...v,[k.side]:data}));update.current()}});
  });
  return()=>abort.abort();
 },[segmented,attempt,result.study_id,side]);
 useEffect(()=>{
  const element=host.current;if(!element)return;
  let closed=false,frame=0,renderer:THREE.WebGLRenderer|undefined,controls:OrbitControls|undefined,observer:ResizeObserver|undefined;
  const scene=new THREE.Scene(),assets:Asset[]=[],layers:Partial<Record<Side,Layers>>={};addSurfaceLights(scene);setSurfaceWarning('');
  let camera:THREE.OrthographicCamera;
  const draw=()=>{if(closed||frame||!renderer)return;frame=requestAnimationFrame(()=>{frame=0;if(!closed)renderer!.render(scene,camera)})};
  function add(data:VoxelData,pink:boolean,order:number,withSurface=true,surfacePath?:string,stonePath?:string):Asset{
   const grid:VoxelGrid=decode(data);const [nz,ny,nx]=grid.shape_zyx as [number,number,number];
   const texture=new THREE.Data3DTexture(grid.values,nx,ny,nz);texture.format=THREE.RedFormat;texture.type=THREE.FloatType;
   texture.minFilter=texture.magFilter=THREE.NearestFilter;texture.unpackAlignment=1;texture.needsUpdate=true;
   const palette=new THREE.DataTexture(pink?kidneyPalette():new Uint8Array(grid.palette_rgba),256,1,THREE.RGBAFormat);palette.needsUpdate=true;
   const material=voxelMaterial(grid,texture,palette,false,pink);
   material.uniforms.density!.value=pink?options.current.density:.8;
   const mesh=new THREE.Mesh(new THREE.BoxGeometry(nx,ny,nz).translate(nx/2,ny/2,nz/2),material);
   mesh.matrixAutoUpdate=false;mesh.matrix.copy(volumeMatrix(grid));mesh.renderOrder=order;scene.add(mesh);
   const asset:Asset={mesh,material,volume:texture,palette,data:grid,color:pink?0xb49ba5:0xdbeaf4,order:order+.5,surfaceEnabled:withSurface,surfacePath,stonePath};assets.push(asset);return asset;
  }
  function sync(){
   for(const kidney of result.kidneys.filter(k=>side==='both'||k.side===side)){
    const layer=layers[kidney.side];if(!layer)continue;
    const experiment=experiments.current[kidney.side];
    if(options.current.segmented&&experiment?.status==='available'&&experiment.tissue&&!layer.experiment){layer.experiment=add(experiment.tissue,true,0,true,`/studies/${result.study_id}/kidneys/${kidney.side}/surface?experimental=true`)}
    const enabled=options.current.segmented&&experiment?.status==='available'&&!!layer.experiment;
    if(layer.base){layer.base.mesh.visible=!enabled;layer.base.material.uniforms.density!.value=options.current.density}
    if(layer.experiment){layer.experiment.mesh.visible=!!enabled;layer.experiment.material.uniforms.density!.value=options.current.density}
    if(layer.dense){layer.dense.mesh.visible=options.current.showDense;layer.dense.material.uniforms.density!.value=.25}
   }
   for(const asset of assets){
    const show=asset.mesh.visible&&asset.surfaceEnabled&&options.current.surface>0;
    if(show&&!asset.shell&&!asset.pending&&!asset.failed){
     asset.pending=true;
     const request=asset.surfacePath?kidneySurface(asset.data,asset.surfacePath,options.current.surface,asset.order):stoneSurface(asset.data,asset.stonePath!,options.current.surface,asset.order);
     void request.then(shell=>{
      if(closed){disposeSurface(shell);return}asset.pending=false;asset.shell=shell;scene.add(shell);sync();
     }).catch(()=>{if(!closed){asset.pending=false;asset.failed=true;setSurfaceWarning('Для части объектов оболочка недоступна; HU-воксели сохранены.');sync()}});
    }
    if(asset.shell){asset.shell.visible=show;asset.shell.material.opacity=options.current.surface}
   }
   const visible=assets.filter(a=>a.surfaceEnabled&&a.mesh.visible);
   setSurfacesReady(options.current.surface>0&&visible.length>0&&visible.every(a=>!!a.shell));
   setSurfaceLoading(options.current.surface>0&&visible.some(a=>a.pending));
   draw();
  }
  update.current=sync;
  async function start(){try{
   const kidneys=result.kidneys.filter(k=>side==='both'||k.side===side),stones=result.stones.filter(s=>side==='both'||s.side===side);
   if(!kidneys.length)throw Error('Почка не найдена');
   const affine=new THREE.Matrix4().set(...result.index_xyz_to_lps.flat() as Parameters<THREE.Matrix4['set']>);
   const bounds=new THREE.Box3();
   for(const roi of [...kidneys,...stones])for(let c=0;c<8;c++)bounds.expandByPoint(new THREE.Vector3(...[0,1,2].map(a=>(((c>>a)&1)?roi.upper_xyz[a]!:roi.lower_xyz[a]!)-.5) as [number,number,number]).applyMatrix4(affine));
   const sphere=bounds.getBoundingSphere(new THREE.Sphere()),center=sphere.center,span=Math.max(1,sphere.radius*2);
   renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setClearColor(0x000000,0);renderer.setPixelRatio(Math.min(devicePixelRatio,1.5));element!.prepend(renderer.domElement);
   renderer.debug.onShaderError=()=>{if(!closed)setError('Видеодрайвер не поддерживает воксельный шейдер. Обновите драйвер или используйте другой компьютер.')};
   camera=new THREE.OrthographicCamera(-span,span,span,-span,.01,span*20);camera.up.set(0,0,1);
   controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=false;
   const frontal=()=>{camera.position.copy(center).add(new THREE.Vector3(0,-span*3,0));camera.zoom=1;camera.up.set(0,0,1);controls!.target.copy(center);camera.lookAt(center);camera.updateProjectionMatrix();controls!.update();draw()};front.current=frontal;
   controls.addEventListener('change',()=>{element!.dataset.camera=JSON.stringify({position:camera.position.toArray(),quaternion:camera.quaternion.toArray(),zoom:camera.zoom});draw()});frontal();
   const resize=()=>{const width=element!.clientWidth,height=Math.max(1,element!.clientHeight),aspect=width/height;
    renderer!.setSize(width,height);const half=sphere.radius*1.1*Math.max(1,1/aspect);camera.left=-half*aspect;camera.right=half*aspect;camera.top=half;camera.bottom=-half;camera.updateProjectionMatrix();draw()};
   observer=new ResizeObserver(resize);observer.observe(element!);resize();
   await Promise.all(kidneys.map(async k=>{
    const data=await api<Volume>(`/studies/${result.study_id}/kidneys/${k.side}/volume`,{signal:abort.signal});if(closed)return;
    volumes.current[k.side]=data;layers[k.side]={base:data.tissue?add(data.tissue,true,0,true,`/studies/${result.study_id}/kidneys/${k.side}/surface`):undefined,dense:data.dense?add(data.dense,false,1,false):undefined,stones:[]};sync();
   }));
   await Promise.all(stones.map(async s=>{const data=await api<VoxelData>(`/studies/${result.study_id}/voxels/${s.id}`,{signal:abort.signal});if(closed)return;
    const asset=add(data,false,s.id===selected?3:2,true,undefined,`/studies/${result.study_id}/stone-surfaces/${s.id}`);layers[s.side]?.stones.push(asset)}));
   if(!closed){sync();setReady(true)}
  }catch(e){if(!closed)setError(String(e))}}
  const abort=new AbortController();void start();
  return()=>{closed=true;abort.abort();update.current=()=>{};front.current=()=>{};cancelAnimationFrame(frame);observer?.disconnect();controls?.dispose();
   assets.forEach(a=>{a.shell?.geometry.dispose();a.shell?.material.dispose();a.mesh.geometry.dispose();a.material.dispose();a.volume.dispose();a.palette.dispose()});renderer?.dispose();renderer?.domElement.remove()};
 },[result.study_id,selected,side]);
 return <>
  <div className="scene kidney-scene" ref={host} data-kidney-ready={ready&&!error} data-active-side={side} data-rendering="pink-voxels" data-surface-overlay={surfacesReady}>
   {surfaceLoading&&<div className="surface-warning" role="status">Построение оболочки в фоновом потоке…</div>}
   {surfaceWarning&&<div className="surface-warning" role="status">{surfaceWarning}</div>}
   {!ready&&!error&&<div className="scene-message">Загрузка розовых вокселей почки и HU-вокселей камней…</div>}
   {error&&<div className="scene-message error" role="alert">{error}</div>}
  </div>
  <div className="kidney-status" role="status" aria-live="polite" data-segmentation-state={segmented?Object.entries(status).map(([k,v])=>`${k}:${v.status}`).join(','):'disabled'}>
   {!segmented?<p>Экспериментальная маска выключена. Показаны розовые воксели тканей внутри ROI детектора.</p>:
    Object.entries(status).map(([k,v])=><div key={k}><strong>{sides[k as Side]}: {v.status==='available'?'экспериментальная маска':v.status==='loading'?'расчёт': 'возврат к тканям ROI'}</strong>{v.warnings.map((w,i)=><p key={i}>{w}</p>)}</div>)}
   {segmented&&Object.values(status).some(v=>v.status==='failed')&&<button onClick={()=>setAttempt(v=>v+1)}>Повторить эксперимент</button>}
  </div>
 </>;
}
