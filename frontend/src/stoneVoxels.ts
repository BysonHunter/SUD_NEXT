import * as THREE from 'three';

export interface VoxelData {
 shape_zyx:number[];source_shape_zyx:number[];lower_xyz:number[];upper_xyz:number[];
 index_xyz_to_lps:number[][];display_step_xyz:number[];voxel_size_mm:number[];extent_xyz_mm:number[];
 cut_upper_xyz:number[];hu_min:number;hu_max:number;threshold_hu:number;source_voxel_count:number;
 hu:string;palette_rgba:number[];resampled:boolean;sampling:string;
}
export type VoxelGrid=VoxelData&{values:Float32Array};
export function decode(data:VoxelData):VoxelGrid {
 const raw=atob(data.hu);const bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));
 if(bytes.byteLength!==data.shape_zyx.reduce((a,b)=>a*b,4))throw Error('Некорректный размер HU-объёма');
 const values=new Float32Array(bytes.byteLength/4),view=new DataView(bytes.buffer);
 for(let i=0;i<values.length;i++)values[i]=view.getFloat32(i*4,true);
 return {...data,hu:'',values};
}

const vertex=`
precision highp float;
uniform mat4 modelViewMatrix;
uniform mat4 projectionMatrix;
in vec3 position;
out vec3 rayOrigin;
out vec3 rayDirection;
void main(){
 vec4 view=modelViewMatrix*vec4(position,1.0);
 mat4 inverseView=inverse(modelViewMatrix);
 // Orthographic rays are parallel. Their origins vary across the image plane.
 rayOrigin=(inverseView*vec4(view.xy,0.0,1.0)).xyz;
 rayDirection=(inverseView*vec4(0.0,0.0,-1.0,0.0)).xyz;
 gl_Position=projectionMatrix*view;
}`;

const fragment=`
precision highp float;
precision highp sampler3D;
uniform sampler3D huVolume;
uniform sampler2D huPalette;
uniform vec3 gridSize;
uniform vec3 clipUpper;
uniform vec3 voxelMm;
uniform mat3 voxelBasis;
uniform float maxHU;
uniform float minHU;
uniform float density;
uniform float paletteBase;
uniform bool kidneyMode;
in vec3 rayOrigin;
in vec3 rayDirection;
out vec4 outColor;
void main(){
 vec3 ray=normalize(rayDirection);
 // Avoid infinities for an exactly frontal view and box-boundary intersections.
 vec3 safeRay=mix(vec3(1e-8),ray,greaterThan(abs(ray),vec3(1e-8)));
 vec3 tA=-rayOrigin/safeRay,tB=(clipUpper-rayOrigin)/safeRay;
 vec3 entry=min(tA,tB),leave=max(tA,tB);
 float t=max(max(max(entry.x,entry.y),entry.z),0.0);
 float end=min(min(leave.x,leave.y),leave.z);
 if(end<=t)discard;
 vec3 cell=clamp(floor(rayOrigin+(t+1e-4)*ray),vec3(0),gridSize-1.0);
 vec3 direction=sign(safeRay);
 float mmPerT=length(voxelBasis*ray);
 float reference=min(min(voxelMm.x,voxelMm.y),voxelMm.z);
 vec4 accumulated=vec4(0);
 // Each step integrates exactly one voxel segment, in front-to-back order.
 // The server caps every axis at 192, so <=576 boundary crossings suffice.
 for(int iteration=0;iteration<768;iteration++){
  vec3 nextBoundary=cell+step(vec3(0),safeRay);
  vec3 crossing=(nextBoundary-rayOrigin)/safeRay;
  float next=min(min(crossing.x,crossing.y),crossing.z);
  float stop=min(next,end);
  float hu=texelFetch(huVolume,ivec3(cell),0).r;
  if(hu>minHU && stop>t){
   float level=clamp((hu-paletteBase)/max(maxHU-paletteBase,1.0),0.0,1.0);
   vec3 color=texture(huPalette,vec2(level,0.5)).rgb;
   // Density is optical depth per physical distance, not the camera angle.
   float optical=kidneyMode?(0.09+0.12*level):(0.015+2.2*pow(level,3.5));
   float alpha=1.0-exp(-density*optical*(stop-t)*mmPerT/reference);
   vec3 point=rayOrigin+(t+1e-5)*ray;
   vec3 edge=min(fract(point),1.0-fract(point));
   float edges=step(edge.x,0.025)+step(edge.y,0.025)+step(edge.z,0.025);
   color*=edges>1.5?0.73:1.0;
   accumulated.rgb+=(1.0-accumulated.a)*alpha*color;
   accumulated.a+=(1.0-accumulated.a)*alpha;
   if(accumulated.a>0.995)break;
  }
  if(next>=end)break;
  vec3 advance=vec3(lessThanEqual(crossing,vec3(next+1e-5)));
  cell+=advance*direction;t=next;
  if(any(lessThan(cell,vec3(0)))||any(greaterThanEqual(cell,gridSize)))break;
 }
 if(accumulated.a<0.001)discard;
 outColor=vec4(accumulated.rgb/accumulated.a,accumulated.a);
}`;

export function voxelMaterial(data:VoxelGrid,volume:THREE.Data3DTexture,palette:THREE.DataTexture,cut:boolean,kidneyMode=false){
 const size=[...data.shape_zyx].reverse();
 return new THREE.RawShaderMaterial({glslVersion:THREE.GLSL3,vertexShader:vertex,fragmentShader:fragment,
  side:THREE.BackSide,transparent:true,depthWrite:false,
  uniforms:{huVolume:{value:volume},huPalette:{value:palette},gridSize:{value:new THREE.Vector3(...size as [number,number,number])},
   clipUpper:{value:new THREE.Vector3(...(cut?data.cut_upper_xyz.map((n,i)=>n/data.display_step_xyz[i]!):size) as [number,number,number])},
   voxelMm:{value:new THREE.Vector3(...data.voxel_size_mm as [number,number,number])},
   voxelBasis:{value:new THREE.Matrix3().setFromMatrix4(volumeMatrix(data))},
   maxHU:{value:kidneyMode?250:Math.max(data.threshold_hu+1,data.hu_max)},minHU:{value:data.threshold_hu},
   paletteBase:{value:data.threshold_hu},kidneyMode:{value:kidneyMode},density:{value:.8}}});
}

export function volumeMatrix(data:VoxelData){
 const affine=new THREE.Matrix4().set(...data.index_xyz_to_lps.flat() as Parameters<THREE.Matrix4['set']>);
 return affine.multiply(new THREE.Matrix4().makeTranslation(...data.lower_xyz.map(v=>v-.5) as [number,number,number]))
  .multiply(new THREE.Matrix4().makeScale(...data.display_step_xyz as [number,number,number]));
}
