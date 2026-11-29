"""Win32 client-area geometry. No activation, game memory or input injection."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass, asdict

u = C.WinDLL('user32', use_last_error=True)
CALLBACK = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
for name, args, result in [
    ('EnumWindows', [CALLBACK, W.LPARAM], W.BOOL),
    ('GetWindowTextW', [W.HWND, W.LPWSTR, C.c_int], C.c_int),
    ('GetClientRect', [W.HWND, C.POINTER(W.RECT)], W.BOOL),
    ('ClientToScreen', [W.HWND, C.POINTER(W.POINT)], W.BOOL),
    ('GetForegroundWindow', [], W.HWND),
    ('IsWindowVisible', [W.HWND], W.BOOL),
    ('IsIconic', [W.HWND], W.BOOL),
    ('GetWindowThreadProcessId', [W.HWND, C.POINTER(W.DWORD)], W.DWORD),
    ('GetAsyncKeyState', [C.c_int], C.c_short),
]:
    fn = getattr(u, name); fn.argtypes = args; fn.restype = result

def dpi_awareness():
    try:
        fn = u.SetProcessDpiAwarenessContext
        fn.argtypes = [C.c_void_p]; fn.restype = W.BOOL
        fn(C.c_void_p(-4))
    except AttributeError:
        u.SetProcessDPIAware()

@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    title: str
    left: int
    top: int
    width: int
    height: int
    minimized: bool
    foreground: bool

    def dict(self):
        return asdict(self)

    def screen_point(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise ValueError('Point outside client area')
        return self.left + x, self.top + y

class WindowManager:
    def __init__(self, title='Plants vs. Zombies', hwnd=None):
        self.title, self.hwnd = title.casefold(), hwnd

    def find_all(self):
        found = []
        @CALLBACK
        def visit(hwnd, _):
            text = C.create_unicode_buffer(1024)
            u.GetWindowTextW(hwnd, text, len(text))
            if text.value.casefold() == self.title and u.IsWindowVisible(hwnd):
                found.append(self.inspect(hwnd, text.value))
            return True
        u.EnumWindows(visit, 0)
        return found

    def inspect(self, hwnd, title=None):
        rect, point, pid = W.RECT(), W.POINT(), W.DWORD()
        if not u.GetClientRect(hwnd, C.byref(rect)) or not u.ClientToScreen(hwnd, C.byref(point)):
            raise RuntimeError('Window no longer available')
        u.GetWindowThreadProcessId(hwnd, C.byref(pid))
        return Window(int(hwnd), pid.value, title or self.title, point.x, point.y,
                      rect.right, rect.bottom, bool(u.IsIconic(hwnd)),
                      u.GetForegroundWindow() == hwnd)

    def current(self):
        matches = self.find_all()
        if self.hwnd:
            matches = [w for w in matches if w.hwnd == self.hwnd]
        if len(matches) != 1:
            raise RuntimeError(f'Expected one game window, found {len(matches)}; use --hwnd')
        return matches[0]

class Hotkeys:
    def __init__(self):
        self.previous = {}

    def pressed(self, key):
        down = bool(u.GetAsyncKeyState(key) & 0x8000)
        old = self.previous.get(key, False)
        self.previous[key] = down
        return down and not old
