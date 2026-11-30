"""Inspect real Qt/WebGL rendering and kidney defaults on existing studies.

Uses an isolated browser profile and SUDNEXT_QA_COOKIE for an existing test session.
Only reads source files; never opens the server's SQLite database from Windows.
"""
import argparse
import hashlib
import json
from pathlib import Path
import os
import sys

import numpy as np
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sudnext import storage
from sudnext.config import ROOT
from sudnext.desktop import Window

parser=argparse.ArgumentParser()
parser.add_argument('--url',default='http://127.0.0.1:8093')
parser.add_argument('--data',type=Path,default=ROOT/'data/desktop')
parser.add_argument('--right',required=True)
parser.add_argument('--left',required=True)
args=parser.parse_args()
storage.DATA=args.data.resolve()
session_cookie=os.environ.get('SUDNEXT_QA_COOKIE')
if not session_cookie:raise SystemExit('SUDNEXT_QA_COOKIE must contain a test-session cookie')
output=ROOT/'data/verification/3d-presentation';output.mkdir(parents=True,exist_ok=True)
sources=[p for study in (args.right,args.left) for p in
         [storage.study_dir(study)/'run/result.json',*sorted((storage.study_dir(study)/'run/masks').glob('*.npy'))]]
def hashes():return [hashlib.sha256(p.read_bytes()).hexdigest() for p in sources]
before=hashes()

errors=[];captures={}
app=QApplication(sys.argv[:1]);window=Window(args.url,output/'profile',session_cookie);window.showMaximized()
def js(code,callback=lambda _:None):window.page.runJavaScript(code,callback)
def tab(text):js(f"[...document.querySelectorAll('.segmented button')].find(x=>x.textContent==={json.dumps(text)})?.click()")
def theme(value):js("[...document.querySelectorAll('.theme-button')].find(x=>x.textContent.includes("+json.dumps('Светлая тема' if value=='light' else 'Тёмная тема')+"))?.click()")
def select_study(identity):js("window.dispatchEvent(new CustomEvent('sudnext:study',{detail:"+json.dumps(identity)+"}))")
def track_requests():js("window.kidneyRequests=[];if(!window.originalFetch){window.originalFetch=window.fetch;window.fetch=(...args)=>{const url=String(args[0]);if(url.includes('/kidneys/'))window.kidneyRequests.push(url);return window.originalFetch(...args)}}")
def capture(name,then):
    js("document.querySelector('.kidney-scene,.voxel-scene')?.scrollIntoView({block:'center'})",
       lambda _:QTimer.singleShot(350,lambda:measure(name,then)))
def measure(name,then):
    def done(raw):
        try:
            state=json.loads(raw);assert state['ready']=='true',state
            assert not state['errors'],state
            assert 'gradient' in state['background'],state
            state['offset']=[window.view.pos().x(),window.view.pos().y()]
            screenshot=window.grab();state['ratio']=screenshot.devicePixelRatio();screenshot.save(str(output/(name+'.png')))
            captures[name]=state
            QTimer.singleShot(400,then)
        except Exception as exc:errors.append(name+': '+repr(exc));window.close()
    js("""(()=>{const el=document.querySelector('.kidney-scene,.voxel-scene');return JSON.stringify({
      ready:el?.dataset.kidneyReady||el?.dataset.voxelReady,
      side:document.querySelector('[data-kidney-side]')?.dataset.kidneySide,
      select:document.querySelector('[aria-label="Отображаемая почка"]')?.value,
      theme:document.documentElement.dataset.theme,background:el&&getComputedStyle(el).backgroundImage,
      rect:el?.getBoundingClientRect().toJSON(),requests:window.kidneyRequests,
      cameras:el?.dataset.cameras,
      errors:[...document.querySelectorAll('.scene-message.error,.voxel-message.error')].map(x=>x.textContent)})})()""",done)

