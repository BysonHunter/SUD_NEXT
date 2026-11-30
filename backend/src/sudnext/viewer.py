"""Render views from HU data on demand; meshes are disposable display artifacts."""
from functools import lru_cache
from io import BytesIO
import json
import numpy as np
from PIL import Image
from .core.geometry import plane_array
from .core.models import AnalysisResult
from .pipeline import load_volume
from .storage import study_dir,write_json


def result_for(identity):
    return AnalysisResult.model_validate_json((study_dir(identity)/'run/result.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=4)
def volume_for(identity):
    return load_volume(study_dir(identity))


def image_png(identity,plane,index,center,width,stone_id=None):
    _,volume,_ = volume_for(identity)
    section = plane_array(volume,plane,index)
    image = np.rint(np.clip((section.astype(np.float32)-(center-width/2))/width,0,1)*255).astype(np.uint8)
    rgb = np.repeat(image[...,None],3,axis=2)
    if stone_id:
        result = result_for(identity)
        stone = next((s for s in result.stones if s.id==stone_id),None)
        if stone is None: raise KeyError(stone_id)
        values = np.load(study_dir(identity)/'run'/stone.mask_file,allow_pickle=False)
        lo,hi = stone.lower_xyz,stone.upper_xyz
        if plane=='coronal' and lo[1]<=index<hi[1]:
            overlay = values[::-1,index-lo[1],:]>160
            row,col = volume.shape[0]-hi[2],lo[0]
        elif plane=='axial' and lo[2]<=index<hi[2]:
            overlay = values[index-lo[2],:,:]>160
            row,col = lo[1],lo[0]
        elif plane=='sagittal' and lo[0]<=index<hi[0]:
            overlay = values[::-1,:,index-lo[0]]>160
            row,col = volume.shape[0]-hi[2],lo[1]
        else: overlay = None
        if overlay is not None:
            region = rgb[row:row+overlay.shape[0],col:col+overlay.shape[1]]
            region[overlay] = (.5*region[overlay]+.5*np.array([250,160,45])).astype(np.uint8)
    stream = BytesIO()
    Image.fromarray(rgb).save(stream,format='PNG')
    return stream.getvalue()


def mesh_for(identity,stone_id,cut=False):
    root = study_dir(identity)
    result = result_for(identity)
    stone = next((s for s in result.stones if s.id==stone_id),None)
    if stone is None: raise KeyError(stone_id)
    cached = root/'run'/f'mesh-v2-{stone.id}-{"cut" if cut else "full"}.json'
    if cached.exists(): return json.loads(cached.read_text())
    values = np.load(root/'run'/stone.mask_file,allow_pickle=False)
    from .surfaces import surface
    visible = values.copy()
    if cut:
        # Exactly the same fixed ROI/camera as the complete view; remove 15% at
        # the positive end of each index axis, rounded to at least one voxel.
        for axis,size in enumerate(visible.shape):
            region = [slice(None)]*3
            region[axis] = slice(max(0,size-max(1,int(np.ceil(.15*size)))),None)
            visible[tuple(region)] = 0
    data = surface(visible>160,stone.lower_xyz,result.index_xyz_to_lps, budget=30000)
    # Inner HU layers increase opacity/density without altering measured masks.
    data['layers'] = [dict(threshold_hu=float(t),mesh=surface(visible>t,stone.lower_xyz,
                       result.index_xyz_to_lps,budget=10000)) for t in
                       np.linspace(160,stone.metrics.hu_max,4)[1:-1]]
    data['cut_fraction'] = .15 if cut else 0
    write_json(cached,data)
    return data


def kidney_for(identity,side):
    result = result_for(identity)
    roi = next((r for r in result.kidneys if r.side==side),None)
    if roi is None: raise KeyError(side)
    cached = study_dir(identity)/'run'/f'kidney-v1-{side}.json'
    if cached.exists(): return json.loads(cached.read_text())
    from .surfaces import kidney_surfaces
    _,volume,_ = volume_for(identity)
    data = kidney_surfaces(volume,roi,result.index_xyz_to_lps)
    write_json(cached,data)
    return data


def voxels_for(identity,stone_id):
    result=result_for(identity)
    stone=next((s for s in result.stones if s.id==stone_id),None)
    if stone is None:raise KeyError(stone_id)
    from .pipeline import safe_child
    root=study_dir(identity)/'run'
    cached=safe_child(root,f'voxels-v1-{stone.id}.json')
    if cached.exists():return json.loads(cached.read_text(encoding='utf-8'))
    values=np.load(safe_child(root,stone.mask_file),mmap_mode='r',allow_pickle=False)
    try:
        if tuple(values.shape[::-1])!=tuple(np.asarray(stone.upper_xyz)-stone.lower_xyz):
            raise ValueError('Stone mask dimensions differ from its ROI')
        from .voxels import voxel_payload
        data=voxel_payload(values,stone,result.index_xyz_to_lps)
    finally:values._mmap.close()
    write_json(cached,data)
    return data
