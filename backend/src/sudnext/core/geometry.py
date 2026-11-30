"""One voxel-center convention; XYZ indices, ZYX arrays, patient LPS millimetres."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class Geometry:
    shape_zyx: tuple[int, int, int]
    affine: tuple[tuple[float, ...], ...]

    def __post_init__(self):
        matrix = np.asarray(self.affine, dtype=float)
        if len(self.shape_zyx) != 3 or min(self.shape_zyx) <= 0:
            raise ValueError('Invalid volume shape')
        if (matrix.shape != (4,4) or not np.isfinite(matrix).all()
                or not np.allclose(matrix[3], [0,0,0,1])
                or abs(np.linalg.det(matrix[:3,:3])) < 1e-12):
            raise ValueError('Invalid index-to-LPS affine')
        unit = matrix[:3,:3] / np.linalg.norm(matrix[:3,:3], axis=0)
        if not np.allclose(unit.T @ unit, np.eye(3), atol=1e-5):
            raise ValueError('Sheared grids must be reconstructed before measurement')

    @property
    def spacing_xyz(self):
        return np.linalg.norm(np.asarray(self.affine)[:3,:3], axis=0)

    @property
    def voxel_mm3(self):
        return float(abs(np.linalg.det(np.asarray(self.affine)[:3,:3])))

    def to_lps(self, xyz):
        return (np.asarray(self.affine) @ np.r_[xyz,1])[:3]

    def to_xyz(self, lps):
        return (np.linalg.inv(np.asarray(self.affine)) @ np.r_[lps,1])[:3]

    def plane_to_xyz(self, plane, index, u, v):
        nz,ny,nx = self.shape_zyx
        if not 0 <= u <= 1 or not 0 <= v <= 1:
            raise ValueError('Normalized plane coordinates must be in [0,1]')
        if plane == 'coronal' and 0 <= index < ny:
            return (u*nx-.5, index, (1-v)*nz-.5)
        if plane == 'axial' and 0 <= index < nz:
            return (u*nx-.5, v*ny-.5, index)
        if plane == 'sagittal' and 0 <= index < nx:
            return (index, u*ny-.5, (1-v)*nz-.5)
        raise ValueError('Invalid plane or layer')


def plane_array(volume, plane, index):
    nz,ny,nx = volume.shape
    if plane == 'coronal' and 0 <= index < ny:
        return volume[::-1,index,:]
    if plane == 'axial' and 0 <= index < nz:
        return volume[index,:,:]
    if plane == 'sagittal' and 0 <= index < nx:
        return volume[::-1,:,index]
    raise ValueError('Layer outside volume')
