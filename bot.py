"""Guarded image-driven Last Stand automation. F8 pause, F9 stop."""
import argparse
import sys
import json
import logging
from pathlib import Path
import time
from concurrent.futures import ThreadPoolExecutor
import cv2
import yaml
from core.window_manager import WindowManager,Hotkeys,dpi_awareness
from core.controller import Controller,bring_into_view
from core.single_instance import SingleInstance
from core.status_indicator import StatusIndicator, stage_text
from vision.screen_capture import ScreenCapture
from vision.game_vision import Vision,SEEDS,center
from gameplay.repair_manager import RepairManager,TARGETS
from gameplay.planting_manager import PlantingManager
from gameplay.loot_manager import LootManager
from main import save_image,write_json

RESOURCE_ROOT=Path(__file__).resolve().parent
ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else RESOURCE_ROOT

class Bot:
    def __init__(self,dry=True):
        self.manager=WindowManager(); self.capture=ScreenCapture()
        self.controller=Controller(self.manager,dry); self.vision=Vision()
        self.repairs=RepairManager(); self.dry=dry
        self.loot=LootManager(); self.status_notice=''; self.notice_until=0
        self.garden_full=False
        self.stats=dict(completed=0,failed=0,repairs=0,restarts=0,sun_clicks=0,errors=[],actions=0)
        self.frame=None; self.pending=None; self.last_ui=0; self.same=0; self.previous=None
        self.strategy=yaml.safe_load((RESOURCE_ROOT/'strategy/last_stand.yaml').read_text())
        self.planting=PlantingManager(self.strategy,self.vision.ref)
        self.setup=False; self.setup_pending=None; self.selection_attempts=0
        self.selection_submitted=None
        self.setup_last_action=0
        self.reward_pending=False; self.round_ready_since=None
        reward_checkpoint=ROOT/'logs/reward-pending.json'
        if reward_checkpoint.exists():
            self.reward_pending=bool(json.loads(reward_checkpoint.read_text()).get('pending'))
        self.ui_attempts={}
        self.expected_sun=5000; self.resume_setup=False
        self.reward_hits=[]
        self.sun_pending=None; self.sun_recent={}
        self.stats.update(sun_collections=0,sun_amount_verified=0,setups_completed=0)
        self.stats.update(loot_clicks=0,loot_by_kind={},garden_full_notices=0)
        stats_file=ROOT/'logs/statistics.json'
        if stats_file.exists():
            previous=json.loads(stats_file.read_text(encoding='utf-8'))
            for key in self.stats:
                if key in previous: self.stats[key]=previous[key]
        self.stats['errors']=self.stats['errors'][-50:]

    def observe(self):
        before=self.manager.current()
        raw=self.capture.grab(before)
        if self.manager.current()!=before: raise RuntimeError('Window changed during observation')
        if abs(before.width/before.height-4/3)>.02: raise RuntimeError('Recalibrate window aspect ratio')
        self.frame=cv2.resize(raw,(800,600))
        return self.vision.read(self.frame)

    def fast_repair(self,obs):
        if self.setup or self.pending or self.setup_pending: return
        if obs['state'] not in ('active','intermission') or time.monotonic()-obs.get('_captured',0)>2.5: return
        if self.vision.overlay_blocks_board(self.frame):
            self.repairs.clear_evidence(); return
        task=self.repairs.next(self.frame,self.vision,obs['sun'])
        if task:
            before=obs['sun'];self.sun_pending=None;self.plant(*task,fast=True)
            if not self.dry:
                self.repairs.attempted(task);self.pending=(*task,before,time.monotonic())
        else: self.collect_suns(obs,time.monotonic())

    def fast_setup(self):
        if self.setup and not self.planting.started and self.selection_submitted is None:
            self.advance_selection()
            return
        if not self.setup or not self.planting.started or self.selection_submitted is not None: return
        if not self.vision.preparation_visible(self.frame): return
        self.advance_setup()

    def advance_selection(self,obs=None):
        now=time.monotonic()
        if not self.planting.chooser_visible(self.frame): return
        if self.selection_submitted is not None:
            if now-self.selection_submitted>12: raise RuntimeError('Seed selection did not transition to the board')
            return
        # Allow the card flight to settle, but do not wait for full-screen OCR.
        if now-self.last_ui<.01: return
        kind,point=self.planting.selection(self.frame)
        signature=(kind,point)
        if signature==getattr(self,'selection_pending',None) and now-self.last_ui<.8: return
        if kind=='done':
            if obs is None: return
            point=self.vision.button(obs,'rock')
            if point is None: raise RuntimeError('Seed selection complete but start button not recognized')
        if self.selection_attempts>=35: raise RuntimeError('Seed selection retry limit reached')
        self.status_notice=f'Выбирает растения: {self.planting.capacity} слотов'
        self.notice_until=now+2
        if kind=='done': self.click(point)
        else: self.click(point,fast=True)
        self.last_ui=time.monotonic(); self.selection_attempts+=1
        self.selection_pending=signature
        if kind=='done' and not self.dry: self.selection_submitted=self.last_ui

    def advance_setup(self,obs=None):
        """Send the complete plan continuously, then audit the budget."""
        now=time.monotonic()
        if self.setup_pending:
            burst=self.setup_pending
            if obs is None or obs.get('_captured',0)<self.setup_last_action+.25: return
            spent=None if obs['sun'] is None else burst['before']-obs['sun']
            total=sum(self.strategy['costs'][task[2]] for task in burst['items'])
            if spent!=total:
                if now-self.setup_last_action>8:
                    raise RuntimeError(f'Continuous setup budget mismatch: spent={spent}, expected={total}; no automatic replay')
                return
            del self.planting.queue[:len(burst['items'])]
            self.expected_sun=burst['before']-total
            self.setup_pending=None
            logging.info('SETUP BURST verified=%s sun=%s',len(burst['items']),self.expected_sun)
            write_json(ROOT/'logs/setup-progress.json',dict(expected_sun=self.expected_sun,queue=self.planting.queue))
        if not self.planting.queue:
            if obs is None or obs.get('_captured',now)<self.setup_last_action: return
            if obs['sun'] is None:
                if now-self.setup_last_action>15: raise RuntimeError('Cannot read final setup budget')
                return
            if obs['sun']!=150: raise RuntimeError(f"Final setup budget mismatch: expected 150, saw {obs['sun']}")
            self.setup=False; self.planting.started=False; self.selection_attempts=0
            self.stats['setups_completed']+=not self.dry
            logging.info('Initial planting verified, 150 sun remaining')
            return
        # Send the entire remaining plan without OCR, cell checks or group waits.
        # Input guards still run on every click; audit an interrupted prefix on resume.
        self.status_notice=f'Непрерывная посадка: {len(self.planting.queue)} действий'
        self.notice_until=now+3
        if not self.dry:
            self.controller.cancel(fast=True)
            self.setup_pending=dict(before=self.expected_sun,items=[])
        for task in self.planting.queue:
            if not self.dry: self.setup_pending['items'].append(task)
            try: self.plant(*task,fast=True)
            finally: self.setup_last_action=time.monotonic()

    def click(self,point,fast=False):
        if point is None: raise RuntimeError('Expected button was not recognized')
        logging.info('CLICK %s dry=%s',point,self.dry)
        self.controller.click(*point,fast=fast); self.stats['actions']+=1

    def plant(self,row,col,plant,fast=False):
        logging.info('PLANT %s at %s,%s',plant,row,col)
        if fast:
            self.controller.click(116+52*SEEDS.index(plant),40,fast=True)
            self.controller.click(*center(row,col),fast=True)
            self.stats['actions']+=2
        else:
            self.click((116+52*SEEDS.index(plant),40))
            time.sleep(.1)
            self.click(center(row,col))

    def collect_suns(self,obs,now):
        raw=self.vision.suns(self.frame)
        suns=[p for p in raw if all((p[0]-q[0])**2+(p[1]-q[1])**2>900 or now-t>.8
                                   for q,t in self.sun_recent.items())]
        if suns: self.controller.cancel(fast=True)
        for point in suns[:8]:
            self.click(point,fast=True)
            self.stats['sun_clicks']+=not self.dry
            if not self.dry:
                if self.sun_pending is None:self.sun_pending=(point,obs['sun'],now)
                self.sun_recent[point]=now
        self.sun_recent={q:t for q,t in self.sun_recent.items() if now-t<3}
        return raw

    def collect_loot(self,now):
        item=self.loot.next(now)
        if not item: return False
        fresh=self.vision.loot.verify(self.frame,item)
        if not fresh: return False
        self.controller.cancel()
        logging.info('COLLECT bonus %s at %s,%s',fresh['kind'],fresh['x'],fresh['y'])
        self.click((fresh['x'],fresh['y']))
        if not self.dry:
            self.loot.attempted(item,now)
            self.stats['loot_clicks']+=1
            counts=self.stats['loot_by_kind']; counts[fresh['kind']]=counts.get(fresh['kind'],0)+1
        names={'present':'подарок','chocolate':'шоколад','potted_plant':'растение в горшке'}
        self.status_notice='Собирает '+names[fresh['kind']]; self.notice_until=now+2
        return True

    def tick(self,obs):
        state=obs['state']; now=time.monotonic()
        self.same=self.same+1 if state==self.previous else 1; self.previous=state
        if self.same==1: self.ui_attempts={}
        self.reward_hits=[t for t in self.reward_hits if now-t<5]
        if state=='reward': self.reward_hits.append(now)
        if state not in ('active','intermission'): self.repairs.clear_evidence()
        visible_loot=[p for p in obs.get('loot',[]) if not self.garden_full or p['kind']=='chocolate']
        if state in ('active','intermission','reward') and not self.setup:
            self.loot.observe(visible_loot,obs.get('_captured',now))
        else: self.loot.clear()
        if state=='garden_full':
            self.garden_full=True
            if self.same>=2 and now-self.last_ui>2:
                buttons=[w for w in obs['words'] if w['text'].strip(' .!')=='ok' and 200<w['x']<600 and 200<w['y']<550]
                if buttons:
                    if self.ui_attempts.get(state,0)>=3: raise RuntimeError('Cannot dismiss full Zen Garden notice')
                    self.click((buttons[-1]['x'],buttons[-1]['y']))
                    self.last_ui=now; self.ui_attempts[state]=self.ui_attempts.get(state,0)+1
                    if not self.dry: self.stats['garden_full_notices']+=1
                    self.status_notice='Zen Garden заполнен — освободите место в саду'
                    self.notice_until=now+30
                    logging.warning(self.status_notice)
            return
        if self.sun_pending:
            point,before,stamp=self.sun_pending
            if obs['sun'] is not None and before is not None and obs['sun']>before:
                self.stats['sun_collections']+=1
                self.stats['sun_amount_verified']+=obs['sun']-before
                self.sun_pending=None
            elif now-stamp>2: self.sun_pending=None
            # Confirmation is accounting only: never block repairs or more suns.
        if self.resume_setup and state=='intermission' and obs['sun'] is not None:
            self.planting.build(); remaining=5000
            while self.planting.queue and remaining>obs['sun']:
                remaining-=self.strategy['costs'][self.planting.queue.pop(0)[2]]
            if remaining!=obs['sun']: raise RuntimeError('Cannot reconcile interrupted setup budget')
            self.expected_sun=remaining; self.setup=True; self.resume_setup=False
        if self.reward_pending and state in ('mini_games','seed_selection','main_menu'):
            self.stats['completed']+=1; self.reward_pending=False
            write_json(ROOT/'logs/reward-pending.json',{'pending':False})
        if state=='seed_selection':
            self.setup=True
            self.advance_selection(obs)
            return
        if self.setup and state=='intermission':
            self.selection_submitted=None
            if not self.planting.started:
                if obs['sun']!=5000: raise RuntimeError('New board must start with 5000 sun')
                self.planting.build(); self.stats['restarts']+=not self.dry
                self.expected_sun=5000
            self.advance_setup(obs)
            return
        if self.pending:
            r,c,p,before,started=self.pending
            if obs.get('_captured',now)<started: return
            seen=self.vision.cell_status(self.frame,r,c,p)
            cost=self.strategy['costs'][p]
            if obs['sun'] is not None and obs['sun']==before-cost and (seen=='present' or p=='garlic'):
                self.stats['repairs']+=1; self.pending=None
                logging.info('VERIFIED repair %s,%s %s',r,c,p)
            elif now-started>4:
                self.controller.cancel(); self.pending=None
            else: return
        if state in ('active','intermission'):
            if self.vision.overlay_blocks_board(self.frame): return
            task=self.repairs.next(self.frame,self.vision,obs['sun'])
            if task:
                self.sun_pending=None
                self.plant(*task,fast=True)
                if not self.dry:
                    self.repairs.attempted(task); self.pending=(*task,obs['sun'],now)
                return
            if self.collect_loot(now): return
            raw_suns=self.collect_suns(obs,now)
            if raw_suns: return
            if state=='intermission' and self.same>=6:
                if raw_suns or visible_loot: return
                # Do not start if a critical cell is absent or occluded.
                statuses=[self.vision.cell_status(self.frame,r,c,p) for r,c,p in TARGETS]
                if all(s=='present' for s in statuses):
                    self.click(self.vision.button(obs,'onslaught')); self.same=0
        elif (self.same>=2 or state=='reward' and len(self.reward_hits)>=2) and now-self.last_ui>2:
            point=None
            if state=='paused': point=self.vision.button(obs,'resume game')
            elif state=='almanac': point=self.vision.button(obs,'close')
            elif state=='options': point=self.vision.button(obs,'back to game')
            elif state=='continue_dialog': point=(506,372)
            elif state=='new_confirm': point=(305,395)
            elif state=='main_menu': point=self.vision.button(obs,'mini games')
            elif state=='mini_games':
                # Last Stand is the bottom-left tile, confirmed by the supplied menu.
                point=self.vision.button(obs,'last stand')
            elif state=='reward':
                # The previous OCR frame may still show the collection animation
                # after the live game has already returned to Mini-Games.
                if self.reward_pending and now-self.last_ui<8: return
                point=self.vision.reward_point(self.frame)
                if point is None: return
                if self.collect_loot(now) or visible_loot: return
            elif state=='defeat': point=self.vision.button(obs,'try again')
            if point:
                if self.ui_attempts.get(state,0)>=3: raise RuntimeError(f'UI transition failed: {state}')
                self.click(point); self.last_ui=now
                self.ui_attempts[state]=self.ui_attempts.get(state,0)+1
                if state=='reward':
                    self.reward_pending=not self.dry
                    if not self.dry: write_json(ROOT/'logs/reward-pending.json',{'pending':True})
                if state=='defeat': self.stats['failed']+=not self.dry
        if state=='unknown' and self.same>40:
            raise RuntimeError('Unrecognized screen for 40 observations')

