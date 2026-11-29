import time
import logging

TARGETS=[(2,8,'garlic'),(2,9,'garlic'),(5,8,'garlic'),(5,9,'garlic'),
         (1,5,'pumpkin'),(6,5,'pumpkin')]

class RepairManager:
    def __init__(self):
        self.missing={}; self.attempts={}; self.last={}; self.uncertain={}; self.probes={}; self.statuses={}
        self.severe={}; self.last_health_check=0; self.last_diagnostic=0

    def next(self,frame,vision,sun):
        for r,c,p in TARGETS:
            key=(r,c,p); status=vision.cell_status(frame,r,c,p)
            self.statuses[key]=status
            self.missing[key]=self.missing.get(key,0)+1 if status=='absent' else 0
            self.uncertain[key]=self.uncertain.get(key,0)+1 if status=='unknown' else 0
            if status=='present': self.attempts[key]=0; self.probes[key]=0
        # Preventive replacement only at the final visible damage stage, with enough sun left for at least two Garlic replacements.
        now=time.monotonic()
        if now-self.last_health_check>.2:
            self.last_health_check=now
            for key in [(1,5,'pumpkin'),(6,5,'pumpkin')]:
                r,c,p=key
                severe=vision.severe_pumpkin(frame,r,c)
                self.severe[key]=self.severe.get(key,0)+1 if severe else 0
        reserve=max(100,50*sum(self.missing.get(k,0)>=4 for k in TARGETS if k[2]=='garlic'))
        ready=vision.ready(frame,'pumpkin')
        if any(n>=2 for n in self.severe.values()) and now-self.last_diagnostic>=5:
            self.last_diagnostic=now
            logging.info('PUMPKIN damage3=%s sun=%s required=%s ready=%s',
                         [k[:2] for k,n in self.severe.items() if n>=2],sun,125+reserve,ready)
        if sun is not None and sun>=125+reserve and ready:
            for key,n in self.severe.items():
                if n>=2 and now-self.last.get(key,0)>2:
                    return key
        ordered=sorted(TARGETS,key=lambda k:(self.missing.get(k,0)<4,self.last.get(k,0)))
        for key in ordered:
            r,c,p=key
            absent=self.missing.get(key,0)>=4
            probe=p=='garlic' and self.uncertain.get(key,0)>=3 and self.probes.get(key,0)<3
            if not (absent or probe): continue
            if self.attempts.get(key,0)>=3: raise RuntimeError(f'Repair failed repeatedly: {key}')
            if time.monotonic()-self.last.get(key,0)<8: continue
            if sun is None or sun<({'garlic':50,'pumpkin':125}[p]): continue
            if not vision.ready(frame,p): continue
            return key

    def attempted(self,key):
        self.last[key]=time.monotonic()
        if self.statuses.get(key)=='unknown': self.probes[key]=self.probes.get(key,0)+1
        else: self.attempts[key]=self.attempts.get(key,0)+1
        self.missing[key]=0

    def clear_evidence(self):
        self.missing={}; self.uncertain={}; self.severe={}
