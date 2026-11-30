import {useEffect,useMemo,useRef,useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import {api} from './api';
import type {Result,Stone} from './types';
import {decode,volumeMatrix,voxelMaterial} from './stoneVoxels';
import type {VoxelData,VoxelGrid} from './stoneVoxels';
import './stone-voxels.css';

export default function StoneVoxelPanel({result,stone,layer,compact=false,onExpand}:{result:Result;stone:Stone;layer:number;compact?:boolean;onExpand?:()=>void}){
 const [data,setData]=useState<VoxelGrid>();const [error,setError]=useState('');
 const [density,setDensity]=useState(.8);const [threshold,setThreshold]=useState(160);const [front,setFront]=useState(0);
 const [draft,setDraft]=useState('160');
 useEffect(()=>{const abort=new AbortController();setData(undefined);setError('');setDensity(.8);setThreshold(160);setDraft('160');
  void api<VoxelData>(`/studies/${result.study_id}/voxels/${stone.id}`,{signal:abort.signal}).then(value=>{if(!abort.signal.aborted)setData(decode(value))}).catch(e=>{if(!abort.signal.aborted)setError(String(e))});
  return()=>abort.abort()},[result.study_id,stone.id]);
 return <section className={'stone-voxel-panel '+(compact?'stone-overview':'stone-expanded')} data-stone-voxels={stone.id}>
  <header><div><span className="eyebrow">СТРУКТУРА КАМНЯ · HU</span><h2>{stone.side==='right'?'Правая':'Левая'} почка · {stone.id}</h2></div>{onExpand&&<button onClick={onExpand}>Развернуть 3D ↗</button>}</header>
  {!data&&!error&&<p className="voxel-message">Загрузка HU-вокселей…</p>}{error&&<p className="voxel-message error" role="alert">{error}</p>}
  {data&&<>
   <div className="voxel-views">{compact&&<HUSlice data={data} layer={layer} representative={stone.layer}/>}
    <VoxelScene data={data} density={density} threshold={threshold} front={front}/>
    <HUScale data={data}/>
   </div>
   <div className="voxel-tools"><label>Непрозрачность <input aria-label="Непрозрачность HU-вокселей" type="range" min=".15" max="2" step=".05" value={density} onChange={e=>setDensity(Number(e.target.value))}/></label>
    <label>Показывать HU &gt; <input aria-label="Нижняя граница HU вокселей" type="number" min="160" max={Math.max(160,Math.ceil(data.hu_max)-1)} value={draft}
     onChange={e=>{setDraft(e.target.value);const value=Number(e.target.value);if(value>=160&&value<data.hu_max)setThreshold(value)}}
     onBlur={()=>{const value=Math.min(Math.max(160,Number(draft)),Math.max(160,data.hu_max-1));setThreshold(value);setDraft(String(value))}}/></label>
    <button onClick={()=>setFront(v=>v+1)}>Вид спереди ↺</button><button onClick={()=>{setDensity(.8);setThreshold(160);setDraft('160')}}>Сброс HU</button>
   </div>
   <p className="voxel-note">Цвет соответствует HU; плотные воксели менее прозрачны. Полный объём и срез 15% по X, Y, Z имеют одинаковый масштаб; камеры связаны.
    {' '}Размеры ROI: {data.extent_xyz_mm.map(v=>v.toFixed(2)).join(' × ')} мм. Изменение отображения не меняет расчётные параметры.
    {data.resampled&&' Крупный объём для отображения усреднён; исходная маска и измерения сохранены.'}</p>
  </>}
 </section>;
}

function HUScale({data}:{data:VoxelGrid}){
 const colors=Array.from({length:9},(_,i)=>{const n=Math.round(i*255/8)*4;return `rgb(${data.palette_rgba.slice(n,n+3).join(',')})`});
 return <div className="hu-scale" aria-label={`Цветовая шкала от 160 до ${Math.round(data.hu_max)} HU`}><b>HU</b><div className="hu-scale-body"><div className="hu-gradient" style={{background:`linear-gradient(to top,${colors.join(',')})`}}/><div className="hu-ticks">{[1,.75,.5,.25,0].map(t=><span key={t}>{Math.round(160+t*(data.hu_max-160))}</span>)}</div></div></div>;
}

function HUSlice({data,layer,representative}:{data:VoxelGrid;layer:number;representative:number}){
 const [nz,ny,nx]=data.shape_zyx as [number,number,number];
 const actual=layer>=data.lower_xyz[1]!&&layer<data.upper_xyz[1]!?layer:representative;
 const y=Math.max(0,Math.min(ny-1,Math.floor((actual-data.lower_xyz[1]!+.5)/data.display_step_xyz[1]!)));
 const url=useMemo(()=>{
  const canvas=document.createElement('canvas');canvas.width=nx;canvas.height=nz;const ctx=canvas.getContext('2d')!;
  const image=ctx.createImageData(nx,nz);
  for(let z=0;z<nz;z++)for(let x=0;x<nx;x++){
   const hu=data.values[(z*ny+y)*nx+x]!,pixel=((nz-z-1)*nx+x)*4;
   const index=Math.max(0,Math.min(255,Math.round(255*(hu-160)/Math.max(1,data.hu_max-160))))*4;
   image.data.set(hu>160?data.palette_rgba.slice(index,index+4):[0,0,0,0],pixel);
  }
  ctx.putImageData(image,0,0);return canvas.toDataURL();
 },[data,y,nx,ny,nz]);
 const [width,,height]=data.extent_xyz_mm as [number,number,number];
 return <figure className="hu-slice"><figcaption>Срез HU · слой {actual}</figcaption>
  <div className="hu-slice-image"><svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" aria-label={`Плотность камня на корональном слое ${actual}`}>
   {/* Pixels can be anisotropic. Map the raster to its physical millimetre
       extent; only the outer SVG preserves the physical aspect ratio. */}
   <image href={url} width={width} height={height} preserveAspectRatio="none" style={{imageRendering:'pixelated'}}/>
  </svg></div>
  <div className="hu-slice-extent"><span>0</span><span>X: {width.toFixed(1)} мм · Z: {height.toFixed(1)} мм</span></div>
 </figure>;
}

type View={scene:THREE.Scene;camera:THREE.OrthographicCamera;controls:OrbitControls;node:HTMLDivElement};
function VoxelScene({data,density,threshold,front}:{data:VoxelGrid;density:number;threshold:number;front:number}){
 const host=useRef<HTMLDivElement>(null);const [error,setError]=useState('');const [ready,setReady]=useState(false);
 const materials=useRef<THREE.RawShaderMaterial[]>([]),draw=useRef(()=>{}),frontal=useRef(()=>{});
 useEffect(()=>{materials.current.forEach(m=>{m.uniforms.density!.value=density;m.uniforms.minHU!.value=threshold});draw.current()},[density,threshold]);
 useEffect(()=>{if(front)frontal.current()},[front]);
 useEffect(()=>{
  const element=host.current;if(!element)return;
  let renderer:THREE.WebGLRenderer|undefined,observer:ResizeObserver|undefined,frame=0,closed=false,shaderFailed=false;
  const views:View[]=[],geometries:THREE.BufferGeometry[]=[],labels:THREE.Texture[]=[],owned:THREE.Material[]=[];
  const [nz,ny,nx]=data.shape_zyx as [number,number,number];
  const texture=new THREE.Data3DTexture(data.values,nx,ny,nz);texture.format=THREE.RedFormat;texture.type=THREE.FloatType;
  texture.minFilter=texture.magFilter=THREE.NearestFilter;texture.unpackAlignment=1;texture.needsUpdate=true;
  const palette=new THREE.DataTexture(new Uint8Array(data.palette_rgba),256,1,THREE.RGBAFormat);palette.minFilter=palette.magFilter=THREE.LinearFilter;palette.needsUpdate=true;
  const matrix=volumeMatrix(data),bounds=new THREE.Box3();
  for(let c=0;c<8;c++)bounds.expandByPoint(new THREE.Vector3(c&1?nx:0,c&2?ny:0,c&4?nz:0).applyMatrix4(matrix));
  const center=bounds.getCenter(new THREE.Vector3()),span=Math.max(...bounds.getSize(new THREE.Vector3()).toArray(),1);
  function render(){if(closed||!renderer)return;const width=element!.clientWidth,height=element!.clientHeight;renderer.setScissorTest(true);
   element!.dataset.cameras=JSON.stringify(views.map(v=>v.camera.position.toArray()));
   views.forEach((v,i)=>{renderer!.setViewport(i*width/2,0,width/2,height);renderer!.setScissor(i*width/2,0,width/2,height);renderer!.render(v.scene,v.camera)});
  }
  function requestDraw(){if(!frame&&!closed)frame=requestAnimationFrame(()=>{frame=0;render()})}
  function sprite(scene:THREE.Scene,text:string,position:THREE.Vector3){
   const canvas=document.createElement('canvas');canvas.width=256;canvas.height=64;const ctx=canvas.getContext('2d')!;
   ctx.font='600 28px Segoe UI';ctx.fillStyle='#304d65';ctx.textAlign='center';ctx.fillText(text,128,42);
   const texture=new THREE.CanvasTexture(canvas);texture.colorSpace=THREE.SRGBColorSpace;labels.push(texture);const material=new THREE.SpriteMaterial({map:texture,depthTest:false,transparent:true});owned.push(material);
   const label=new THREE.Sprite(material);label.position.copy(position);label.scale.set(span*.33,span*.0825,1);label.renderOrder=5;scene.add(label);
  }
  setReady(false);setError('');materials.current=[];
  try{
   renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setClearColor(0x000000,0);renderer.setPixelRatio(Math.min(devicePixelRatio,1.25));
   renderer.debug.onShaderError=(gl,program)=>{shaderFailed=true;console.error('SUD voxel shader:',gl.getProgramInfoLog(program))};
   element.prepend(renderer.domElement);
   for(let i=0;i<2;i++){
    const scene=new THREE.Scene();
    const geometry=new THREE.BoxGeometry(nx,ny,nz).translate(nx/2,ny/2,nz/2);geometries.push(geometry);
    const material=voxelMaterial(data,texture,palette,Boolean(i));material.uniforms.density!.value=density;material.uniforms.minHU!.value=threshold;materials.current.push(material);
    const mesh=new THREE.Mesh(geometry,material);mesh.matrixAutoUpdate=false;mesh.matrix.copy(matrix);scene.add(mesh);
    const outline=new THREE.Box3Helper(bounds,0x8ca2b5);scene.add(outline);geometries.push(outline.geometry);owned.push(outline.material as THREE.Material);
    const origin=bounds.min.clone();sprite(scene,'0',origin.clone().add(new THREE.Vector3(-span*.05,0,-span*.025)));
    const directions=[new THREE.Vector3(1,0,0),new THREE.Vector3(0,1,0),new THREE.Vector3(0,0,1)];
    const sizes=bounds.getSize(new THREE.Vector3()).toArray();
    directions.forEach((axis,a)=>{
     const end=origin.clone().addScaledVector(axis,sizes[a]!);
     const lineGeometry=new THREE.BufferGeometry().setFromPoints([origin,end]);geometries.push(lineGeometry);
     const lineMaterial=new THREE.LineBasicMaterial({color:0x526f88});owned.push(lineMaterial);scene.add(new THREE.Line(lineGeometry,lineMaterial));
     sprite(scene,`${['X','Y','Z'][a]} ${sizes[a]!.toFixed(1)} мм`,end.clone().addScaledVector(axis,span*.08));
    });
    const camera=new THREE.OrthographicCamera(-span,span,span,-span,.01,span*20);camera.up.set(0,0,1);
    camera.position.copy(center).add(new THREE.Vector3(span*.7,-span*3,span*.45));camera.lookAt(center);
    const node=document.createElement('div');node.className='scene-control';node.style.left=(i*50)+'%';node.style.width='50%';element.appendChild(node);
    const label=document.createElement('span');label.className='scene-caption';label.textContent=i?'Срез 15% по X, Y, Z':'Полный объём';node.appendChild(label);
    const controls=new OrbitControls(camera,node);controls.target.copy(center);controls.enableDamping=false;controls.minZoom=.2;controls.maxZoom=20;controls.update();
    views.push({scene,camera,controls,node});
    controls.addEventListener('change',()=>{
     for(const other of views)if(other.controls!==controls){other.camera.position.copy(camera.position);other.camera.quaternion.copy(camera.quaternion);other.camera.zoom=camera.zoom;other.controls.target.copy(controls.target);other.camera.updateProjectionMatrix()}
     requestDraw();
    });
   }
   const resize=()=>{
    const width=element.clientWidth,height=Math.max(1,element.clientHeight);renderer!.setSize(width,height);
    const aspect=width/2/height,half=span*.73*Math.max(1,1/aspect);
    views.forEach(v=>{v.camera.left=-half*aspect;v.camera.right=half*aspect;v.camera.top=half;v.camera.bottom=-half;v.camera.updateProjectionMatrix()});requestDraw();
   };
   observer=new ResizeObserver(resize);observer.observe(element);resize();render();
   if(shaderFailed)throw Error('Не удалось построить HU-воксели: ошибка WebGL.');
   draw.current=requestDraw;frontal.current=()=>{views.forEach(v=>{v.camera.position.copy(center).add(new THREE.Vector3(0,-span*3,0));v.camera.zoom=1;v.controls.target.copy(center);v.camera.lookAt(center);v.camera.updateProjectionMatrix();v.controls.update()});requestDraw()};
   setReady(true);
  }catch(e){setError(e instanceof Error?e.message:String(e))}
  return()=>{closed=true;cancelAnimationFrame(frame);observer?.disconnect();draw.current=()=>{};frontal.current=()=>{};
   views.forEach(v=>{v.controls.dispose();v.node.remove()});geometries.forEach(g=>g.dispose());materials.current.forEach(m=>m.dispose());owned.forEach(m=>m.dispose());labels.forEach(t=>t.dispose());
   materials.current=[];texture.dispose();palette.dispose();renderer?.dispose();renderer?.domElement.remove();
  };
 },[data]);
 return <div className="scene voxel-scene" ref={host} data-voxel-ready={ready} data-grid-shape={data.shape_zyx.join(',')}>
  {!ready&&!error&&<div className="scene-message">Построение HU-вокселей…</div>}{error&&<div className="scene-message error" role="alert">{error}</div>}
 </div>;
}