def main():
    dpi_awareness()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true',help='Enable actual mouse input')
    parser.add_argument('--start',action='store_true',help='Start without F8')
    parser.add_argument('--position-window',action='store_true')
    parser.add_argument('--seconds',type=float,default=0)
    parser.add_argument('--resume-setup',action='store_true',help='Recover this bot\'s interrupted initial planting by exact budget prefix')
    parser.add_argument('--verify-cycle',action='store_true',help='Stop on the next fully rebuilt board after a confirmed victory')
    parser.add_argument('--stop-after-setup',action='store_true',help='Stop on a verified prepared board before starting combat')
    parser.add_argument('--mute',action='store_true',help='Disable status sounds')
    parser.add_argument('--no-status-panel',action='store_true',help='Use console status only')
    args=parser.parse_args()
    lock=SingleInstance()
    (ROOT/'logs').mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s',handlers=[
        logging.StreamHandler(),logging.FileHandler(ROOT/'logs/automation.log',encoding='utf-8')])
    status=StatusIndicator(sound=not args.mute,panel=not args.no_status_panel,dry=not args.execute)
    bot=None; pool=None; failed=False
    keys=Hotkeys(); running=args.start; started=time.monotonic()
    future=None; cached=None; submitted=0
    completed_setup_baseline=None
    window=None; detail='Распознаёт начальный экран'
    try:
        bot=Bot(not args.execute)
        bot.resume_setup=args.resume_setup
        initial_completed=bot.stats['completed']; initial_setups=bot.stats['setups_completed']
        if args.position_window:
            try: bring_into_view(bot.manager)
            except RuntimeError: logging.info('Waiting for a visible game window')
        pool=ThreadPoolExecutor(max_workers=1)
        while not args.seconds or time.monotonic()-started<args.seconds:
            if keys.pressed(0x78): break
            if keys.pressed(0x77):
                running=not running
                bot.repairs.clear_evidence()
                if future: future.cancel()
                future=None; cached=None
                detail='Распознаёт экран после паузы'
            if not running:
                try: window=bot.manager.current()
                except RuntimeError: pass
                status.update('paused','Нажмите F8 в окне игры. Игра сама не ставится на паузу.',window)
                time.sleep(.05); continue
            try: window=bot.manager.current()
            except RuntimeError:
                status.update('waiting','Откройте Plants vs. Zombies')
                if future: future.cancel()
                future=None; cached=None
                time.sleep(.2); continue
            if not window.foreground or window.minimized:
                status.update('waiting','Активируйте окно игры — бот продолжит автоматически',window)
                bot.repairs.clear_evidence()
                if future: future.cancel()
                future=None; cached=None
                time.sleep(.1); continue
            status.update('running',bot.status_notice if time.monotonic()<bot.notice_until else detail,window)
            raw=bot.capture.grab(window)
            if bot.manager.current()!=window: continue
            if abs(window.width/window.height-4/3)>.02: raise RuntimeError('Recalibration required')
            bot.frame=cv2.resize(raw,(800,600))
            if future is None:
                submitted=time.monotonic()
                if bot.setup and bot.planting.started:
                    future=pool.submit(bot.vision.read_preparation,bot.frame.copy())
                else:
                    future=pool.submit(bot.vision.read,bot.frame.copy(),not bot.setup)
            if not future.done():
                if cached:
                    try:
                        if bot.setup: bot.fast_setup()
                        else: bot.fast_repair(cached)
                    except InterruptedError:
                        running=False; bot.repairs.clear_evidence(); keys.previous[0x77]=True
                        status.update('paused','F8 — продолжить. Игра сама не ставится на паузу.',window)
                time.sleep(.02);continue
            obs=future.result();obs['_captured']=submitted;cached=obs;future=None
            detail=stage_text(obs,bot.setup,len(bot.planting.queue))
            status.update('running',bot.status_notice if time.monotonic()<bot.notice_until else detail,window)
            logging.info('%s sun=%s',obs['state'],obs['sun'])
            write_json(ROOT/'logs/observation.json',obs)
            save_image(ROOT/'logs/automation.png',bot.frame)
            try: bot.tick(obs)
            except InterruptedError:
                running=False; bot.repairs.clear_evidence()
                keys.previous[0x77]=True
                status.update('paused','F8 — продолжить. Игра сама не ставится на паузу.',window)
                logging.info('Paused by F8')
            write_json(ROOT/'logs/statistics.json',bot.stats)
            if bot.stats['completed']>initial_completed and completed_setup_baseline is None:
                completed_setup_baseline=bot.stats['setups_completed']
            rebuilt_after_victory=(completed_setup_baseline is not None and bot.stats['setups_completed']>completed_setup_baseline)
            if (args.stop_after_setup and bot.stats['setups_completed']>initial_setups) or (args.verify_cycle and rebuilt_after_victory):
                save_image(ROOT/'logs/verified-next-board.png',bot.frame)
                logging.info('Verified prepared board; stopped before next onslaught')
                break
            time.sleep(.08)
    except KeyboardInterrupt:
        logging.info('Stopped by user')
    except Exception as exc:
        failed=True
        status.update('error','Бот остановлен. Подробности в консоли и logs/automation.log',window)
        logging.exception('Stopped')
        if bot:
            bot.stats['errors'].append(str(exc))
            if bot.frame is not None: save_image(ROOT/'logs/automation-error.png',bot.frame)
        raise
    finally:
        if not failed: status.update('stopped','Для нового запуска откройте run_bot.cmd',window)
        try:
            if bot:
                bot.stats['duration_seconds']=round(time.monotonic()-started,2)
                bot.capture.close()
                write_json(ROOT/'logs/statistics.json',bot.stats)
        finally:
            if pool: pool.shutdown(wait=True)
            time.sleep(.8)
            status.close()
            lock.close()

if __name__=='__main__': main()
