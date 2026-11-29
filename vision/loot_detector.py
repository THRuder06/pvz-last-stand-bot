"""Recognize known bonus sprites on the board, never in menus or the seed bank."""
from pathlib import Path
import cv2
import numpy as np

KINDS = ('present', 'chocolate', 'potted_plant')


class LootDetector:
    def __init__(self, assets=None):
        assets = assets or Path(__file__).resolve().parents[1] / 'assets'
        self.templates = []
        self.sprites={}
        for kind in KINDS:
            sprite = cv2.imread(str(assets / f'loot_{kind}.png'), cv2.IMREAD_UNCHANGED)
            if sprite is None or sprite.shape[2] != 4:
                raise RuntimeError(f'Missing transparent loot sprite: {kind}')
            if kind=='potted_plant':
                # The sprout may cover the soil; recognize the outer rim and body.
                sprite=sprite.copy()
                sprite[:42,20:65,3]=0
            self.sprites[kind]=sprite
            for scale in np.arange(.5, 1.26, .05):
                tpl = cv2.resize(sprite, None, fx=scale*.5, fy=scale*.5)
                mask = (tpl[:,:,3] > 240).astype(np.uint8)*255
                self.templates.append((kind, float(scale), tpl[:,:,:3], mask))

    def detect(self, frame, bounds=(5,90,795,590), kinds=KINDS):
        left,top,right,bottom = bounds
        roi = cv2.resize(frame[top:bottom,left:right], None, fx=.5, fy=.5)
        hits=[]
        for kind,scale,tpl,mask in self.templates:
            h,w = tpl.shape[:2]
            if kind not in kinds or h>roi.shape[0] or w>roi.shape[1]: continue
            scores = cv2.matchTemplate(roi,tpl,cv2.TM_SQDIFF_NORMED,mask=mask)
            scores = np.nan_to_num(scores,nan=1,posinf=1,neginf=1)
            for _ in range(4):
                score,_,point,_ = cv2.minMaxLoc(scores)
                if score > .15: break
                x,y=point
                hits.append(dict(kind=kind,x=left+2*x+w,y=top+2*y+h,score=float(score),scale=scale))
                scores[max(0,y-h):y+h,max(0,x-w):x+w]=1
        selected=[]
        for hit in sorted(hits,key=lambda p:p['score']):
            if all((hit['x']-p['x'])**2+(hit['y']-p['y'])**2>35**2 for p in selected):
                refined=self._refine(frame,hit)
                if refined: selected.append(refined)
        return selected

    def _refine(self,frame,hit):
        sprite=self.sprites[hit['kind']]
        x,y=hit['x'],hit['y']; scale=hit['scale']
        left=max(5,int(x-sprite.shape[1]*(scale+.08)/2-6))
        top=max(90,int(y-sprite.shape[0]*(scale+.08)/2-6))
        right=min(795,int(x+sprite.shape[1]*(scale+.08)/2+6))
        bottom=min(590,int(y+sprite.shape[0]*(scale+.08)/2+6))
        roi=frame[top:bottom,left:right]; best=None
        for s in np.arange(max(.45,scale-.05),scale+.051,.025):
            tpl=cv2.resize(sprite,None,fx=s,fy=s)
            h,w=tpl.shape[:2]
            if h>roi.shape[0] or w>roi.shape[1]: continue
            mask=(tpl[:,:,3]>240).astype(np.uint8)*255
            mask=cv2.erode(mask,np.ones((3,3),np.uint8))
            if np.count_nonzero(mask)<20: continue
            scores=cv2.matchTemplate(roi,tpl[:,:,:3],cv2.TM_SQDIFF_NORMED,mask=mask)
            score,_,point,_=cv2.minMaxLoc(np.nan_to_num(scores,nan=1,posinf=1,neginf=1))
            if score<.04 and (best is None or score<best['score']):
                best=dict(kind=hit['kind'],x=left+point[0]+w//2,y=top+point[1]+h//2,score=float(score))
        return best

    def verify(self, frame, item):
        # The OCR worker's earlier coordinates must still match a fresh frame.
        x,y=item['x'],item['y']
        bounds=(max(5,x-85),max(90,y-85),min(795,x+85),min(590,y+85))
        hits=self.detect(frame,bounds,(item['kind'],))
        return next((p for p in hits if (p['x']-x)**2+(p['y']-y)**2<55**2),None)
