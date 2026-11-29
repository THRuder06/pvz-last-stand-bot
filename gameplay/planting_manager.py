from vision.game_vision import SEEDS
import cv2
import numpy as np
from pathlib import Path

class PlantingManager:
    def __init__(self,strategy,reference):
        self.strategy=strategy; self.reference=reference
        self.queue=[]; self.started=False
        self.capacity=None
        self.catalogue=cv2.imread(str(Path(__file__).resolve().parents[1]/'assets/seed_catalogue.png'))

    def slot_count(self,frame):
        # Measured GOTY chooser borders: 558 for nine slots, 599 for ten.
        # Ten-slot cards are packed more tightly; do not extrapolate width.
        # Keep both samples INSIDE the frame: the old rounded-corner sample
        # included background zombies, whose lineup changes each level.
        edges=[];confidence=[]
        for x0,x1,y0,y1 in ((550,556,15,68),(540,554,80,84)):
            tpl=self.catalogue[y0:y1,x0:x1]
            scores=cv2.matchTemplate(frame[y0:y1,390:660],tpl,cv2.TM_CCOEFF_NORMED)
            _,score,_,point=cv2.minMaxLoc(scores)
            edges.append(390+point[0]+558-x0);confidence.append(score)
        edge=edges[0];score=min(confidence)
        borders={9:558,10:599}
        count=min(borders,key=lambda n:abs(edge-borders[n]))
        if score<.90 or abs(edges[0]-edges[1])>2 or abs(edge-borders[count])>2:
            raise RuntimeError(f'Cannot verify 9 or 10 seed slots (edge={edge}, score={score:.2f})')
        self.capacity=count
        return count

    def chooser_visible(self,frame):
        template=self.catalogue[91:115,95:365]
        score=cv2.matchTemplate(frame[85:123,65:400],template,cv2.TM_CCOEFF_NORMED)
        return float(score.max())>.75

    def selection(self,frame):
        """Verify top slots and locate the next missing seed in the lower catalogue."""
        count=self.slot_count(frame)
        plants=SEEDS+(['wall_nut'] if count==10 else [])
        for i,plant in enumerate(plants):
            rx=90+52*i
            sx=77+(52 if count==9 else 51)*i
            tpl=(self.catalogue[134:178,188:223] if plant=='wall_nut'
                 else self.reference[13:57,rx+7:rx+42])
            slot=frame[5:65,sx:sx+(52 if count==9 else 51)]
            if float(cv2.matchTemplate(slot,tpl,cv2.TM_CCOEFF_NORMED).max())>.72:
                continue
            # An occupied unexpected slot must be cleared, never silently accepted.
            hsv=cv2.cvtColor(slot,cv2.COLOR_BGR2HSV)
            if np.count_nonzero((hsv[:,:,1]<65)&(hsv[:,:,2]>175))>150:
                return 'clear',(sx+25,35)
            result=cv2.matchTemplate(frame[85:550,0:560],tpl,cv2.TM_CCOEFF_NORMED)
            _,score,_,p=cv2.minMaxLoc(result)
            if score<.68: raise RuntimeError(f'Seed not recognized in catalogue: {plant} ({score:.2f})')
            return 'select',(p[0]+tpl.shape[1]/2,p[1]+85+tpl.shape[0]/2)
        return 'done',None

    def build(self):
        cells=self.strategy['cells']; self.queue=[]
        for c in cells:
            if c['base']: self.queue.append((c['row'],c['col'],c['base']))
        for plant in ['gloom_shroom','gold_magnet','marigold']:
            # Finish each prerequisite layer before upgrading any cell.
            for p in self.strategy['planting_chains'][plant]:
                for c in cells:
                    if c['plant']==plant:
                        self.queue.append((c['row'],c['col'],p))
        for c in cells:
            if c['protection']: self.queue.append((c['row'],c['col'],c['protection']))
        for c in cells:
            if c['plant']=='garlic': self.queue.append((c['row'],c['col'],'garlic'))
        self.started=True
