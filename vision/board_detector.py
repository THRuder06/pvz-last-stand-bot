from dataclasses import dataclass, asdict
import cv2
import numpy as np

@dataclass
class Calibration:
    width: int
    height: int
    bounds: list
    source: str

    def __post_init__(self):
        x1, y1, x2, y2 = self.bounds
        if not (0 <= x1 < x2 <= self.width and 0 <= y1 < y2 <= self.height):
            raise ValueError('Board bounds must fit client image')

    def cell(self, row, col, width=None, height=None):
        if not (1 <= row <= 6 and 1 <= col <= 9):
            raise ValueError('Cell outside 6x9 board')
        width, height = width or self.width, height or self.height
        if abs(width / height / (self.width / self.height) - 1) > .015:
            raise ValueError('Aspect ratio changed; recalibration required')
        x1, y1, x2, y2 = self.bounds
        return (round((x1 + (col-.5)*(x2-x1)/9)*width/self.width),
                round((y1 + (row-.5)*(y2-y1)/6)*height/self.height))

    def dict(self):
        return asdict(self)

def match_reference(frame, reference):
    """Conservative UI scene anchor. Returns score, not plant detections."""
    scaled = cv2.resize(frame, (reference.shape[1], reference.shape[0]))
    # Static pool separators/grass corners. Do not depend on plant animations.
    patches = [(45, 260, 750, 285), (45, 420, 750, 441), (600, 90, 745, 165)]
    scores = []
    for x1,y1,x2,y2 in patches:
        a = cv2.cvtColor(scaled[max(0,y1-8):min(scaled.shape[0],y2+8),
                                max(0,x1-8):min(scaled.shape[1],x2+8)], cv2.COLOR_BGR2GRAY)
        b = cv2.cvtColor(reference[y1:y2,x1:x2], cv2.COLOR_BGR2GRAY)
        scores.append(float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max()))
    return float(np.median(scores))

def overlay(frame, calibration, status, targets=()):
    out = frame.copy()
    if calibration:
        h, w = frame.shape[:2]
        x1,y1,x2,y2 = calibration.bounds
        sx,sy = w/calibration.width,h/calibration.height
        for col in range(10):
            x = round((x1+(x2-x1)*col/9)*sx)
            cv2.line(out,(x,round(y1*sy)),(x,round(y2*sy)),(70,230,70),1)
        for row in range(7):
            y=round((y1+(y2-y1)*row/6)*sy)
            cv2.line(out,(round(x1*sx),y),(round(x2*sx),y),(70,230,70),1)
        by_cell = {(c['row'],c['col']):c for c in targets}
        for r in range(1,7):
            for c in range(1,10):
                x,y=calibration.cell(r,c,w,h)
                cv2.drawMarker(out,(x,y),(0,255,255),cv2.MARKER_CROSS,10,1)
                cv2.putText(out,f'{r},{c}',(x-15,y+18),0,.36,(255,255,255),1,cv2.LINE_AA)
                target=by_cell.get((r,c))
                if target:
                    label=target['plant'][:3].upper()
                    if target.get('protection'): label+='[P]'
                    if target.get('base'): label+='~'
                    cv2.putText(out,label,(x-26,y+32),0,.30,(0,255,255),1,cv2.LINE_AA)
    cv2.rectangle(out,(0,0),(out.shape[1],26),(20,20,20),-1)
    cv2.putText(out,status[:105],(6,18),0,.43,(255,255,255),1,cv2.LINE_AA)
    return out
