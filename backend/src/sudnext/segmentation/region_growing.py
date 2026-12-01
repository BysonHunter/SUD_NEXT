"""Conservative seeded HU component experiment; not an anatomical model.

An ellipsoid restricts seed placement only, never the output boundary. Homogeneous
and strongly leaking ROIs are rejected instead of displaying a fabricated organ.
All thresholds are research heuristics, not validated quality/confidence scores.
"""
from dataclasses import asdict,dataclass
import numpy as np
from scipy import ndimage as ndi

METHOD='adaptive_seeded_hu_components_v2'


@dataclass(frozen=True)
class Parameters:
    target_mm:float=1.2
    sigma_mm:float=1.0
    opening_mm:float=1.0
    hu_min:float=15.0
    hu_max:float=250.0
    max_voxels:int=800000
    max_axis:int=192

    def __post_init__(self):
        if (not np.isfinite([self.target_mm,self.sigma_mm,self.opening_mm,self.hu_min,self.hu_max]).all()
                or self.target_mm<=0 or self.sigma_mm<0 or self.opening_mm<0
                or self.hu_min>=self.hu_max or not isinstance(self.max_voxels,int) or self.max_voxels<125
                or not isinstance(self.max_axis,int) or self.max_axis<5):
            raise ValueError('Invalid segmentation parameters')


@dataclass(frozen=True)
class Segmentation:
    mask:np.ndarray
    step_xyz:tuple[int,int,int]
    status:str
    warnings:tuple[str,...]
    diagnostics:dict
    parameters:Parameters

    def metadata(self):
        return dict(method=METHOD,status=self.status,warnings=list(self.warnings),
                    step_xyz=list(self.step_xyz),diagnostics=self.diagnostics,
                    parameters=asdict(self.parameters),display_only=True)


def physical_ball(radius,spacing_zyx):
    radii=np.ceil(radius/spacing_zyx).astype(int)
    axes=np.ogrid[tuple(slice(-r,r+1) for r in radii)]
    return sum((axis*spacing)**2 for axis,spacing in zip(axes,spacing_zyx))<=radius**2+1e-9


def segment_kidney(volume,lower_xyz,upper_xyz,spacing_xyz,parameters=None):
    """Segment only the detector ROI [lower_xyz, upper_xyz), never the full CT.

    Bounds use canonical XYZ voxel indices; arrays use ZYX. All statistics,
    filtering, seeds and connectivity are evaluated after cropping. The returned
    coarse mask is ROI-local and must be placed using the original ROI affine.
    """
    parameters=parameters or Parameters()
    lo,hi=np.asarray(lower_xyz),np.asarray(upper_xyz)
    spacing=np.asarray(spacing_xyz,dtype=float)
    if (volume.ndim!=3 or lo.shape!=(3,) or hi.shape!=(3,) or spacing.shape!=(3,)
            or not np.isfinite(lo).all() or not np.isfinite(hi).all()
            or np.any(lo!=np.floor(lo)) or np.any(hi!=np.floor(hi))
            or np.any(lo<0) or np.any(hi<=lo) or np.any(hi>np.asarray(volume.shape)[::-1])
            or not np.isfinite(spacing).all() or np.any(spacing<=0)):
        raise ValueError('Invalid kidney ROI or spacing')
    lo,hi=lo.astype(int),hi.astype(int)
    step=np.maximum(1,np.ceil(parameters.target_mm/spacing).astype(int))
    while (np.prod(np.ceil((hi-lo)/step))>parameters.max_voxels
           or np.max(np.ceil((hi-lo)/step))>parameters.max_axis):
        sizes=np.ceil((hi-lo)/step)
        axis=int(sizes.argmax());step[axis]+=1
    crop=np.asarray(volume[lo[2]:hi[2]:step[2],lo[1]:hi[1]:step[1],lo[0]:hi[0]:step[0]],dtype=np.float32)
    physical=(spacing*step)[::-1]
    diagnostics=dict(shape_zyx=list(crop.shape),spacing_zyx_mm=physical.tolist())
    def reject(message):
        return Segmentation(np.zeros(crop.shape,dtype=bool),tuple(int(s) for s in step),
                            'rejected',(message,),diagnostics,parameters)
    if min(crop.shape)<5:return reject('Слишком мало слоёв на рабочей сетке; показана прежняя оболочка ROI.')
    if not np.isfinite(crop).all():return reject('В ROI есть некорректные HU; показана прежняя оболочка ROI.')
    smooth=ndi.gaussian_filter(crop,sigma=parameters.sigma_mm/physical)
    p5,p95=np.percentile(smooth,[5,95]);diagnostics['hu_contrast_p95_p05']=float(p95-p5)
    if p95-p5<8:return reject('Недостаточно контраста внутри ROI для выделения границы; показана прежняя оболочка ROI.')
    axes=np.ogrid[tuple(slice(-1,1,complex(0,n)) for n in crop.shape)]
    central=sum((a/.6)**2 for a in axes)<=1
    broad=(smooth>=parameters.hu_min)&(smooth<=parameters.hu_max)
    values=smooth[broad&central]
    if values.size<8:return reject('В центре ROI не найдены подходящие начальные точки; показана прежняя оболочка ROI.')
    median=float(np.median(values));mad=float(np.median(np.abs(values-median)))
    tolerance=max(25.,min(90.,2.5*1.4826*mad))
    low,high=max(parameters.hu_min,median-tolerance),min(parameters.hu_max,median+tolerance)
    diagnostics.update(seed_median_hu=median,adaptive_hu_range=[low,high])
    allowed=broad&(smooth>=low)&(smooth<=high)
    if parameters.opening_mm:
        allowed=ndi.binary_opening(allowed,structure=physical_ball(parameters.opening_mm,physical))
    connectivity=ndi.generate_binary_structure(3,1)
    labels,count=ndi.label(allowed,structure=connectivity)
    hits=np.bincount(labels[central],minlength=count+1);hits[0]=0
    if not hits.any():return reject('После удаления тонких связей нет устойчивой области; показана прежняя оболочка ROI.')
    component=labels==int(hits.argmax())
    # Filling enclosed holes restores the outer tissue context around dense stones;
    # it never changes the independently computed masks used for stone metrics.
    component=ndi.binary_fill_holes(component,structure=connectivity)
    shell=np.zeros(crop.shape,dtype=bool)
    for axis in range(3):
        for edge in (0,-1):
            plane=[slice(None)]*3;plane[axis]=edge;shell[tuple(plane)]=True
    fraction=float(component.mean());boundary=float(component[shell].mean())
    diagnostics.update(voxel_count=int(component.sum()),roi_fraction=fraction,boundary_coverage=boundary)
    if component.sum()<24:return reject('Выделенная область слишком мала; показана прежняя оболочка ROI.')
    if fraction>.85 or boundary>.35:
        return reject('Область заполняет ROI или широко выходит к его границам: возможна утечка в соседние ткани. Показана прежняя оболочка ROI.')
    warnings=['Экспериментальная HU-маска: анатомическая достоверность не подтверждена; расчёты камней её не используют.']
    if boundary>.05:warnings.append('Маска касается границ ROI: возможно ограничение почки рамками детектора или включение соседних тканей внутри ROI. Проверьте результат визуально.')
    return Segmentation(component,tuple(int(s) for s in step),'available',tuple(warnings),diagnostics,parameters)
