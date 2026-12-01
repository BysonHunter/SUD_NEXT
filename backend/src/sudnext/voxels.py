"""Bounded display HU grids. Original masks and all measurements stay immutable."""
import base64
import numpy as np

MAX_DISPLAY_VOXELS=1_000_000
MAX_AXIS=192


def display_grid(values,budget=MAX_DISPLAY_VOXELS,max_axis=MAX_AXIS,threshold_hu=160):
    shape=np.asarray(values.shape,dtype=int)
    if len(shape)!=3 or np.any(shape<1):raise ValueError('Invalid stone grid')
    factor=1
    while True:
        target=(shape+factor-1)//factor
        if target.max()<=max_axis and int(np.prod(target))<=budget:break
        factor+=1
    display=np.full(tuple(target),min(0.,threshold_hu),dtype=np.float32)
    counts=np.zeros(tuple(target),dtype=np.uint32) if factor>1 else None
    ybin=np.minimum(target[1]-1,((np.arange(shape[1])+.5)*target[1]/shape[1]).astype(int))
    xbin=np.minimum(target[2]-1,((np.arange(shape[2])+.5)*target[2]/shape[2]).astype(int))
    bins=(ybin[:,None]*target[2]+xbin).ravel()
    total=0;low=float('inf');high=float(threshold_hu)
    sums=np.zeros(tuple(target),dtype=np.float64) if factor>1 else None
    for z in range(shape[0]):
        plane=np.asarray(values[z],dtype=np.float32)
        valid=np.isfinite(plane)&(plane>threshold_hu)
        number=int(valid.sum());total+=number
        if number:low=min(low,float(plane[valid].min()));high=max(high,float(plane[valid].max()))
        if factor==1:display[z]=np.where(valid,plane,min(0.,threshold_hu))
        else:
            layer=min(target[0]-1,int((z+.5)*target[0]/shape[0]));flat=valid.ravel()
            sums[layer]+=np.bincount(bins[flat],weights=plane.ravel()[flat],minlength=int(target[1]*target[2])).reshape(tuple(target[1:]))
            counts[layer]+=np.bincount(bins[flat],minlength=int(target[1]*target[2])).reshape(tuple(target[1:])).astype(np.uint32)
    if not total:raise ValueError('No occupied voxels above the display threshold')
    if factor>1:np.divide(sums,counts,out=display,where=counts>0)
    return display,dict(source_voxel_count=total,hu_min=low,hu_max=high,resampled=factor>1,
                       sampling='occupied_voxel_mean_on_uniform_grid' if factor>1 else 'original_voxels')


def voxel_payload(values,stone,affine,threshold_hu=160,palette='inferno',**limits):
    display,info=display_grid(values,threshold_hu=threshold_hu,**limits)
    original=np.asarray(values.shape[::-1],dtype=int)
    step=original/np.asarray(display.shape[::-1])
    spacing=np.linalg.norm(np.asarray(affine)[:3,:3],axis=0)
    from matplotlib import colormaps
    return dict(shape_zyx=list(display.shape),source_shape_zyx=list(values.shape),
                lower_xyz=list(stone.lower_xyz),upper_xyz=list(stone.upper_xyz),
                index_xyz_to_lps=affine,display_step_xyz=step.tolist(),
                voxel_size_mm=(spacing*step).tolist(),extent_xyz_mm=(spacing*original).tolist(),
                # Keep a one-cell-thick axis visible. Other axes use the same
                # 15% whole-voxel rounding as the previous full/cut view.
                cut_upper_xyz=np.maximum(1,original-np.ceil(.15*original).astype(int)).tolist(),
                threshold_hu=threshold_hu,cut_fraction=.15,encoding='base64-float32-le-zyx',
                hu=base64.b64encode(display.astype('<f4',copy=False).tobytes(order='C')).decode('ascii'),
                palette_rgba=colormaps[palette](np.linspace(.45,.85,256) if palette=='RdPu' else np.linspace(0,1,256),bytes=True).ravel().tolist(),
                coordinate_frame='patient_LPS_mm',display_only=True,**info)
