"""Explicit model adapter; receives the immutable per-study detection settings."""
import time
import numpy as np
from .preferences import DetectionSettings
from .core.models import Finding

CLASSES = ('left_kidney','stone','right_kidney','left_kidney_pieloectasy',
           'right_kidney_pieloectasy','staghorn_stones')
REGIONS = {'right':(.2109375,.44531255,.304348,.8105265),
           'left':(.5505955,.7738095,.3012425,.80817)}


def accepted(d,center_gate=True,config=None):
    config=config or DetectionSettings()
    if d.confidence < config.confidence[str(d.class_id)]: return False
    if not center_gate: return True
    sides = ('left',) if d.class_id in (0,3) else ('right',) if d.class_id in (2,4) else ('right','left')
    return any(a-1e-12<=d.x<=b+1e-12 and c-1e-12<=1-d.y<=e+1e-12
               for a,b,c,e in (config.regions()[side] for side in sides))


def detect(images,weights,device,progress,center_gate=True,config=None):
    config=config or DetectionSettings()
    from ultralytics import YOLO,settings
    settings.update({'sync':False,'wandb':False,'mlflow':False,'comet':False,'clearml':False})
    model = YOLO(str(weights),task='detect')
    if tuple(model.names[i] for i in range(len(model.names))) != CLASSES:
        raise ValueError('Checkpoint class order does not match the SUD contract')
    if getattr(model.model.model[-1],'reg_max',None) != 1:
        raise ValueError('Expected YOLO26 DFL-free head')
    findings = []
    for index,path in enumerate(images,1):
        result = model.predict(source=str(path),imgsz=640,conf=min(config.confidence.values()),iou=.3,max_det=1000,
                               device=device,save=False,verbose=False)[0]
        height,width = result.orig_img.shape[:2]
        values = []
        for x0,y0,x1,y1,confidence,cls in result.boxes.data.cpu().numpy():
            if not np.isfinite([x0,y0,x1,y1,confidence,cls]).all(): continue
            x0,x1 = sorted(np.clip([float(x0),float(x1)],0,width))
            y0,y1 = sorted(np.clip([float(y0),float(y1)],0,height))
            if x1<=x0 or y1<=y0: continue
            d = Finding(layer=int(path.stem.rsplit('_',1)[1]),class_id=int(cls),
                x=(x0+x1)/(2*width),y=(y0+y1)/(2*height),width=(x1-x0)/width,
                height=(y1-y0)/height,confidence=float(confidence))
            if accepted(d,center_gate,config): values.append(d)
        # Preserve the existing largest accepted kidney-box rule per class/layer.
        findings.extend(d for d in values if d.class_id in (1,5))
        for cls in (0,2,3,4):
            candidates = [d for d in values if d.class_id==cls]
            if candidates: findings.append(max(candidates,key=lambda d:d.width*d.height))
        progress(35+int(40*index/len(images)),f'YOLO26 · {index}/{len(images)}')
    return tuple(findings)
