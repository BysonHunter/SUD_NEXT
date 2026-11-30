"""Vectorized physical measurements; HU and segmentation remain untouched."""
import numpy as np
from .models import Metrics
from .geometry import Geometry


def measure(values, geometry: Geometry):
    positive = np.asarray(values) > 160
    hu = np.asarray(values)[positive].astype(np.float64)
    if not hu.size:
        raise ValueError('No stone voxels HU >160')
    occupied = np.argwhere(positive)
    dimensions = (occupied.max(axis=0)-occupied.min(axis=0)+1)[::-1]*geometry.spacing_xyz
    # Preserved dissertation model. An estimate, not a direct density measurement.
    density = .000485*hu + 1.539
    return Metrics(dimensions_mm=tuple(dimensions), voxel_count=int(hu.size),
        volume_mm3=hu.size*geometry.voxel_mm3,
        mass_g=float(density.sum()*geometry.voxel_mm3/1000),
        density_g_cm3=float(density.mean()), hu_min=float(hu.min()),
        hu_max=float(hu.max()), hu_mean=float(hu.mean()))
