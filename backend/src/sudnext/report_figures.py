"""Figures for the PDF, derived from the same CT and mask as the measurements."""
from io import BytesIO
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PIL import Image, ImageDraw

from .storage import study_dir
from .viewer import image_png, volume_for


def save_figure(figure, path):
    FigureCanvasAgg(figure).print_png(str(path))


def report_figures(result, stone, folder):
    identity = result.study_id
    export, _, _ = volume_for(identity)
    source = next((export / "images/coronal").glob(f"*_{stone.layer}.png"), None)
    if source is None:
        image = Image.open(BytesIO(image_png(identity, "coronal", stone.layer, 40, 350))).convert("RGB")
    else:
        with Image.open(source) as original:
            image = original.convert("RGB")
    drawing = ImageDraw.Draw(image)
    width, height = image.size
    for detection in result.findings:
        if detection.layer != stone.layer:
            continue
        x, y = detection.x * width, detection.y * height
        dx, dy = detection.width * width / 2, detection.height * height / 2
        color = "#ffbd54" if detection.class_id in (1, 5) else "#40dfc8"
        drawing.rectangle((x-dx, y-dy, x+dx, y+dy), outline=color, width=2)
    nx = result.shape_zyx[2]
    nz = result.shape_zyx[0]
    x, _, z = stone.center_xyz
    px, py = (x+.5)*width/nx, (nz-z-.5)*height/nz
    drawing.line((px-4, py, px+4, py), fill="white")
    drawing.line((px, py-4, px, py+4), fill="white")
    sx, _, sz = result.spacing_xyz_mm
    # Respect the plane's physical proportions, including older resized detector PNGs.
    physical_ratio = nx*sx/(nz*sz)
    image = image.resize((width, max(1, round(width/physical_ratio))), Image.Resampling.BILINEAR)
    context = folder / "context.png"
    image.save(context)

    mask = np.load(study_dir(identity) / "run" / stone.mask_file, allow_pickle=False)
    local_y = stone.layer - stone.lower_xyz[1]
    section = mask[:, local_y, :]
    figure = Figure(figsize=(3.5, 3.1), dpi=150, layout="constrained")
    ax = figure.subplots()
    hm = ax.imshow(np.ma.masked_less_equal(section, 160), origin="lower", cmap="inferno",
                   extent=(0, mask.shape[2]*sx, 0, mask.shape[0]*sz), interpolation="nearest",
                   vmin=160, vmax=max(161, float(mask.max())))
    ax.set(xlabel="X, мм", ylabel="Z, мм")
    figure.colorbar(hm, ax=ax, label="HU", shrink=.78)
    detail = folder / "detail.png"
    save_figure(figure, detail)

    from .viewer import mesh_for
    surface = mesh_for(identity, stone.id)
    vertices = np.asarray(surface["vertices"])
    triangles = np.asarray(surface["triangles"])
    figure = Figure(figsize=(7, 3.1), dpi=150, layout="constrained")
    spacing = np.asarray(result.spacing_xyz_mm)
    padded_shape = np.asarray(mask.shape[::-1])
    for index, label in enumerate(("Полный объём", "Удалено 15% по каждой оси")):
        ax = figure.add_subplot(1, 2, index+1, projection="3d")
        points = vertices
        faces = triangles
        if index:
            import pyvista as pv
            cropped = mask[tuple(slice(0, max(1, int(n*.85))) for n in mask.shape)]
            padded = np.pad((cropped > 160).astype(np.uint8), 1)
            grid = pv.ImageData(dimensions=padded.shape[::-1],
                                origin=np.asarray(stone.lower_xyz, dtype=float)-1)
            grid.point_data["mask"] = padded.ravel()
            mesh = grid.contour([.5], scalars="mask").triangulate()
            affine = np.asarray(result.index_xyz_to_lps)
            points = mesh.points @ affine[:3,:3].T + affine[:3,3]
            faces = mesh.faces.reshape(-1,4)[:,1:]
        if len(faces):
            ax.plot_trisurf(*points.T, triangles=faces, color="#df8b2c", linewidth=0)
        lo, hi = vertices.min(axis=0), vertices.max(axis=0)
        ax.set(xlim=(lo[0],hi[0]), ylim=(lo[1],hi[1]), zlim=(lo[2],hi[2]),
               xlabel="L, мм", ylabel="P, мм", zlabel="S, мм", title=label)
        ax.set_box_aspect(padded_shape*spacing)
        ax.set_proj_type("ortho")
        ax.view_init(elev=10, azim=-85)
        ax.tick_params(labelsize=6)
    shape = folder / "shape.png"
    save_figure(figure, shape)
    return context, detail, shape
