"""Pure analysis of an explicit HU volume, geometry and typed detections."""
from dataclasses import dataclass
from collections import defaultdict
import numpy as np
from .models import KidneyROI, Stone
from .measure import measure
from ..compat.assembly import consolidate_clusters, assembly_conflicts


@dataclass(frozen=True)
class SeedBox:
    x: float
    z: float  # Legacy bridge only: top-down coronal row, not patient LPS Z.
    w: float
    h: float

    @property
    def min_x(self): return self.x-self.w/2
    @property
    def max_x(self): return self.x+self.w/2
    @property
    def min_z(self): return self.z-self.h/2
    @property
    def max_z(self): return self.z+self.h/2


def group_seeds(nodes):
    """Compatibility grouping: <=2 layers and overlapping boxes expanded by 12%."""
    parent = list(range(len(nodes)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i,(layer,a) in enumerate(nodes):
        for j in range(i):
            other,b = nodes[j]
            mx,mz = .12*max(a.w,b.w), .12*max(a.h,b.h)
            if (abs(layer-other) <= 2
                    and min(a.max_x+mx,b.max_x+mx)>max(a.min_x-mx,b.min_x-mx)
                    and min(a.max_z+mz,b.max_z+mz)>max(a.min_z-mz,b.min_z-mz)):
                parent[find(i)] = find(j)
    groups = {}
    for i,(layer,box) in enumerate(nodes):
        groups.setdefault(find(i),{}).setdefault(layer,[]).append(box)
    return list(groups.values())


def analyze(volume, geometry, findings, padding_mm=2.):
    if tuple(volume.shape) != geometry.shape_zyx:
        raise ValueError('Volume does not match geometry')
    nz,ny,nx = volume.shape
    kidneys, stones, masks, warnings, all_assemblies = [], [], {}, [], []
    grouped = defaultdict(list)
    for d in findings:
        if d.layer >= ny:
            raise ValueError('Detection layer outside canonical Y')
        if d.class_id in (0,3): grouped['left'].append(d)
        elif d.class_id in (2,4): grouped['right'].append(d)
    for side in ('right','left'):
        detections = grouped[side]
        if not detections:
            warnings.append(f'{side}: нет согласованных детекций почки; расчёт стороны не выполнен.')
            continue
        lo = [max(0,int(min(d.x-d.width/2 for d in detections)*nx)),
              min(d.layer for d in detections),
              max(0,int(min(1-d.y-d.height/2 for d in detections)*nz))]
        hi = [min(nx,int(np.ceil(max(d.x+d.width/2 for d in detections)*nx))),
              max(d.layer for d in detections)+1,
              min(nz,int(np.ceil(max(1-d.y+d.height/2 for d in detections)*nz)))]
        kidneys.append(KidneyROI(side=side,lower_xyz=lo,upper_xyz=hi,
                                  detected_layers=len({d.layer for d in detections})))
        by_layer = defaultdict(list)
        for d in detections: by_layer[d.layer].append(d)
        nodes = []
        confidence = []
        for d in findings:
            if d.class_id not in (1,5): continue
            candidates = by_layer.get(d.layer, [])
            # Locate stones against the patient's detected kidney, not just a population gate.
            if any(k.x-k.width/2 <= d.x <= k.x+k.width/2
                   and k.y-k.height/2 <= d.y <= k.y+k.height/2 for k in candidates):
                nodes.append((d.layer,SeedBox(d.x,d.y,d.width,d.height)))
                confidence.append(d)
        clusters = group_seeds(nodes)
        if not clusters: continue
        try:
            clusters, assemblies = consolidate_clusters(volume[::-1],clusters,
                                        geometry.spacing_xyz,padding_mm=padding_mm)
        except ValueError as exc:
            warnings.append(f'{side}: сборка не завершена: {exc}')
            continue
        for index,(cluster,assembled) in enumerate(zip(clusters,assemblies),1):
            name = f'{side}-{index}'
            all_assemblies.append((name,assembled))
            # Restore canonical Z-up immediately at the compatibility boundary.
            values = assembled.values_zyx[::-1].copy()
            lower = assembled.lower_xyz.copy()
            upper = assembled.upper_xyz.copy()
            lower[2],upper[2] = nz-assembled.upper_xyz[2],nz-assembled.lower_xyz[2]
            occupied = np.argwhere(values>160)
            center = np.rint(occupied.mean(axis=0)[::-1]+lower).astype(int)
            notes = ('Маска касается границы поискового ROI: проверьте полноту.',) if assembled.search_boundary_touched else ()
            seeds = {(layer,box) for layer,boxes in cluster.items() for box in boxes}
            score = max(d.confidence for d in confidence
                        if (d.layer,SeedBox(d.x,d.y,d.width,d.height)) in seeds)
            stones.append(Stone(id=name,side=side,layer=int(center[1]),center_xyz=tuple(center),
                center_lps_mm=tuple(geometry.to_lps(center)),lower_xyz=tuple(lower),upper_xyz=tuple(upper),
                confidence=score,metrics=measure(values,geometry),mask_file=f'masks/{name}.npy',warnings=notes))
            masks[name] = values
    if assembly_conflicts(all_assemblies):
        raise ValueError('Пересечение масок разных почек; требуется проверка детекций.')
    return tuple(kidneys), tuple(stones), masks, tuple(warnings)