def wait_for(condition,then,attempt=0):
    def done(ok):
        if ok:QTimer.singleShot(500,then)
        elif attempt<100:QTimer.singleShot(250,lambda:wait_for(condition,then,attempt+1))
        else:errors.append('Timed out waiting for '+condition);window.close()
    js('Boolean('+condition+')',done)
def kidney_ready(side):
    return f"document.querySelector('.kidney-scene[data-kidney-ready=\"true\"][data-active-side=\"{side}\"]')"
def shot(name,condition,then):wait_for(condition,lambda:capture(name,then))
def left_scene():
    js("window.kidneyRequests=[]")
    tab('3D · почки')
    shot('left-default',kidney_ready('left'),window.close)
def left_study():
    select_study(args.left)
    wait_for(f"document.querySelector('.app-shell')?.dataset.studyId==={json.dumps(args.left)} && document.querySelector('.finding.active')",left_scene)
def stone_light():
    theme('light')
    shot('stone-light',"document.documentElement.dataset.theme==='light' && document.querySelector('.voxel-scene[data-voxel-ready=\"true\"]')",left_study)
def stone_dark():
    tab('3D · камень')
    shot('stone-dark',"document.querySelector('.voxel-scene[data-voxel-ready=\"true\"]')",stone_light)
def right_dark():
    theme('dark')
    shot('right-dark',"document.documentElement.dataset.theme==='dark' && "+kidney_ready('right'),stone_dark)
def new_stone():
    js("window.kidneyRequests=[];[...document.querySelectorAll('.finding')].find(x=>x.textContent.includes('Камень 2'))?.click()")
    shot('right-new-stone',kidney_ready('right'),right_dark)
def both():
    js("const el=document.querySelector('[aria-label=\"Отображаемая почка\"]');el.value='both';el.dispatchEvent(new Event('change',{bubbles:true}))")
    shot('both-manual',kidney_ready('both'),new_stone)
def right_scene():
    theme('light');track_requests();tab('3D · почки')
    shot('right-light',kidney_ready('right'),both)
def begin():
    select_study(args.right)
    wait_for(f"document.querySelector('.app-shell')?.dataset.studyId==={json.dumps(args.right)} && document.querySelector('.finding.active')",right_scene)
QTimer.singleShot(1500,begin);QTimer.singleShot(120000,window.close)
try:
    app.exec();assert not errors,errors
    assert len(captures)==7,captures.keys()
    for name in ('right-light','right-new-stone','right-dark'):
        assert captures[name]['side']==captures[name]['select']=='right',(name,captures[name])
    assert captures['both-manual']['side']==captures['both-manual']['select']=='both'
    assert captures['left-default']['side']==captures['left-default']['select']=='left'
    for name,side in [('right-light','right'),('right-new-stone','right'),('left-default','left')]:
        urls=captures[name]['requests'];assert urls and all(url.endswith('/kidneys/'+side) for url in urls),(name,urls)
    assert captures['stone-dark']['cameras']==captures['stone-light']['cameras'],'Theme changed the stone camera'
    for name,state in captures.items():
        r=state['rect'];d=state['ratio'];dx,dy=state['offset']
        pixels=np.asarray(Image.open(output/(name+'.png')).convert('RGB'))
        x=int((r['x']+dx+10)*d);y=int((r['y']+dy+80)*d)
        rgb=pixels[y,x].tolist();state['background_pixel']=rgb
        assert min(rgb)>90,('3D background is still black',name,rgb)
    assert captures['stone-dark']['background_pixel']!=captures['stone-light']['background_pixel']
    assert hashes()==before,'Source results or masks changed'
except Exception as exc:errors.append(repr(exc))
finally:
    (output/'result.json').write_text(json.dumps(dict(captures=captures,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
if errors:raise SystemExit(str(errors))
print('Qt/WebGL: soft backgrounds, both themes, right/left defaults, manual both, new-stone reset: PASS')
