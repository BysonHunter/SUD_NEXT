"""Independent, lazy display volumes; base results and measured masks stay immutable."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import threading
from uuid import uuid4
import numpy as np

from .region_growing import METHOD,Parameters,segment_kidney
from ..storage import study_dir,write_json

_locks=[threading.Lock() for _ in range(16)]


def tissue_payload(crop,mask,roi,affine,pink=True):
    from ..voxels import voxel_payload
    if not mask.any():return None
    # Masked cells use a sentinel below the tissue threshold; legitimate HU=0
    # remains visible. Stone payloads keep their existing HU>160 convention.
    values=np.where(mask,np.clip(crop,-30,250) if pink else crop,-1000).astype(np.float32)
    data=voxel_payload(values,roi,affine,threshold_hu=-30.1 if pink else 160,
                       palette='RdPu' if pink else 'inferno',budget=800000)
    original=np.asarray(roi.upper_xyz)-roi.lower_xyz
    step=original/np.asarray(data['shape_zyx'][::-1])
    spacing=np.linalg.norm(np.asarray(affine)[:3,:3],axis=0)
    data.update(source_shape_zyx=original[::-1].tolist(),display_step_xyz=step.tolist(),
        voxel_size_mm=(spacing*step).tolist(),extent_xyz_mm=(spacing*original).tolist(),
        resampled=bool(np.any(step>1)),sampling='sampled_display_context_not_measurements',
        pink_tissue=pink)
    return data


def kidney_volume_for(identity,side,experimental=False,parameters=None):
    from ..viewer import result_for,volume_for
    from ..surfaces import kidney_context
    result=result_for(identity)
    roi=next((k for k in result.kidneys if k.side==side),None)
    if roi is None:raise KeyError(side)
    parameters=parameters or Parameters()
    signature=dict(method=METHOD,display='pink_voxels_v2',experimental=experimental,
        parameters=asdict(parameters),source=result.source_digest,
        affine=result.index_xyz_to_lps,roi=roi.model_dump(mode='json'))
    key=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()[:20]
    root=study_dir(identity)/'run/experiments';name=f'kidney-volume-v2-{side}-{key}'
    cached=root/(name+'.json')
    with _locks[int(key,16)%len(_locks)]:
        if cached.exists():
            try:return json.loads(cached.read_text(encoding='utf-8'))
            except (ValueError,OSError):pass
        _,volume,geometry=volume_for(identity)
        crop,context,dense,_=kidney_context(volume,roi,result.index_xyz_to_lps)
        data=dict(side=side,method=METHOD,display_only=True,status='disabled',cache_key=key,
            warnings=['Розовые воксели: ткани в ROI детектора, а не подтверждённая анатомическая маска.'],
            representation='tissue_roi_voxels')
        tissue_crop,tissue_mask=crop,context
        output=None;retry=False
        if experimental:
            try:
                output=segment_kidney(volume,roi.lower_xyz,roi.upper_xyz,geometry.spacing_xyz,parameters)
                data.update(output.metadata())
                if output.status=='available':
                    lo,hi=roi.lower_xyz,roi.upper_xyz;step=output.step_xyz
                    tissue_crop=volume[lo[2]:hi[2]:step[2],lo[1]:hi[1]:step[1],lo[0]:hi[0]:step[0]]
                    tissue_mask=output.mask
                    data['representation']='experimental_region_growing_voxels'
                else:data['representation']='fallback_tissue_roi_voxels'
            except (ValueError,RuntimeError,MemoryError) as exc:
                retry=True
                data.update(status='failed',representation='fallback_tissue_roi_voxels',
                    warnings=[f'Эксперимент недоступен ({type(exc).__name__}); показаны прежние ткани ROI.'])
        data['tissue']=tissue_payload(tissue_crop,tissue_mask,roi,result.index_xyz_to_lps)
        data['dense']=tissue_payload(crop,dense,roi,result.index_xyz_to_lps,pink=False)
        if output is not None and output.status=='available':
            root.mkdir(parents=True,exist_ok=True)
            mask=root/(name+'.npy');temporary=root/(name+'.'+uuid4().hex+'.tmp')
            try:
                with temporary.open('wb') as stream:np.save(stream,output.mask,allow_pickle=False)
                temporary.replace(mask)
                data['mask_file']=str(Path('experiments')/mask.name).replace(chr(92),'/')
            except OSError:
                retry=True;data['warnings'].append('Маска показана, но её локальный кэш сохранить не удалось.')
            finally:temporary.unlink(missing_ok=True)
        if not retry:
            try:write_json(cached,data)
            except OSError:data['warnings'].append('Кэш визуализации не сохранён; доступен повторный расчёт.')
        return data
