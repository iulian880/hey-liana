"""Runs the trainer, but gives the sounds it has read from the disk back to Windows when it holds many of them."""
import ctypes, runpy, sys, threading, time
from ctypes import wintypes

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetCurrentProcess.restype = wintypes.HANDLE
k.K32EmptyWorkingSet.argtypes = [wintypes.HANDLE]
k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]

class Counters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "private", "peakprivate")]

def watch():
    me, c = k.GetCurrentProcess(), Counters(); c.cb = ctypes.sizeof(c); worst = 0; said = 0
    while True:
        k.K32GetProcessMemoryInfo(me, ctypes.byref(c), c.cb); worst = max(worst, c.now)
        if c.now > 5 << 30: k.K32EmptyWorkingSet(me)
        if time.time() - said > 20:
            said = time.time(); print("%.1f GB held, most %.1f, own %.1f" % (c.now / 2**30, worst / 2**30, c.private / 2**30), file=open("memory.log", "a"), flush=True)
        time.sleep(2)

if __name__ == "__main__":
    threading.Thread(target=watch, daemon=True).start()
    sys.argv = sys.argv[1:]
    runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)
