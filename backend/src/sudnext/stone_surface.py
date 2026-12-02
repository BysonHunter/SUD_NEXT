"""Marching Cubes display meshes; never used for stone measurements."""
import hashlib
import json
import threading
import numpy as np
from .storage import study_dir, write_json

_locks = [threading.Lock() for _ in range(16)]
METHOD = 'marching-cubes-taubin-v1'


def smooth_stone_surface(values, lower_xyz, affine, cut=False):
    import pyvista as pv
    mask = np.isfinite(values) & (values > 160)
    if mask.ndim != 3 or not mask.any():
        raise ValueError('Нет вокселей камня выше 160 HU')
    matrix = np.asarray(affine, dtype=float)
    spacing = np.linalg.norm(matrix[:3, :3], axis=0)
    shape = np.asarray(mask.shape[::-1])
    if not np.isfinite(matrix).all() or np.any(spacing <= 0):
        raise ValueError('Некорректная геометрия камня')
    padded = np.pad(mask.astype(np.uint8), 1)
    # Original voxel centres are +0.5 cells from the display ROI boundary.
    grid = pv.ImageData(dimensions=padded.shape[::-1], spacing=spacing, origin=-spacing/2)
    grid.point_data['mask'] = padded.ravel(order='C')
    mesh = grid.contour([.5], scalars='mask', method='marching_cubes').triangulate()
    original_faces = mesh.n_cells
    # Mild non-shrinking smoothing in millimetres, not in anisotropic indices.
    mesh = mesh.smooth_taubin(n_iter=12, pass_band=.2, normalize_coordinates=True)
    target = max(800, min(12000, int(mesh.n_cells*.6)))
    if mesh.n_cells > target:
        mesh = mesh.decimate_pro(1-target/mesh.n_cells, preserve_topology=True, splitting=False)
    mesh.points = np.clip(mesh.points, 0, shape*spacing)
    full_faces = mesh.n_cells
    upper = np.maximum(1, shape-np.ceil(.15*shape).astype(int))
    if cut:
        # Clip AFTER smoothing, so caps stay planar and match the HU cut exactly.
        for axis in range(3):
            if upper[axis] >= shape[axis] or not mesh.n_points:
                continue
            normal = np.zeros(3); normal[axis] = -1
            origin = np.zeros(3); origin[axis] = upper[axis]*spacing[axis]
            mesh = mesh.clip_closed_surface(normal=normal, origin=origin).triangulate()
    local = mesh.points/spacing + np.asarray(lower_xyz)-.5
    points = local @ matrix[:3, :3].T + matrix[:3, 3]
    triangles = mesh.faces.reshape(-1, 4)[:, 1:]
    # A reflected index-to-patient affine also reverses triangle winding.
    if np.linalg.det(matrix[:3, :3]) < 0:
        triangles = triangles[:, ::-1]
    return dict(vertices=points.round(5).tolist(), triangles=triangles.tolist(),
                coordinate_frame='patient_LPS_mm', display_only=True, method=METHOD,
                threshold_hu=160, cut_fraction=.15 if cut else 0,
                cut_upper_xyz=upper.tolist(), source_faces=original_faces,
                simplified_faces=full_faces, smoothing_iterations=12)


def stone_surface_for(identity, stone_id, cut=False):
    from .viewer import result_for
    from .pipeline import safe_child
    result = result_for(identity)
    stone = next((s for s in result.stones if s.id == stone_id), None)
    if stone is None:
        raise KeyError(stone_id)
    root = study_dir(identity)/'run'
    values = np.load(safe_child(root, stone.mask_file), mmap_mode='r', allow_pickle=False)
    try:
        if tuple(values.shape[::-1]) != tuple(np.asarray(stone.upper_xyz)-stone.lower_xyz):
            raise ValueError('Размер маски камня не соответствует ROI')
        signature = dict(method=METHOD, mask_sha256=hashlib.sha256(values).hexdigest(),
                         shape=values.shape, dtype=str(values.dtype),
                         affine=result.index_xyz_to_lps, lower=stone.lower_xyz, cut=cut)
        key = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()[:20]
        cached = root/'experiments'/f'stone-smooth-{key}.json'
        with _locks[int(key, 16) % len(_locks)]:
            if cached.exists():
                try:
                    return json.loads(cached.read_text(encoding='utf-8'))
                except (ValueError, OSError):
                    pass
            data = smooth_stone_surface(values, stone.lower_xyz, result.index_xyz_to_lps, cut)
            try:
                write_json(cached, data)
            except OSError:
                pass
            return data
    finally:
        values._mmap.close()
