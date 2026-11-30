"""Inspect actual Qt/WebGL pixels on an existing study, without changing results.

Uses SUDNEXT_QA_COOKIE from a test session. Source files are read without opening
the server's SQLite database. The browser profile/screenshots remain separate.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import sys
from pathlib import Path
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint,QPointF,Qt,QTimer,QEvent
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from sudnext import storage
from sudnext.config import ROOT
from sudnext.desktop import Window

parser=argparse.ArgumentParser()
parser.add_argument('--study',required=True)
parser.add_argument('--url',default='http://127.0.0.1:8093')
parser.add_argument('--data',type=Path,default=ROOT/'data/desktop')
args=parser.parse_args()
storage.DATA=args.data.resolve()
session_cookie=os.environ.get('SUDNEXT_QA_COOKIE')
if not session_cookie:raise SystemExit('SUDNEXT_QA_COOKIE must contain a test-session cookie')
output=ROOT/'data/verification/voxels';output.mkdir(parents=True,exist_ok=True)
source_files=[storage.study_dir(args.study)/'run/result.json',storage.study_dir(args.study)/'run/masks/right-1.npy']
original_hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files]
errors=[];captures={}
app=QApplication(sys.argv[:1]);window=Window(args.url,output/'profile',session_cookie);window.showMaximized()

def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
def capture(name):
    def done(raw):
        try:
            state=json.loads(raw);assert state['ready']=='true',state
            assert not state['errors'],state;captures[name]=state
            state['offset']=[window.view.pos().x(),window.view.pos().y()]
            pixmap=window.grab();state['ratio']=pixmap.devicePixelRatio();pixmap.save(str(output/(name+'.png')))
        except Exception as exc:errors.append(repr(exc))
    js("JSON.stringify({ready:document.querySelector('.voxel-scene')?.dataset.voxelReady,shape:document.querySelector('.voxel-scene')?.dataset.gridShape,cameras:document.querySelector('.voxel-scene')?.dataset.cameras,stone:document.querySelector('[data-stone-voxels]')?.dataset.stoneVoxels,errors:[...document.querySelectorAll('.scene-message.error,.voxel-message.error')].map(x=>x.textContent),rect:document.querySelector('.voxel-scene')?.getBoundingClientRect().toJSON(),huRect:document.querySelector('.hu-slice svg')?.getBoundingClientRect().toJSON(),huRaster:document.querySelector('.hu-slice image')?.getAttribute('href'),huBackground:document.querySelector('.hu-slice')&&getComputedStyle(document.querySelector('.hu-slice')).backgroundImage,views:document.querySelectorAll('.voxel-scene .scene-control').length,hu:document.querySelector('.hu-slice figcaption')?.textContent,theme:document.documentElement.dataset.theme})",done)

def drag():
    def done(raw):
        r=json.loads(raw);start=QPoint(int(r['x']+r['width']*.25),int(r['y']+r['height']*.5))
        target=window.view.focusProxy() or window.view
        QTest.mousePress(target,Qt.LeftButton,pos=start)
        for i in range(1,9):
            position=start+QPoint(i*6,-i*2)
            event=QMouseEvent(QEvent.MouseMove,QPointF(position),QPointF(target.mapToGlobal(position)),Qt.NoButton,Qt.LeftButton,Qt.NoModifier)
            app.sendEvent(target,event);QTest.qWait(30)
        QTest.mouseRelease(target,Qt.LeftButton,pos=start+QPoint(48,-16))
    js("JSON.stringify(document.querySelector('.voxel-scene').getBoundingClientRect())",done)

def threshold():
    js("const field=document.querySelector('[aria-label=\"Нижняя граница HU вокселей\"]');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(field,'700');field.dispatchEvent(new Event('input',{bubbles:true}));field.dispatchEvent(new Event('change',{bubbles:true}));")

QTimer.singleShot(1800,lambda:js("window.dispatchEvent(new CustomEvent('sudnext:study',{detail:"+json.dumps(args.study)+"}))"))
QTimer.singleShot(3500,lambda:js("if(document.documentElement.dataset.theme==='light')[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes('Тёмная тема'))?.click()"))
QTimer.singleShot(7000,lambda:js("document.querySelector('.stone-overview')?.scrollIntoView({block:'center'});"))
QTimer.singleShot(9500,lambda:capture('overview'))
QTimer.singleShot(10500,drag)
QTimer.singleShot(12500,lambda:capture('rotated'))
QTimer.singleShot(13500,threshold)
QTimer.singleShot(15500,lambda:capture('hu700'))
QTimer.singleShot(16500,lambda:js("document.querySelector('.stone-overview header button')?.click()"))
QTimer.singleShot(20000,lambda:capture('expanded'))
QTimer.singleShot(21000,lambda:js("[...document.querySelectorAll('.finding')].find(x=>x.textContent.includes('Камень 2'))?.click()"))
QTimer.singleShot(24000,lambda:capture('second-stone'))
QTimer.singleShot(25000,lambda:js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes('Светлая тема'))?.click()"))
QTimer.singleShot(27000,lambda:capture('light-theme'))
QTimer.singleShot(28500,lambda:js("[...document.querySelectorAll('.segmented button')].find(x=>x.textContent==='Срезы КТ')?.click()"))
QTimer.singleShot(30500,lambda:js("document.querySelector('.stone-overview')?.scrollIntoView({block:'center'})"))
QTimer.singleShot(32500,lambda:capture('overview-light'))
QTimer.singleShot(34000,window.close)
try:
    app.exec()
    assert not errors,errors
    assert len(captures)==7,captures
    assert captures['overview']['hu'] and captures['expanded']['views']==2
    assert captures['second-stone']['stone']=='right-2'
    assert captures['light-theme']['theme']=='light'
    assert captures['overview-light']['theme']=='light'
    assert captures['overview']['huBackground']!=captures['overview-light']['huBackground']
    assert original_hashes==[hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files],'Source masks/results were modified'
    def pixels(name):
        item=captures[name];r=item['rect'];d=item['ratio'];dx,dy=item['offset']
        image=np.asarray(Image.open(output/(name+'.png')).convert('RGB'),dtype=float)
        return image[max(0,int((r['y']+dy)*d)):int((r['bottom']+dy)*d),max(0,int((r['x']+dx)*d)):int((r['right']+dx)*d)]
    original=pixels('overview');rotated=pixels('rotated');filtered=pixels('hu700')
    assert captures['overview']['cameras']!=captures['rotated']['cameras'],'Camera did not rotate'
    cameras=json.loads(captures['rotated']['cameras']);assert cameras[0]==cameras[1],'Cameras are not linked'
    warm=(original[:,:,0]>50)&(original[:,:,0]>original[:,:,2]*1.4)&(original[:,:,1]>original[:,:,2]*1.15)
    fraction=float(warm.mean());assert fraction>.005,('No HU-colored volume visible',fraction)
    changed=float((np.max(abs(original-rotated),axis=2)>15).mean());assert changed>.005,('Rotation did not change volume',changed)
    altered=float((np.max(abs(rotated-filtered),axis=2)>15).mean());assert altered>.002,('HU threshold did not affect rendering',altered)
    captures['pixels']=dict(warm_fraction=fraction,rotated_fraction=changed,hu_changed_fraction=altered)
    # Measure the displayed colored mask rather than just the SVG box. Transparent
    # background cells must not hide a regression to the intrinsic pixel ratio.
    item=captures['overview'];r=item['huRect'];d=item['ratio'];dx,dy=item['offset']
    screenshot=np.asarray(Image.open(output/'overview.png').convert('RGB'))
    field=screenshot[int((r['y']+dy)*d):int((r['bottom']+dy)*d),int((r['x']+dx)*d):int((r['right']+dx)*d)]
    ink=(np.ptp(field.astype(float),axis=2)>70)|(field.max(axis=2)<100)
    row,col=np.nonzero(ink)
    raster=np.asarray(Image.open(io.BytesIO(base64.b64decode(item.pop('huRaster').split(',',1)[1]))).convert('RGBA'))
    source_row,source_col=np.nonzero(raster[:,:,3]>0)
    bbox_x=int(source_col.max())-int(source_col.min())+1;bbox_z=int(source_row.max())-int(source_row.min())+1
    measured=((int(col.max())-int(col.min())+1)/(int(row.max())-int(row.min())+1)
              *(raster.shape[1]/bbox_x)/(raster.shape[0]/bbox_z))
    assert np.any(raster[:,:,3]==0),'HU slice has an opaque background'
    assert 'gradient' in item['huBackground'],'HU slice backdrop is missing'
    assert min(field[2,2].tolist())>90,'HU slice background still renders black'
    from sudnext.viewer import result_for
    result=result_for(args.study);stone=result.stones[0]
    values=np.load(source_files[1],mmap_mode='r',allow_pickle=False)
    expected=values.shape[2]*result.spacing_xyz_mm[0]/(values.shape[0]*result.spacing_xyz_mm[2])
    values._mmap.close()
    assert abs(measured-expected)<.01,('HU raster is physically distorted',measured,expected)
    # Exercise the actual PDF figure generator and compare its drawn plot box.
    from sudnext import report_figures as figures
    from unittest.mock import patch
    original_figure=figures.Figure;made=[]
    def figure(*args,**kwargs):
        value=original_figure(*args,**kwargs);made.append(value);return value
    (output/'pdf-reference').mkdir(exist_ok=True)
    with patch.object(figures,'Figure',side_effect=figure):figures.report_figures(result,stone,output/'pdf-reference')
    plot=made[0].axes[0].get_window_extent();pdf_ratio=plot.width/plot.height
    assert abs(pdf_ratio-expected)<.0001,('PDF physical aspect ratio differs',pdf_ratio,expected)
    captures['aspect_ratio']=dict(ui_pixels=measured,pdf_plot=pdf_ratio,expected_physical=expected)
except Exception as exc:errors.append(repr(exc))
finally:
    (output/'result.json').write_text(json.dumps(dict(captures=captures,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
if errors:raise SystemExit(str(errors))
print('Qt HU voxels, interaction and physical 2D aspect matching PDF: PASS',captures['pixels'],captures['aspect_ratio'])
