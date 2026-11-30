"""Local UI verification, using a short-lived session from SUDNEXT_QA_COOKIE."""
import os
import argparse
import json
from pathlib import Path
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from sudnext.config import ROOT
from sudnext.desktop import Window

parser=argparse.ArgumentParser()
parser.add_argument('--study',required=True,help='Existing study UUID accessible to the QA session')
parser.add_argument('--url',default='http://127.0.0.1:8092')
args=parser.parse_args()
app=QApplication(sys.argv[:1])
window=Window(args.url,ROOT/'data/verification/qt-web-preview',os.environ['SUDNEXT_QA_COOKIE'])
window.showMaximized()
output=ROOT/'data/verification'

def js(code):window.page.runJavaScript(code)

def capture(name):
    window.grab().save(str(output/name))
    window.page.runJavaScript("JSON.stringify({messages:[...document.querySelectorAll('.scene-message')].map(x=>x.textContent),canvases:document.querySelectorAll('canvas').length})",print)

QTimer.singleShot(3000,lambda:js("window.dispatchEvent(new CustomEvent('sudnext:study',{detail:"+json.dumps(args.study)+"}))"))
QTimer.singleShot(5500,lambda:js("[...document.querySelectorAll('button')].find(x=>x.textContent==='3D · почки')?.click()"))
QTimer.singleShot(25000,lambda:capture('qt-kidneys.png'))
QTimer.singleShot(26000,lambda:js("[...document.querySelectorAll('button')].find(x=>x.textContent==='3D · камень')?.click()"))
QTimer.singleShot(35000,lambda:capture('qt-stone.png'))
QTimer.singleShot(37000,window.close)
sys.exit(app.exec())
