"""Smooth display shell of the exact tissue grid used by the kidney viewer."""
import base64
import json
import threading
import numpy as np
from .display import kidney_volume_for
from ..storage import study_dir, write_json

_locks = [threading.Lock() for _ in range(16)]


def smooth_tissue_surface(data):
    import pyvista as pv
    values = np.frombuffer(base64.b64decode(data['hu']), dtype='<f4').reshape(data['shape_zyx'])
    mask = values > np.float32(data['threshold_hu'])
    if not mask.any():
        return dict(vertices=[], triangles=[], coordinate_frame='display_grid_xyz', display_only=True)
    spacing = np.asarray(data['voxel_size_mm'], dtype=float)
    # Padded index 1 is the first original voxel centre (+0.5 display cells).
    padded = np.pad(mask.astype(np.uint8), 1)
    grid = pv.ImageData(dimensions=padded.shape[::-1], spacing=spacing, origin=-spacing/2)
    grid.point_data['mask'] = padded.ravel(order='C')
    mesh = grid.contour([.5], scalars='mask', method='flying_edges').triangulate()
    # Smooth in physical millimetres, including anisotropic CT sampling.
    mesh = mesh.smooth_taubin(n_iter=20, pass_band=.15, normalize_coordinates=True)
    if mesh.n_cells > 60000:
        mesh = mesh.decimate_pro(1-60000/mesh.n_cells, preserve_topology=True, splitting=False)
    points = np.clip(mesh.points / spacing, 0, np.asarray(data['shape_zyx'][::-1]))
    return dict(vertices=points.round(5).tolist(), triangles=mesh.faces.reshape(-1, 4)[:, 1:].tolist(),
                coordinate_frame='display_grid_xyz', display_only=True)


def kidney_surface_for(identity, side, experimental=False):
    volume = kidney_volume_for(identity, side, experimental)
    if not volume['tissue']:
        raise ValueError('Нет тканей для построения оболочки почки')
    key = volume['cache_key']
    path = study_dir(identity)/f'run/experiments/kidney-smooth-v1-{side}-{key}.json'
    with _locks[int(key, 16) % len(_locks)]:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                pass
        data = smooth_tissue_surface(volume['tissue'])
        data.update(source_status=volume['status'], cache_key=key)
        # A failed segmentation may be retried: never persist its fallback shell.
        if volume['status'] != 'failed':
            try:
                write_json(path, data)
            except OSError:
                pass
        return data
