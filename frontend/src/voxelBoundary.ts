// Exterior faces of the occupied display grid; positions use local XYZ voxel boundaries.
export function voxelBoundary(shapeZYX:number[],values:Float32Array,threshold:number,clipUpper?:number[]) {
 const original=[...shapeZYX].reverse();
 const [nx,ny,nz]=original as [number,number,number];
 const upper=original.map((n,i)=>Math.min(n,Math.max(0,clipUpper?.[i]??n)));
 const size=upper.map(Math.ceil);
 const minimum=Math.fround(threshold);
 const occupied=(x:number,y:number,z:number)=>x>=0&&y>=0&&z>=0&&x<size[0]!&&y<size[1]!&&z<size[2]!&&values[(z*ny+y)*nx+x]!>minimum;
 const positions:number[]=[],normals:number[]=[],indices:number[]=[];
 for(let d=0;d<3;d++){
  const u=(d+1)%3,v=(d+2)%3,w=size[u]!,h=size[v]!,mask=new Int8Array(w*h),p=[0,0,0];
  const sample=(a:number,b:number,c:number)=>{p[d]=a;p[u]=b;p[v]=c;return occupied(p[0]!,p[1]!,p[2]!)};
  for(let plane=0;plane<=size[d]!;plane++){
   for(let j=0;j<h;j++)for(let i=0;i<w;i++){const a=sample(plane-1,i,j),b=sample(plane,i,j);mask[j*w+i]=a===b?0:a?1:-1}
   for(let j=0;j<h;j++)for(let i=0;i<w;){
    const sign=mask[j*w+i]!;if(!sign){i++;continue}
    let rw=1,rh=1;while(i+rw<w&&mask[j*w+i+rw]===sign)rw++;
    outer:while(j+rh<h){for(let k=0;k<rw;k++)if(mask[(j+rh)*w+i+k]!==sign)break outer;rh++}
    const base=positions.length/3;
    if(base>=480000)throw new Error("Слишком сложная поверхность; HU-воксели сохранены.");
    for(const [a,b] of [[i,j],[i+rw,j],[i+rw,j+rh],[i,j+rh]]){
     const q=[0,0,0],n=[0,0,0];q[d]=Math.min(plane,upper[d]!);q[u]=Math.min(a!,upper[u]!);q[v]=Math.min(b!,upper[v]!);n[d]=sign;positions.push(...q);normals.push(...n);
    }
    if(sign>0)indices.push(base,base+1,base+2,base,base+2,base+3);else indices.push(base,base+2,base+1,base,base+3,base+2);
    for(let k=0;k<rh;k++)mask.fill(0,(j+k)*w+i,(j+k)*w+i+rw);i+=rw;
   }
  }
 }
 return {positions,normals,indices};
}
