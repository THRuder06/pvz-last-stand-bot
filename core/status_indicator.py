"""Non-activating Win32 status panel and asynchronous sound cues."""
import ctypes as C
from ctypes import wintypes as W
import logging
import queue
import threading
import time
import winsound


LABELS = {
    'loading': 'ЗАГРУЗКА', 'paused': 'ПАУЗА', 'running': 'РАБОТАЕТ',
    'waiting': 'ОЖИДАНИЕ ОКНА ИГРЫ', 'stopped': 'ОСТАНОВЛЕН', 'error': 'ОШИБКА',
}
STAGES = {
    'main_menu': 'Открывает Mini-Games', 'mini_games': 'Открывает Last Stand',
    'continue_dialog': 'Выбирает New Game', 'new_confirm': 'Подтверждает новую игру',
    'seed_selection': 'Выбирает растения', 'intermission': 'Проверяет защиту и собирает солнце',
    'active': 'Следит за защитой', 'reward': 'Собирает мешок награды',
    'garden_full': 'Zen Garden заполнен — закрывает уведомление',
    'paused': 'Возобновляет игру', 'options': 'Закрывает меню игры',
    'defeat': 'Перезапускает после поражения', 'unknown': 'Распознаёт экран — ожидайте',
}


def stage_text(obs, setup=False, remaining=0):
    if setup and obs['state'] == 'intermission':
        return f'Расставляет растения: осталось {remaining} действий'
    return STAGES.get(obs['state'], STAGES['unknown'])


def panel_position(work, game=None, width=460, height=78):
    """Return a position wholly outside the game; hide if no free space exists."""
    left, top, right, bottom = work
    if game is None:
        return (left + 8, top + 8) if right-left >= width+16 and bottom-top >= height+16 else None
    gl, gt, gr, gb = game
    x = max(left+8, min(gl, right-width-8))
    y = max(top+8, min(gt, bottom-height-8))
    for px, py in [(x, gb+8), (x, gt-height-8), (gr+8, y), (gl-width-8, y)]:
        if (left <= px and top <= py and px+width <= right and py+height <= bottom
                and (px+width <= gl or px >= gr or py+height <= gt or py >= gb)):
            return px, py
    return None


