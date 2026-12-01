"""Bounded display surfaces. Measurements always use original HU masks, never meshes."""
import numpy as np
from scipy import ndimage as ndi


def surface(mask, lower_xyz, affine, step_xyz=(1, 1, 1), budget=20000):
    import pyvista as pv
    mask = np.asarray(mask, dtype=np.uint8)
    if not mask.any():
        return dict(vertices=[], triangles=[], coordinate_frame='patient_LPS_mm', display_only=True)
    padded = np.pad(mask, 1)
    step = np.asarray(step_xyz, dtype=float)
    grid = pv.ImageData(dimensions=padded.shape[::-1],
                        origin=np.asarray(lower_xyz)-step, spacing=step)
    grid.point_data['mask'] = padded.ravel(order='C')
    mesh = grid.contour([.5], scalars='mask', method='flying_edges').triangulate()
    matrix = np.asarray(affine)
    mesh.points = mesh.points @ matrix[:3, :3].T + matrix[:3, 3]
    if mesh.n_cells > budget:
        mesh = mesh.decimate_pro(1-budget/mesh.n_cells, preserve_topology=False,
                                 splitting=False, boundary_vertex_deletion=True)
    return dict(vertices=mesh.points.round(4).tolist(),
                triangles=mesh.faces.reshape(-1, 4)[:, 1:].tolist(),
                coordinate_frame='patient_LPS_mm', display_only=True)


def largest(mask):
    labels, count = ndi.label(mask)
    if not count:
        return mask
    sizes = np.bincount(labels.ravel()); sizes[0] = 0
    return labels == sizes.argmax()


def kidney_context(volume, roi, affine):
    """Soft tissue context restricted to detector ROI; explicitly NOT segmentation.

    Resample display input only to ~1.2 mm. Close/fill the tissue envelope to avoid
    a disconnected appearance. Dense HU >160 areas retain a separate surface.
    """
    lo, hi = np.asarray(roi.lower_xyz), np.asarray(roi.upper_xyz)
    spacing = np.linalg.norm(np.asarray(affine)[:3, :3], axis=0)
    step = np.maximum(1, np.rint(1.2/spacing).astype(int))
    crop = np.asarray(volume[lo[2]:hi[2]:step[2], lo[1]:hi[1]:step[1], lo[0]:hi[0]:step[0]], dtype=np.float32)
    physical = (spacing*step)[::-1]
    soft = ndi.gaussian_filter((crop > -30).astype(np.float32), sigma=1/physical) >= .5
    # Pad before closing: preserve tissue touching the ROI boundaries.
    radius = np.maximum(1, np.ceil(3/physical).astype(int))
    zz, yy, xx = np.ogrid[tuple(slice(-r, r+1) for r in radius)]
    ball = (zz*physical[0])**2+(yy*physical[1])**2+(xx*physical[2])**2 <= 9
    pads = tuple((int(r), int(r)) for r in radius)
    soft = ndi.binary_closing(np.pad(soft, pads), structure=ball)
    soft = soft[tuple(slice(int(r), -int(r)) for r in radius)]
    soft = largest(np.stack([ndi.binary_fill_holes(p) for p in soft]))
    return crop,soft,crop>160,step


def kidney_surfaces(volume, roi, affine):
    crop,soft,high,step=kidney_context(volume,roi,affine)
    spacing = np.linalg.norm(np.asarray(affine)[:3, :3], axis=0)
    lo=roi.lower_xyz
    envelope = surface(soft, lo, affine, step)
    dense = surface(high, lo, affine, step)
    return dict(envelope=envelope, dense=dense, side=roi.side, threshold_hu=160,
                representation='approximate_tissue_context_inside_detection_roi',
                spacing_display_mm=(spacing*step).tolist())
