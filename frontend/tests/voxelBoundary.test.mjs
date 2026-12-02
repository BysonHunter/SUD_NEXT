import {test} from 'node:test';
import assert from 'node:assert/strict';
import {voxelBoundary} from '../src/voxelBoundary.ts';

const mesh=(shape,values,threshold=160,clip)=>voxelBoundary(shape,new Float32Array(values),threshold,clip);
const points=m=>Array.from({length:m.positions.length/3},(_,i)=>m.positions.slice(i*3,i*3+3));
function areaAndVolume(m){
 const p=points(m);let area=0,volume=0;
 for(let i=0;i<m.indices.length;i+=3){
  const [a,b,c]=m.indices.slice(i,i+3).map(j=>p[j]);
  const u=b.map((x,j)=>x-a[j]),v=c.map((x,j)=>x-a[j]);
  const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
  const expected=m.normals.slice(m.indices[i]*3,m.indices[i]*3+3);
  assert.ok(n.reduce((s,x,j)=>s+x*expected[j],0)>0,'outward winding');
  area+=Math.hypot(...n)/2;volume+=a.reduce((s,x,j)=>s+x*n[j],0)/6;
 }
 return {area,volume};
}
test('single occupied voxel: six faces, outward normals, exact volume',()=>{
 const m=mesh([1,1,1],[500]);assert.equal(m.indices.length,36);const a=areaAndVolume(m);assert.equal(a.area,6);assert.ok(Math.abs(a.volume-1)<1e-10);
});
test('coplanar faces merge and internal faces disappear',()=>{
 const m=mesh([1,1,2],[400,600]);assert.equal(m.indices.length,36);const a=areaAndVolume(m);assert.equal(a.area,10);assert.ok(Math.abs(a.volume-2)<1e-10);
});
test('empty and equality at the threshold',()=>assert.equal(mesh([1,1,3],[0,160,20]).indices.length,0));
test('renal mask: float32 sentinel is excluded; zero HU is valid',()=>{
 const m=mesh([1,1,2],[-30.1,0],-30.1);assert.ok(points(m).every(p=>p[0]>=1));assert.ok(Math.abs(areaAndVolume(m).volume-1)<1e-10);
});
test('fractional display-grid cut clips shell on the same boundary',()=>{
 const m=mesh([2,2,2],Array(8).fill(500),160,[1.5,1.25,1]);assert.ok(points(m).every(p=>p[0]<=1.5&&p[1]<=1.25&&p[2]<=1));assert.ok(Math.abs(areaAndVolume(m).volume-1.875)<1e-10);
});
test('ZYX indexing and disconnected components',()=>{
 const m=mesh([2,2,3],[0,0,500,0,0,0,500,0,0,0,0,0]);const a=areaAndVolume(m);assert.equal(a.area,12);assert.ok(Math.abs(a.volume-2)<1e-10);assert.ok(points(m).some(p=>p[0]===3&&p[2]===0));
});
test('irregular masks preserve exposed area and occupied volume',()=>{
 let seed=123456;
 for(let trial=0;trial<20;trial++){
  const nx=5,ny=4,nz=3;
  const values=Array.from({length:nx*ny*nz},()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed%3===0?500:0});
  const occupied=(x,y,z)=>x>=0&&y>=0&&z>=0&&x<nx&&y<ny&&z<nz&&values[(z*ny+y)*nx+x]>160;
  let area=0,volume=0;
  for(let z=0;z<nz;z++)for(let y=0;y<ny;y++)for(let x=0;x<nx;x++)if(occupied(x,y,z)){
   volume++;for(const [dx,dy,dz] of [[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]])if(!occupied(x+dx,y+dy,z+dz))area++;
  }
  const a=areaAndVolume(mesh([nz,ny,nx],values));assert.equal(a.area,area);assert.ok(Math.abs(a.volume-volume)<1e-8);
 }
});
