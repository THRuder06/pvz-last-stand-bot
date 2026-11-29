import ctypes as C
from ctypes import wintypes as W

class SingleInstance:
    def __init__(self,name='Local\\PvZLastStandImageBot'):
        self.kernel=C.WinDLL('kernel32',use_last_error=True)
        self.kernel.CreateMutexW.argtypes=[C.c_void_p,W.BOOL,W.LPCWSTR]
        self.kernel.CreateMutexW.restype=W.HANDLE
        self.kernel.CloseHandle.argtypes=[W.HANDLE]
        self.handle=self.kernel.CreateMutexW(None,False,name)
        if not self.handle: raise OSError('Could not create bot mutex')
        if C.get_last_error()==183:
            self.close(); raise RuntimeError('Another bot instance is already running')
    def close(self):
        if self.handle: self.kernel.CloseHandle(self.handle); self.handle=None
