"""Stage 2: read-only diagnostics, client capture and grid calibration."""
import argparse
import json
import logging
from pathlib import Path
import time
from datetime import datetime
import cv2
import numpy as np
import yaml
from core.window_manager import WindowManager, Hotkeys, dpi_awareness
from vision.screen_capture import ScreenCapture, background_snapshot
from vision.board_detector import Calibration, match_reference, overlay

ROOT = Path(__file__).resolve().parent

def read_image(path):
    result = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if result is None: raise ValueError(f'Cannot read image: {path}')
    return result

def save_image(path, frame):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode('.png',frame)
    if not ok: raise RuntimeError('PNG encoding failed')
    encoded.tofile(str(path))

def write_json(path, obj):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
    # Windows readers may briefly hold the destination without delete sharing.
    for attempt in range(6):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 5: raise
            time.sleep(.025 * (attempt + 1))

def main():
    dpi_awareness()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['windows','snapshot','calibrate','diagnose'])
    parser.add_argument('--hwnd',type=int)
    parser.add_argument('--image',type=Path,help='Offline screenshot')
    parser.add_argument('--background',action='store_true',help='PrintWindow snapshot only')
    parser.add_argument('--bounds',type=float,nargs=4,metavar=('LEFT','TOP','RIGHT','BOTTOM'))
    parser.add_argument('--manual',action='store_true',help='Click top-left and bottom-right board corners')
    parser.add_argument('--dry-run',action='store_true',help='Explicit read-only mode (always enabled at this stage)')
    parser.add_argument('--seconds',type=float,default=0,help='Live diagnostic duration; 0 until F9')
    parser.add_argument('--output',type=Path,default=ROOT/'logs'/'latest.png')
    args=parser.parse_args()
    if args.background and args.command != 'snapshot':
        parser.error('--background is only supported for snapshot')
    cfg=yaml.safe_load((ROOT/'config.yaml').read_text(encoding='utf-8'))
    (ROOT/'logs').mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',
                        handlers=[logging.StreamHandler(),logging.FileHandler(ROOT/'logs'/'bot.log',encoding='utf-8')])
    manager=WindowManager(cfg['window_title'],args.hwnd)
    if args.command=='windows':
        print(json.dumps([w.dict() for w in manager.find_all()],indent=2)); return
    capture=ScreenCapture()
    last_frame=None
    try:
        def acquire():
            if args.image: return read_image(args.image),None
            before=manager.current()
            frame=background_snapshot(before) if args.background else capture.grab(before)
            after=manager.current()
            if before != after: raise RuntimeError('Window changed during capture; retry')
            return frame,before
        if args.command in ['snapshot','calibrate'] or args.image:
            last_frame,window=acquire()
        if args.command=='snapshot':
            save_image(args.output,last_frame)
            write_json(args.output.with_suffix('.json'),{'window':window.dict() if window else None,
                       'capture':'PrintWindow' if args.background else 'screen','shape':list(last_frame.shape)})
            print(args.output); return
        reference=read_image(ROOT/cfg['reference'])
        cal_path=ROOT/cfg['calibration']
        targets=yaml.safe_load((ROOT/cfg['strategy']).read_text(encoding='utf-8'))['cells']
        if args.command=='calibrate':
            h,w=last_frame.shape[:2]
            bounds=args.bounds
            source='explicit_bounds'
            if args.manual:
                points=[]
                def click(event,x,y,flags,param):
                    if event==cv2.EVENT_LBUTTONDOWN and len(points)<2: points.append((x,y))
                cv2.namedWindow('Calibration: two corners, Enter save, Esc cancel',cv2.WINDOW_AUTOSIZE)
                cv2.setMouseCallback('Calibration: two corners, Enter save, Esc cancel',click)
                while True:
                    preview=last_frame.copy()
                    for p in points: cv2.circle(preview,p,5,(0,255,255),2)
                    cv2.imshow('Calibration: two corners, Enter save, Esc cancel',preview)
                    key=cv2.waitKey(30)&255
                    if key==27: return
                    if key==ord('r'): points=[]
                    if key==13 and len(points)==2: break
                    if cv2.getWindowProperty('Calibration: two corners, Enter save, Esc cancel',cv2.WND_PROP_VISIBLE)<1: return
                bounds=[*points[0],*points[1]]; source='manual_corners'
            if bounds is None:
                score=match_reference(last_frame,reference)
                if score<cfg['scene_threshold']:
                    raise RuntimeError(f'Pool scene not recognized ({score:.3f}); show board or use --manual')
                rh,rw=reference.shape[:2]
                bounds=[40*w/rw,85*h/rh,760*w/rw,595*h/rh]
                source=f'reference_scaled:score={score:.3f}'
            calibration=Calibration(w,h,bounds,source)
            write_json(cal_path,calibration.dict())
            save_image(args.output,overlay(last_frame,calibration,'CALIBRATION / TARGET PLAN (not plant detection)',targets))
            write_json(ROOT/'logs'/'cell_centers.json',[
                {'row':r,'col':c,'client':calibration.cell(r,c)} for r in range(1,7) for c in range(1,10)])
            print(f'Saved {cal_path}; preview: {args.output}'); return
        calibration=Calibration(**json.loads(cal_path.read_text(encoding='utf-8'))) if cal_path.exists() else None
        keys=Hotkeys(); running=False; start=time.monotonic(); previous_status=None
        # Live starts paused. F8 toggles, F9 exits. Offline is one-shot and never sends input.
        while True:
            if not args.image:
                if keys.pressed(0x78): break
                if keys.pressed(0x77): running=not running
                if args.seconds and time.monotonic()-start>=args.seconds: break
                if not running:
                    status='PAUSED: F8 start/pause; F9 stop'
                    if status != previous_status: logging.info(status); previous_status=status
                    time.sleep(.05); continue
                try: last_frame,window=acquire()
                except RuntimeError as exc:
                    status=str(exc)
                    if status != previous_status: logging.info(status); previous_status=status
                    time.sleep(.1); continue
            score=match_reference(last_frame,reference)
            valid=calibration is not None and score>=cfg['scene_threshold']
            if valid:
                try: calibration.cell(6,9,last_frame.shape[1],last_frame.shape[0])
                except ValueError: valid=False
            status=f'DRY RUN / {"POOL CANDIDATE" if valid else "UNKNOWN"} / score={score:.2f} / NO INPUT'
            preview=overlay(last_frame,calibration if valid else None,status,targets)
            save_image(args.output,preview)
            write_json(args.output.with_suffix('.json'),{'state':'pool_candidate' if valid else 'unknown',
                       'score':score,'dry_run':True,'next_action':'none: stage 2 diagnostics',
                       'window':window.dict() if window else None})
            if status!=previous_status: logging.info(status); previous_status=status
            if args.image: break
            # No preview window steals focus from the game. PNG refreshes at configured FPS.
            time.sleep(1/max(1,min(15,cfg['capture_fps'])))
    except Exception:
        logging.exception('Diagnostic stopped')
        if last_frame is not None:
            save_image(ROOT/'logs'/f'error-{datetime.now():%Y%m%d-%H%M%S}.png',last_frame)
        raise
    finally:
        capture.close(); cv2.destroyAllWindows()

if __name__=='__main__':
    main()
