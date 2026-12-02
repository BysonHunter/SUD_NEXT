import * as THREE from 'three';
import {api} from './api';
import {volumeMatrix} from './stoneVoxels';
import type {VoxelGrid} from './stoneVoxels';

type Shell={vertices:number[][];triangles:number[][];coordinate_frame:string};
const cache=new WeakMap<VoxelGrid,Promise<Shell>>();

export async function kidneySurface(data:VoxelGrid,path:string,opacity:number,order:number){
 let request=cache.get(data);
 if(!request){request=api<Shell>(path);cache.set(data,request);void request.catch(()=>cache.delete(data))}
 const shell=await request;
 if(shell.coordinate_frame!=='display_grid_xyz')throw Error('Unexpected kidney coordinate frame');
 const geometry=new THREE.BufferGeometry();
 geometry.setAttribute('position',new THREE.Float32BufferAttribute(shell.vertices.flat(),3));
 geometry.setIndex(shell.triangles.flat());geometry.computeVertexNormals();geometry.computeBoundingSphere();
 const material=new THREE.MeshPhongMaterial({color:0xb49ba5,opacity,transparent:true,
  depthWrite:false,side:THREE.FrontSide,shininess:24,specular:0x9a8b92});
 // A darker, more opaque silhouette clarifies the edge without hiding the stones.
 material.onBeforeCompile=shader=>{shader.fragmentShader=shader.fragmentShader.replace('#include <opaque_fragment>',`
  float kidneyRim=pow(1.0-abs(dot(normalize(normal),normalize(vViewPosition))),2.0);
  outgoingLight*=mix(1.0,0.58,kidneyRim);
  diffuseColor.a=min(0.85,diffuseColor.a*mix(0.50,1.9,kidneyRim));
  #include <opaque_fragment>
 `)};
 material.customProgramCacheKey=()=> 'kidney-rose-grey-rim-v1';
 const mesh=new THREE.Mesh(geometry,material);mesh.matrixAutoUpdate=false;
 mesh.matrix.copy(volumeMatrix(data));mesh.renderOrder=order;return mesh;
}

export function kidneyPalette(){
 const rgba=new Uint8Array(1024),low=new THREE.Color('#d3bfc6'),high=new THREE.Color('#927e88');
 for(let i=0;i<256;i++){const c=low.clone().lerp(high,i/255);c.convertLinearToSRGB();
  rgba.set([Math.round(c.r*255),Math.round(c.g*255),Math.round(c.b*255),255],i*4)}
 return rgba;
}
