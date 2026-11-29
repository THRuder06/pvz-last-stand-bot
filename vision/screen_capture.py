import ctypes as C
from ctypes import wintypes as W
import numpy as np
import mss
from core.window_manager import u

class ScreenCapture:
    """MSS for active live capture; PrintWindow for explicit background snapshots."""
    def __init__(self):
        self.sct = mss.mss()

    def close(self):
        self.sct.close()

    def grab(self, window):
        if window.minimized or not window.foreground:
            raise RuntimeError('Capture paused: game minimized or not foreground')
        if window.width <= 0 or window.height <= 0:
            raise RuntimeError('Invalid client size')
        desktop = self.sct.monitors[0]
        if (window.left < desktop['left'] or window.top < desktop['top'] or
            window.left + window.width > desktop['left'] + desktop['width'] or
            window.top + window.height > desktop['top'] + desktop['height']):
            return background_snapshot(window)
        return np.asarray(self.sct.grab(dict(left=window.left, top=window.top,
                          width=window.width, height=window.height)))[:, :, :3].copy()

def background_snapshot(window):
    """Read-only client snapshot; some DirectX builds do not support PrintWindow."""
    if window.minimized:
        raise RuntimeError('Restore game before capture')
    g = C.WinDLL('gdi32', use_last_error=True)
    for lib, name, args, result in [
        (u, 'GetDC', [W.HWND], W.HDC),
        (u, 'ReleaseDC', [W.HWND, W.HDC], C.c_int),
        (u, 'PrintWindow', [W.HWND, W.HDC, W.UINT], W.BOOL),
        (g, 'CreateCompatibleDC', [W.HDC], W.HDC),
        (g, 'CreateCompatibleBitmap', [W.HDC, C.c_int, C.c_int], W.HBITMAP),
        (g, 'SelectObject', [W.HDC, W.HANDLE], W.HANDLE),
        (g, 'DeleteObject', [W.HANDLE], W.BOOL),
        (g, 'DeleteDC', [W.HDC], W.BOOL),
        (g, 'GetDIBits', [W.HDC, W.HBITMAP, W.UINT, W.UINT, C.c_void_p, C.c_void_p, W.UINT], C.c_int),
    ]:
        fn = getattr(lib, name); fn.argtypes = args; fn.restype = result
    class Header(C.Structure):
        _fields_ = [('size', W.DWORD), ('width', W.LONG), ('height', W.LONG),
                    ('planes', W.WORD), ('bits', W.WORD), ('compression', W.DWORD),
                    ('image_size', W.DWORD), ('xppm', W.LONG), ('yppm', W.LONG),
                    ('used', W.DWORD), ('important', W.DWORD)]
    dc = u.GetDC(window.hwnd)
    mem = g.CreateCompatibleDC(dc)
    bitmap = g.CreateCompatibleBitmap(dc, window.width, window.height)
    previous = g.SelectObject(mem, bitmap)
    try:
        if not u.PrintWindow(window.hwnd, mem, 1):
            raise RuntimeError('PrintWindow unsupported; foreground game and use snapshot')
        g.SelectObject(mem, previous)
        header = Header(C.sizeof(Header), window.width, -window.height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = np.zeros((window.height, window.width, 4), dtype=np.uint8)
        if g.GetDIBits(dc, bitmap, 0, window.height, pixels.ctypes.data, C.byref(header), 0) != window.height:
            raise RuntimeError('GetDIBits failed')
        frame = pixels[:, :, :3].copy()
        if frame.std() < 3:
            raise RuntimeError('Blank PrintWindow result; use foreground capture')
        return frame
    finally:
        g.SelectObject(mem, previous)
        g.DeleteObject(bitmap); g.DeleteDC(mem); u.ReleaseDC(window.hwnd, dc)
