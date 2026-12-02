import {voxelBoundary} from './voxelBoundary';

self.onmessage=(event:MessageEvent<{id:number;shape:number[];values:Float32Array;threshold:number;upper?:number[]}>)=>{
 const {id,shape,values,threshold,upper}=event.data;
 try{
  const mesh=voxelBoundary(shape,values,threshold,upper);
  const positions=new Float32Array(mesh.positions),normals=new Float32Array(mesh.normals),indices=new Uint32Array(mesh.indices);
  self.postMessage({id,positions,normals,indices},{transfer:[positions.buffer,normals.buffer,indices.buffer]});
 }catch(error){self.postMessage({id,error:error instanceof Error?error.message:String(error)})}
};
