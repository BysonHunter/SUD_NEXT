"""Voxel-boundary PDF figures; display sampling never changes measurements."""
import numpy as np
from matplotlib import colormaps,colors
from matplotlib.cm import ScalarMappable
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from .voxels import display_grid
from .report_figures import save_figure


def density_classes(hu):
    """Legacy density model and representative 0.1 g/cm3 display classes."""
    hu=np.asarray(hu)
    density=.000485*hu+1.539
    index=np.searchsorted([1.75,1.85,1.95,2.05,2.15,2.25,2.35],density,side='right')
    return np.where(hu>160,1.7+.1*index,0.)


def voxel_faces(values,selected,spacing,occluded):
    """Exact exposed cell quads, including internal density-band interfaces."""
    faces=[];intensities=[]
    for axis in range(3):
        others=[a for a in range(3) if a!=axis]
        for direction in (-1,1):
            neighbor=np.zeros_like(selected)
            dest=[slice(None)]*3;source=dest.copy()
            dest[axis]=slice(1,None) if direction==-1 else slice(None,-1)
            source[axis]=slice(None,-1) if direction==-1 else slice(1,None)
            neighbor[tuple(dest)]=occluded[tuple(source)]
            cells=np.argwhere(selected&~neighbor)
            corners=np.zeros((4,3));corners[:,axis]=int(direction==1)
            corners[:,others]=[(0,0),(1,0),(1,1),(0,1)]
            faces.append((cells[:,None,:]+corners)*spacing)
            intensities.append(values[tuple(cells.T)])
    return np.concatenate(faces),np.concatenate(intensities)


def voxel_figure(mask,spacing_xyz,density=False):
    original=np.asarray(mask)
    grid,_=display_grid(original,budget=100000,max_axis=64)
    # Canonical ZYX already points upwards in Z: no legacy row reversal.
    hu=grid.transpose(2,1,0)
    full=np.asarray(original.shape[::-1])*spacing_xyz
    spacing=full/np.asarray(hu.shape)
    cube=density_classes(hu) if density else hu
    positive=cube[cube>0];low=float(positive.min());high=float(positive.max())
    cmap=colormaps['Set1' if density else 'inferno']
    norm=(colors.BoundaryNorm(np.arange(1.65,2.451,.1),cmap.N) if density
          else colors.Normalize(160,max(161,high)))
    edges=np.linspace(low,high,7)
    # 3D axis labels are not fully considered by constrained_layout. Reserve
    # explicit margins so X/Y labels cannot be clipped in the embedded PNG.
    figure=Figure(figsize=(8,3.8),dpi=170)
    axes=[]
    for index,title in enumerate(('Полный объём','Срез 15% по X, Y, Z')):
        ax=figure.add_axes((.025+index*.435,.25,.37,.62),projection='3d');axes.append(ax)
        values=cube if index==0 else cube[tuple(slice(0,max(1,int(n*.85))) for n in cube.shape)]
        polygons=[];rgba=[]
        for band in range(1 if high==low else 6):
            selected=(values>0)&(values>=edges[band])
            if high!=low:selected&=values<=high if band==5 else values<edges[band+1]
            if not selected.any():continue
            # Hide interfaces against denser bands, retain those against lower
            # bands so the internal core remains visible through the exterior.
            points,intensity=voxel_faces(values,selected,spacing,selected|(values>edges[band+1]))
            color=cmap(norm(intensity));color[:,3]=1 if high==low else .35+.65*(band/5)**1.25
            polygons.append(points);rgba.append(color)
        if polygons:
            ax.add_collection3d(Poly3DCollection(np.concatenate(polygons),
                facecolors=np.concatenate(rgba),edgecolors='none',zsort='average'))
        ax.set(xlim=(0,full[0]),ylim=(0,full[1]),zlim=(0,full[2]),
               xlabel='X, мм',ylabel='Y, мм',zlabel='Z, мм',title=title)
        ax.set_box_aspect(tuple(full));ax.set_proj_type('ortho');ax.view_init(elev=10,azim=-85)
        ax.set_facecolor('#edf2f6');ax.tick_params(labelsize=7,pad=1)
        for axis in (ax.xaxis,ax.yaxis,ax.zaxis):
            axis.set_major_locator(MaxNLocator(nbins=4));axis.label.set_size(8);axis.labelpad=1
    colorbar=figure.add_axes((.89,.25,.018,.55))
    figure.colorbar(ScalarMappable(norm=norm,cmap=cmap),cax=colorbar,
        ticks=np.arange(1.7,2.41,.1) if density else None,label='Плотность, г/см³' if density else 'HU')
    return figure


def report_voxel_figures(mask,spacing_xyz,folder):
    paths=[]
    for density,name in ((False,'voxels-hu.png'),(True,'voxels-density.png')):
        path=folder/name
        figure=voxel_figure(mask,np.asarray(spacing_xyz),density)
        save_figure(figure,path);figure.clear();paths.append(path)
    return tuple(paths)
