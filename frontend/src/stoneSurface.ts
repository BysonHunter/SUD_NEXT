import * as THREE from 'three';
import {api} from './api';
import type {VoxelGrid} from './stoneVoxels';

type Shell={vertices:number[][];triangles:number[][];coordinate_frame:string;method:string};
const cache=new WeakMap<VoxelGrid,Map<string,Promise<Shell>>>();

export async function stoneSurface(data:VoxelGrid,path:string,opacity:number,order:number,cut=false){
 let entries=cache.get(data);if(!entries){entries=new Map();cache.set(data,entries)}
 const url=path+(cut?'?cut=true':''),saved=entries.get(url);
 const request=saved??api<Shell>(url);
 if(!saved){entries.set(url,request);void request.catch(()=>entries!.delete(url))}
 const shell=await request;
 if(shell.coordinate_frame!=='patient_LPS_mm'||shell.method!=='marching-cubes-taubin-v1')throw Error('Unexpected stone surface');
 const geometry=new THREE.BufferGeometry();
 geometry.setAttribute('position',new THREE.Float32BufferAttribute(shell.vertices.flat(),3));
 geometry.setIndex(shell.triangles.flat());geometry.computeVertexNormals();geometry.computeBoundingSphere();
 const material=new THREE.MeshPhongMaterial({color:0xdbeaf4,opacity,transparent:true,
  depthWrite:false,side:THREE.FrontSide,shininess:30,specular:0x758594});
 const mesh=new THREE.Mesh(geometry,material);mesh.matrixAutoUpdate=false;mesh.renderOrder=order;return mesh;
}
