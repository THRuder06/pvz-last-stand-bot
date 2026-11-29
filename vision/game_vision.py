"""Image-only perception. Unknown/occluded observations never imply plant death."""
import re
from pathlib import Path
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR
from vision.loot_detector import LootDetector

ROOT=Path(__file__).resolve().parents[1]
SEEDS=['lily_pad','marigold','coffee_bean','fume_shroom','gloom_shroom',
       'magnet_shroom','gold_magnet','pumpkin','garlic']

def center(row,col): return 80+80*(col-1),128+85*(row-1)

def normalized_label(text):
    return re.sub('[^a-z0-9]','',text.lower())

def menu_state(words):
    labels=[(normalized_label(w['text']),w['x'],w['y']) for w in words]
    adventure=any('adventure' in label for label,_,_ in labels)
    other_modes=any('survival' in label or 'puzzle' in label for label,_,_ in labels)
    mini_button=any('minigames' in label and x>330 and y>100 for label,x,y in labels)
    # Mini-Games also appears on the MAIN menu button, not just on the list title.
    if (adventure and (other_modes or mini_button)) or (mini_button and other_modes):
        return 'main_menu'
    if any(label=='minigames' and 150<x<650 and y<100 for label,x,y in labels):
        return 'mini_games'
    return None

class Vision:
    def __init__(self):
        self.ocr=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=2)
        self.ref=cv2.imread(str(ROOT/'assets/reference_board.png'))
        self.ref=cv2.resize(self.ref,(800,600))
        self.menu=cv2.resize(cv2.imread(str(ROOT/'assets/reference_menu.png')),(800,600))
        self.loot=LootDetector()
        original=cv2.imread(str(ROOT/'assets/sun_disc.png'),cv2.IMREAD_UNCHANGED)
        if original is None: raise RuntimeError('Required sun_disc.png missing')
        self.sun_templates=[]
        for scale in (.7,.85,1.,1.15,1.3):
            tpl=cv2.resize(original,None,fx=scale,fy=scale)
            self.sun_templates.append((tpl[:,:,:3],(tpl[:,:,3]>240).astype(np.uint8)*255))
        self.sun_coarse=[(cv2.resize(t,None,fx=.5,fy=.5),
                          cv2.resize(m,None,fx=.5,fy=.5,interpolation=cv2.INTER_NEAREST))
                         for t,m in self.sun_templates]
        self.pumpkin_templates={}
        for name in ('healthy','damage1','damage2','damage3'):
            original=cv2.imread(str(ROOT/f'assets/pumpkin_{name}.png'),-1)
            self.pumpkin_templates[name]=[]
            for scale in (.73,.76,.79,.82):
                t=cv2.resize(original,None,fx=scale,fy=scale)
                self.pumpkin_templates[name].append((t[:,:,:3],(t[:,:,3]>220).astype(np.uint8)*255))

    def read_preparation(self,frame):
        """Read only the budget while the preparation screen is verified."""
        if not self.preparation_visible(frame): return self.read(frame,False)
        crop=cv2.copyMakeBorder(frame[62:81,18:82],4,4,4,4,cv2.BORDER_REPLICATE)
        result,_=self.ocr(crop,use_det=False,use_cls=False)
        sun=None
        if result and len(result)==1:
            text,confidence=result[0]
            if confidence>=.65 and re.fullmatch(r'\d+',text):
                value=int(text)
                if value<=6000 and value%25==0: sun=value
        return dict(state='intermission',sun=sun,words=[],loot=[])

    def read(self,frame,scan_loot=True):
        frame=cv2.resize(frame,(800,600))
        # The game never rotates text. Automatic 180-degree classification can
        # turn a short numeric counter such as 2300 into an invalid reading.
        result,_=self.ocr(frame,use_cls=False)
        words=[]
        for box,text,confidence in result or []:
            if confidence<.65: continue
            p=np.array(box)
            words.append(dict(text=text.lower(),x=float(p[:,0].mean()),y=float(p[:,1].mean())))
        text=' '.join(w['text'] for w in words)
        menu=menu_state(words)
        sun=None
        for w in words:
            if w['x']<85 and 55<w['y']<85 and re.fullmatch(r'\d+',w['text']):
                sun=int(w['text'])
                if sun%25 or sun>6000: sun=None
        if sun is None and any(w['x']<85 and 55<w['y']<85 for w in words):
            crop=cv2.copyMakeBorder(frame[62:81,18:82],4,4,4,4,cv2.BORDER_REPLICATE)
            numbers,_=self.ocr(crop,use_det=False,use_cls=False)
            if numbers and len(numbers)==1:
                value,confidence=numbers[0]
                if confidence>.9 and re.fullmatch(r'\d+',value) and int(value)%25==0 and int(value)<=6000:
                    sun=int(value)
        state='unknown'
        if 'suburban almanac' in text: state='almanac'
        elif 'garden is too full' in text: state='garden_full'
        elif 'game paused' in text: state='paused'
        elif 'back to game' in text or 'restart level' in text: state='options'
        elif 'continue game' in text and 'new game' in text: state='continue_dialog'
        elif 'new game' in text and ('sure' in text or 'progress' in text): state='new_confirm'
        elif 'you survived' in text or 'try again' in text: state='defeat'
        elif 'choose your' in text or "let's rock" in text or 'lets rock' in text: state='seed_selection'
        elif menu: state=menu
        elif 'onslaught' in text: state='intermission'
        elif sun is not None and ('laststand' in re.sub('[^a-z]','',text) or
                                 'flagcompleted' in re.sub('[^a-z]','',text) or
                                 'flagscompleted' in re.sub('[^a-z]','',text)): state='active'
        # Reward recognition is calibrated on a real reward screenshot.
        if state in ('active','unknown'):
            point=self.reward_point(frame)
            if point:
                state='reward'; words.append(dict(text='reward',x=point[0],y=point[1]))
        if state=='unknown' and sun is not None and ('you found some chocolate' in text or 'plant for your zen garden' in text):
            state='active'
        loot=self.loot.detect(frame) if scan_loot and state in ('active','intermission','reward') else []
        return dict(state=state,sun=sun,words=words,text=text,loot=loot)

    def reward_point(self,frame):
        tpl=cv2.imread(str(ROOT/'assets/reward.png'))
        if tpl is None: return None
        for scale in np.arange(.65,1.61,.05):
            scaled=cv2.resize(tpl,None,fx=scale,fy=scale)
            score=cv2.matchTemplate(frame,scaled,cv2.TM_CCOEFF_NORMED)
            _,maximum,_,loc=cv2.minMaxLoc(score)
            if maximum>.88: return loc[0]+scaled.shape[1]/2,loc[1]+scaled.shape[0]/2
        return None

    def button(self,obs,phrase):
        candidates=[w for w in obs['words'] if normalized_label(phrase) in normalized_label(w['text'])]
        return (candidates[-1]['x'],candidates[-1]['y']) if candidates else None

    def cell_status(self,frame,row,col,plant):
        x,y=center(row,col)
        if plant=='pumpkin': roi=frame[y-6:min(y+32,560),x-30:x+30]
        else: roi=frame[y-27:y+25,x-27:x+27]
        hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
        if plant=='pumpkin':
            mask=cv2.inRange(hsv,(8,130,90),(32,255,255))
            # Shell has a broad orange surface; flower centers are above this crop.
            if np.count_nonzero(mask)/mask.size>.13: return 'present'
        else:
            beige=cv2.inRange(hsv,(10,15,130),(45,125,255))
            if np.count_nonzero(beige)>300: return 'present'
        grass=cv2.inRange(hsv,(32,105,45),(95,255,255))
        green=np.count_nonzero(grass)/grass.size
        if green>(.55 if plant=='pumpkin' else .80): return 'absent'
        return 'unknown'

    def ready(self,frame,plant):
        i=SEEDS.index(plant); x=90+52*i
        roi=frame[11:60,x+4:x+45]
        # Dark cooldown overlay or unaffordable card lowers value and whites.
        hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
        top=cv2.cvtColor(frame[10:19,x+5:x+40],cv2.COLOR_BGR2HSV)[:,:,2]
        return (float(np.mean(top))>175 and float(np.mean(hsv[:,:,2]))>120
                and np.count_nonzero(hsv[:,:,2]>195)>180)

    def severe_pumpkin(self,frame,row,col):
        x,y=center(row,col)
        roi=frame[y-35:min(600,y+45),x-55:x+55]
        # Ignore the bottom text and, in a second view, the right side where
        # biting zombies overlap. Earlier damage stages remain explicit negatives.
        for visible in ('full','left'):
            scores={}
            for name,templates in self.pumpkin_templates.items():
                matches=[]
                for t,alpha in templates:
                    mask=alpha.copy()
                    mask[int(mask.shape[0]*.72):]=0
                    if visible=='left': mask[:,int(mask.shape[1]*.6):]=0
                    result=cv2.matchTemplate(roi,t,cv2.TM_SQDIFF_NORMED,mask=mask)
                    matches.append(float(np.nanmin(result)))
                scores[name]=min(matches)
            if scores['damage3']<.09 and min(scores[n] for n in ('healthy','damage1','damage2'))-scores['damage3']>.025:
                return True
        return False

    def threat_near(self,frame,row,col):
        x,y=center(row,col)
        # Dark outlines and non-green bodies immediately ahead of the protected cell.
        roi=frame[max(90,y-70):min(560,y+20),x+40:min(780,x+125)]
        hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
        green=cv2.inRange(hsv,(32,100,40),(95,255,255))
        dark=hsv[:,:,2]<75
        return np.mean(green==0)>.35 and np.mean(dark)>.10

    def overlay_blocks_board(self,frame):
        gray=cv2.cvtColor(frame[180:400,245:555],cv2.COLOR_BGR2GRAY)
        return np.mean(gray<65)>.45

    def preparation_visible(self,frame):
        if self.overlay_blocks_board(frame): return False
        template=self.ref[570:592,330:480]
        score=cv2.matchTemplate(frame[550:600,270:535],template,cv2.TM_CCOEFF_NORMED)
        return float(score.max())>.75

    def suns(self,frame):
        """Match sun's central disc using the installed game's sprite and alpha mask."""
        roi=frame[90:590,25:780]; small=cv2.resize(roi,None,fx=.5,fy=.5)
        hits=[]
        for (tpl,mask),(coarse,coarse_mask) in zip(self.sun_templates,self.sun_coarse):
            scores=cv2.matchTemplate(small,coarse,cv2.TM_SQDIFF_NORMED,mask=coarse_mask)
            scores=np.nan_to_num(scores,nan=1,posinf=1,neginf=1)
            for _ in range(24):
                value,_,point,_=cv2.minMaxLoc(scores)
                if value>.08: break
                x,y=point; h,w=tpl.shape[:2]
                left=max(0,2*x-4);top=max(0,2*y-4)
                patch=roi[top:min(roi.shape[0],2*y+h+5),left:min(roi.shape[1],2*x+w+5)]
                if patch.shape[0]>=h and patch.shape[1]>=w:
                    refined=cv2.matchTemplate(patch,tpl,cv2.TM_SQDIFF_NORMED,mask=mask)
                    v,_,p,_=cv2.minMaxLoc(np.nan_to_num(refined,nan=1,posinf=1,neginf=1))
                    if v<.025:
                        hit=(25+left+p[0]+w//2,90+top+p[1]+h//2)
                        if all((hit[0]-a)**2+(hit[1]-b)**2>900 for a,b in hits):hits.append(hit)
                scores[max(0,y-15):y+16,max(0,x-15):x+16]=1
        return hits
