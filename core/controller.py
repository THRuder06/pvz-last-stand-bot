import ctypes as C
from ctypes import wintypes as W
import time
import pyautogui as pg
from core.window_manager import u

pg.FAILSAFE = True
pg.PAUSE = .06

class Controller:
    def __init__(self, manager, dry_run=True):
        self.manager, self.dry_run = manager, dry_run
        self.actions = []

    def click(self, x, y, button='left', fast=False):
        w = self.manager.current()
        if not w.foreground or w.minimized: raise InterruptedError('Input paused: game not active')
        px,py = w.screen_point(round(x*w.width/800),round(y*w.height/600))
        if not pg.onScreen(px,py): raise RuntimeError('Input target outside physical screen')
        if u.GetAsyncKeyState(0x78)&0x8000: raise KeyboardInterrupt('F9')
        if u.GetAsyncKeyState(0x77)&0x8000: raise InterruptedError('F8 pause')
        self.actions.append((x,y))
        if self.dry_run: return
        # Check occlusion as well as focus. GetAncestor maps child windows to root.
        u.WindowFromPoint.argtypes=[W.POINT]; u.WindowFromPoint.restype=W.HWND
        u.GetAncestor.argtypes=[W.HWND,W.UINT]; u.GetAncestor.restype=W.HWND
        hit=u.WindowFromPoint(W.POINT(px,py))
        if u.GetAncestor(hit,2) != w.hwnd: raise RuntimeError('Input target obscured')
        pg.moveTo(px,py,duration=0 if fast else .06,_pause=not fast)
        if self.manager.current()!=w: raise RuntimeError('Window moved during input')
        # PvZ polls mouse state per frame; a zero-duration down/up can be missed in battle.
        pg.mouseDown(button=button,_pause=not fast)
        try: time.sleep(.001 if fast else .08)
        finally: pg.mouseUp(button=button,_pause=not fast)
        if fast: time.sleep(.001)

    def cancel(self,fast=False):
        if self.manager.current().foreground:
            self.click(780,90,button='right',fast=fast)

def bring_into_view(manager):
    """Explicit setup action; never called automatically from bot polling."""
    w=manager.current()
    u.SetWindowPos.argtypes=[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT]
    u.SetWindowPos.restype=W.BOOL
    u.SetForegroundWindow.argtypes=[W.HWND]; u.SetForegroundWindow.restype=W.BOOL
    if not u.SetWindowPos(w.hwnd,None,100,100,0,0,0x0001|0x0004):
        raise RuntimeError('Could not move window')
    u.SetForegroundWindow(w.hwnd)
    time.sleep(.2)