class StatusIndicator:
    def __init__(self, sound=True, panel=True, dry=False):
        self.sound, self.panel, self.dry = sound, panel, dry
        self._lock = threading.Lock()
        self._state = ('loading', 'Загружает распознавание', None, time.monotonic())
        self._closed = threading.Event()
        self._sounds = queue.Queue()
        self.hwnd = None
        self._audio = threading.Thread(target=self._sound_loop, daemon=True)
        self._worker = threading.Thread(target=self._display_loop, daemon=True)
        self._audio.start(); self._worker.start()

    def update(self, mode, detail='', window=None):
        with self._lock:
            old = self._state[0]
            self._state = (mode, detail, window.hwnd if window else self._state[2], time.monotonic())
        if mode != old:
            logging.info('BOT STATUS: %s — %s', LABELS[mode], detail)
            if self.sound and mode in ('running', 'paused', 'stopped', 'error'):
                self._sounds.put(mode)

    def _sound_loop(self):
        tones = {'running': [(650, 90), (950, 110)], 'paused': [(600, 160)],
                 'stopped': [(700, 100), (400, 180)], 'error': [(350, 180)] * 3}
        while True:
            mode = self._sounds.get()
            if mode is None: return
            try:
                for frequency, duration in tones[mode]: winsound.Beep(frequency, duration)
            except RuntimeError:
                logging.debug('Audio notification unavailable', exc_info=True)

    def _display_loop(self):
        u = C.WinDLL('user32', use_last_error=True)
        k = C.WinDLL('kernel32', use_last_error=True)
        specs = [
            ('CreateWindowExW', [W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p], W.HWND),
            ('SetWindowPos', [W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT], W.BOOL),
            ('SetWindowTextW', [W.HWND,W.LPCWSTR], W.BOOL),
            ('GetWindowRect', [W.HWND,C.POINTER(W.RECT)], W.BOOL),
            ('MonitorFromWindow', [W.HWND,W.DWORD], W.HANDLE),
            ('GetMonitorInfoW', [W.HANDLE,C.c_void_p], W.BOOL),
            ('PeekMessageW', [C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT], W.BOOL),
            ('TranslateMessage', [C.POINTER(W.MSG)], W.BOOL),
            ('DispatchMessageW', [C.POINTER(W.MSG)], C.c_ssize_t),
            ('DestroyWindow', [W.HWND], W.BOOL),
            ('ShowWindow', [W.HWND,C.c_int], W.BOOL),
            ('SendMessageW', [W.HWND,W.UINT,W.WPARAM,W.LPARAM], C.c_ssize_t),
        ]
        for name, args, result in specs:
            fn = getattr(u, name); fn.argtypes = args; fn.restype = result
        k.SetConsoleTitleW.argtypes = [W.LPCWSTR]
        g = C.WinDLL('gdi32')
        g.GetStockObject.argtypes = [C.c_int]; g.GetStockObject.restype = W.HANDLE

        class MonitorInfo(C.Structure):
            _fields_ = [('size',W.DWORD), ('monitor',W.RECT), ('work',W.RECT), ('flags',W.DWORD)]

        try:
            if self.panel:
                # NOACTIVATE + TOOLWINDOW + TRANSPARENT: never take game focus.
                self.hwnd = u.CreateWindowExW(0x08000000 | 0x80 | 0x20, 'STATIC', '',
                    0x80000000 | 0x00800000 | 1, 0, 0, 460, 78, None, None, None, None)
                if not self.hwnd: raise C.WinError(C.get_last_error())
                u.SendMessageW(self.hwnd, 0x0030, g.GetStockObject(17), 1)
            previous_text = None
            while not self._closed.is_set():
                with self._lock: mode, detail, game_hwnd, stamp = self._state
                title = LABELS[mode]
                if self.dry: title += ' [БЕЗ КЛИКОВ]'
                if mode == 'running':
                    if time.monotonic()-stamp > 5: detail = 'Ожидает ответа обработчика…'
                    else: title += ' ' + '. '[(int(time.monotonic()*2) % 2)]
                text = f'PvZ Bot: {title}\r\n{detail}\r\nF8 — старт / пауза бота     F9 — выход'
                if text != previous_text:
                    k.SetConsoleTitleW(f'PvZ Bot: {title} | {detail}')
                    if self.hwnd: u.SetWindowTextW(self.hwnd, text)
                    previous_text = text
                if self.hwnd:
                    rect = W.RECT(); game = None
                    if game_hwnd and u.GetWindowRect(game_hwnd, C.byref(rect)):
                        game = (rect.left, rect.top, rect.right, rect.bottom)
                    monitor = MonitorInfo(); monitor.size = C.sizeof(monitor)
                    u.GetMonitorInfoW(u.MonitorFromWindow(game_hwnd, 2), C.byref(monitor))
                    r = monitor.work
                    position = panel_position((r.left,r.top,r.right,r.bottom), game)
                    if position:
                        u.SetWindowPos(self.hwnd, W.HWND(-1), *position, 460, 78, 0x0010 | 0x0040)
                    else: u.ShowWindow(self.hwnd, 0)
                    msg = W.MSG()
                    while u.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                        u.TranslateMessage(C.byref(msg)); u.DispatchMessageW(C.byref(msg))
                self._closed.wait(.15)
        except Exception:
            logging.exception('Status panel unavailable; console log remains active')
        finally:
            if self.hwnd: u.DestroyWindow(self.hwnd)
            self.hwnd = None

    def close(self):
        self._closed.set(); self._sounds.put(None)
        self._worker.join(timeout=2)
        self._audio.join(timeout=1)
