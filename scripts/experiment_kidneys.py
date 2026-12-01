"""Read-only comparison on existing results. No SQLite or server calls.

Private images/mapping and measurements go to ignored data/experiments only.
There is no expert ground truth, so real-study numbers are not accuracy scores.
"""
import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter
import numpy as np
from scipy import ndimage as ndi
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from sudnext.config import ROOT
from sudnext.core.models import AnalysisResult
from sudnext.pipeline import load_volume
from sudnext.segmentation import segment_kidney


def original_mask(volume,roi,spacing):
    lo,hi=roi.lower_xyz,roi.upper_xyz;step=np.maximum(1,np.rint(1.2/spacing).astype(int))
    crop=np.asarray(volume[lo[2]:hi[2]:step[2],lo[1]:hi[1]:step[1],lo[0]:hi[0]:step[0]],dtype=float)
    if min(crop.shape)<5:return np.zeros_like(crop,dtype=bool),step
    smooth=ndi.gaussian_filter(crop,.85)
    axes=np.ogrid[tuple(slice(-1,1,complex(0,n)) for n in crop.shape)]
    allowed=(smooth>=15)&(smooth<=190)&(sum((a/.95)**2 for a in axes)<=1)
    seeds=allowed&(sum((a/.48)**2 for a in axes)<=1)
    labels,count=ndi.label(allowed)
    if not count or not seeds.any():return np.zeros_like(crop,dtype=bool),step
    hits=np.bincount(labels[seeds],minlength=count+1);hits[0]=0
    mask=ndi.binary_propagation(seeds&(labels==hits.argmax()),mask=allowed)
    return ndi.binary_fill_holes(ndi.binary_opening(mask)),step


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024**2),b''):value.update(block)
    return value.hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,default=ROOT/'data')
    parser.add_argument('--study',action='append')
    parser.add_argument('--limit',type=int,default=4)
    parser.add_argument('--output',type=Path,default=ROOT/'data/experiments/kidney-region-growing')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    roots=[args.data/'studies'/i for i in args.study] if args.study else sorted((args.data/'studies').iterdir())
    seen=set();rows=[];mapping=[]
    for root in roots:
        path=root/'run/result.json'
        if not path.is_file():continue
        result=AnalysisResult.model_validate_json(path.read_text(encoding='utf-8'))
        if result.source_digest in seen:continue
        if len(seen)>=args.limit:break
        seen.add(result.source_digest);case=f'case-{len(seen)}'
        _,volume,geometry=load_volume(root)
        sources=[path,Path(volume.filename),*list((root/'run/masks').glob('*.npy'))]
        before=[digest(p) for p in sources]
        mapping.append(dict(case=case,study=root.name))
        for roi in result.kidneys:
            start=perf_counter();old,old_step=original_mask(volume,roi,geometry.spacing_xyz);old_seconds=perf_counter()-start
            start=perf_counter();new=segment_kidney(volume,roi.lower_xyz,roi.upper_xyz,geometry.spacing_xyz);seconds=perf_counter()-start
            row=dict(case=case,side=roi.side,original_fraction=float(old.mean()),original_seconds=old_seconds,
                seconds=seconds,**new.metadata())
            rows.append(row)
            lo,hi=roi.lower_xyz,roi.upper_xyz
            fig=Figure(figsize=(12,5),layout='constrained')
            for position,(label,mask,step) in enumerate((('ROI HU',None,new.step_xyz),('Original patch',old,old_step),('Revised: '+new.status,new.mask,new.step_xyz))):
                crop=np.asarray(volume[lo[2]:hi[2]:step[2],lo[1]:hi[1]:step[1],lo[0]:hi[0]:step[0]])
                y=crop.shape[1]//2;ax=fig.add_subplot(1,3,position+1)
                extent=[0,(hi[0]-lo[0])*geometry.spacing_xyz[0],0,(hi[2]-lo[2])*geometry.spacing_xyz[2]]
                ax.imshow(crop[::-1,y,:],cmap='gray',vmin=-100,vmax=250,extent=extent)
                if mask is not None:
                    overlay=np.ma.masked_where(~mask[::-1,y,:],np.ones(mask[::-1,y,:].shape))
                    ax.imshow(overlay,cmap='spring',vmin=0,vmax=1,alpha=.45,extent=extent,interpolation='nearest')
                ax.set_title(label);ax.set_xlabel('X, mm');ax.set_ylabel('Z, mm')
            FigureCanvasAgg(fig).print_png(args.output/f'{case}-{roi.side}.png')
            print(f'{case} {roi.side}: {new.status}; {seconds:.3f}s; warnings={len(new.warnings)}',flush=True)
        assert before==[digest(p) for p in sources],'A source file changed during the experiment'
        volume._mmap.close()
    (args.output/'real-studies.json').write_text(json.dumps(dict(cases=len(seen),kidneys=rows,
        source_files_unchanged=True,ground_truth_available=False),ensure_ascii=False,indent=2),encoding='utf-8')
    (args.output/'private-case-map.json').write_text(json.dumps(mapping,indent=2),encoding='utf-8')


if __name__=='__main__':main()
