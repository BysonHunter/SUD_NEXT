"""Render grid on/off/zoom in Qt and verify actual pixel differences.

Run against a local test server with SUDNEXT_QA_COOKIE set to a short-lived session.
This does not modify study data or the main desktop profile.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import numpy as np
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sudnext.config import ROOT
from sudnext.desktop import Window

parser=argparse.ArgumentParser()
parser.add_argument('--study',required=True)
parser.add_argument('--url',default='http://127.0.0.1:8092')
args=parser.parse_args()
output=ROOT/'data/verification/grid'
output.mkdir(parents=True,exist_ok=True)
app=QApplication(sys.argv[:1])
window=Window(args.url,output/'profile',os.environ['SUDNEXT_QA_COOKIE'])
window.showMaximized()
results={};errors=[]

def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)

def capture(name,expected):
    def done(raw):
        try:
            value=json.loads(raw)
            assert value['steps']==expected,(name,value)
            assert value['projections']==3,(name,value)
            results[name]=value
            pixmap=window.grab()
            results[name]['pixel_ratio']=pixmap.devicePixelRatio()
            results[name]['view_offset']=[window.view.pos().x(),window.view.pos().y()]
            assert pixmap.save(str(output/(name+'.png')))
        except Exception as exc:errors.append(str(exc))
    js("JSON.stringify({steps:[...document.querySelectorAll('[data-mm-grid]')].map(x=>Number(x.dataset.stepMm)),projections:document.querySelectorAll('.ct-image').length,rect:document.querySelector('.plane.coronal svg')?.getBoundingClientRect().toJSON(),theme:document.documentElement.dataset.theme})",done)

toggle="[...document.querySelectorAll('button[aria-pressed]')].find(x=>x.textContent.includes('Сетка'))?.click()"
zoom="document.querySelector('.plane.coronal button[title=\"Увеличить\"]')?.click()"
reset="document.querySelector('.plane.coronal button[title=\"Полный вид\"]')?.click()"
QTimer.singleShot(1800,lambda:js("window.dispatchEvent(new CustomEvent('sudnext:study',{detail:"+json.dumps(args.study)+"}))"))
QTimer.singleShot(3500,lambda:js("if(document.documentElement.dataset.theme==='light')[...document.querySelectorAll('button')].find(x=>x.textContent.includes('Тёмная тема'))?.click()"))
QTimer.singleShot(5000,lambda:capture('grid-5mm',[5,5,5]))
QTimer.singleShot(6000,lambda:js(toggle))
QTimer.singleShot(8000,lambda:capture('grid-off',[]))
QTimer.singleShot(9000,lambda:js(toggle+';'+zoom))
QTimer.singleShot(11000,lambda:capture('grid-1mm',[1,5,5]))
QTimer.singleShot(12000,lambda:js(reset+";[...document.querySelectorAll('button')].find(x=>x.textContent.includes('Светлая тема'))?.click()"))
QTimer.singleShot(14000,lambda:capture('grid-light',[5,5,5]))
QTimer.singleShot(15500,window.close)
app.exec()
try:
    assert not errors,errors
    assert len(results)==4,results
    assert results['grid-5mm']['theme']=='dark'
    assert results['grid-light']['theme']=='light'
    on=np.asarray(Image.open(output/'grid-5mm.png').convert('RGB'),dtype=np.int16)
    off=np.asarray(Image.open(output/'grid-off.png').convert('RGB'),dtype=np.int16)
    item=results['grid-5mm'];r=item['rect'];ratio=item['pixel_ratio'];dx,dy=item['view_offset']
    x1=int((r['x']+dx+3)*ratio);x2=int((r['right']+dx-3)*ratio)
    y1=int((r['y']+dy+3)*ratio);y2=int((r['bottom']+dy-3)*ratio)
    diff=np.max(np.abs(on[y1:y2,x1:x2]-off[y1:y2,x1:x2]),axis=2)
    changed=float((diff>=12).mean())
    assert changed>.02,('Grid must be visibly different inside the CT image',changed)
    results['visible_pixel_fraction']=changed
    print('Grid visibility, toggle, 1/5 mm steps and light theme: PASS; changed pixels',round(changed,3))
except Exception as exc:errors.append(str(exc))
(output/'result.json').write_text(json.dumps(dict(results=results,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
if errors:raise SystemExit(str(errors))
