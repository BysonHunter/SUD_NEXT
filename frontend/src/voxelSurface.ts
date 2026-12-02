import * as THREE from 'three';
import {volumeMatrix} from './stoneVoxels';
import type {VoxelGrid} from './stoneVoxels';
type Boundary={positions:Float32Array;normals:Float32Array;indices:Uint32Array};
let worker:Worker|undefined,sequence=0;
const pending=new Map<number,{resolve:(value:Boundary)=>void;reject:(reason:Error)=>void}>();
const cache=new WeakMap<VoxelGrid,Map<string,Promise<Boundary>>>();

function boundary(data:VoxelGrid,cut:boolean){
 let entries=cache.get(data);if(!entries){entries=new Map();cache.set(data,entries)}
 const key=cut?'cut':'full',saved=entries.get(key);if(saved)return saved;
 const request=new Promise<Boundary>((resolve,reject)=>{
  try{
   if(!worker){
    worker=new Worker(new URL('./voxelBoundary.worker.ts',import.meta.url),{type:'module'});
    worker.onmessage=(event:MessageEvent<Boundary&{id:number;error?:string}>)=>{
     const job=pending.get(event.data.id);if(!job)return;pending.delete(event.data.id);
     if(event.data.error)job.reject(Error(event.data.error));else job.resolve(event.data);
    };
    worker.onerror=()=>{for(const job of pending.values())job.reject(Error('Фоновый расчёт оболочки недоступен'));pending.clear();worker?.terminate();worker=undefined};
   }
   const id=++sequence,values=data.values.slice();pending.set(id,{resolve,reject});
   try{worker.postMessage({id,shape:data.shape_zyx,values,threshold:data.threshold_hu,
    upper:cut?data.cut_upper_xyz.map((n,i)=>n/data.display_step_xyz[i]!):undefined},[values.buffer])}
   catch(error){pending.delete(id);reject(error instanceof Error?error:Error(String(error)))}
  }catch(error){reject(error instanceof Error?error:Error(String(error)))}
 });
 entries.set(key,request);void request.catch(()=>entries!.delete(key));return request;
}

// Exact exterior of the occupied DISPLAY grid, in the same voxel-boundary
// coordinates as the ray marcher. Greedy rectangles merge coplanar faces.
// This is not a new segmentation or a measurement mesh.
export async function surfaceGeometry(data:VoxelGrid,cut=false){
 const mesh=await boundary(data,cut),geometry=new THREE.BufferGeometry();
 geometry.setAttribute('position',new THREE.BufferAttribute(mesh.positions,3));
 geometry.setAttribute('normal',new THREE.BufferAttribute(mesh.normals,3));
 geometry.setIndex(new THREE.BufferAttribute(mesh.indices,1));geometry.computeBoundingSphere();return geometry;
}
export async function voxelSurface(data:VoxelGrid,color:number,opacity:number,order:number,cut=false){
 const mesh=new THREE.Mesh(await surfaceGeometry(data,cut),new THREE.MeshPhongMaterial({color,opacity,transparent:true,depthWrite:false,side:THREE.FrontSide,shininess:18,specular:0x526372}));
 mesh.matrixAutoUpdate=false;mesh.matrix.copy(volumeMatrix(data));mesh.renderOrder=order;return mesh;
}
export type SurfaceMesh=Awaited<ReturnType<typeof voxelSurface>>;
export function disposeSurface(mesh:SurfaceMesh){mesh.geometry.dispose();mesh.material.dispose()}

export function addSurfaceLights(scene:THREE.Scene){
 scene.add(new THREE.HemisphereLight(0xe9f7ff,0x798da3,1.8));
 const key=new THREE.DirectionalLight(0xffffff,2);key.position.set(-1,-2,3);scene.add(key);
}
