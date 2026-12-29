"""When a test program ends, everything that it started ends too: also after a crash, Ctrl+C, a timeout or the Task Manager.

Windows does that itself: the program is put into a "job object", and so is all that it starts. The job can only be held open by the
program, and Windows ends everything in it as soon as the program is gone. `import tests` does this for every test tool."""
import sys

_job = None  # Windows closes it when this program ends. Never close it by hand: that would end this program too


def end_with_me() -> bool:
    global _job
    if sys.platform != "win32" or _job:
        return bool(_job)
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype, kernel.CreateJobObjectW.argtypes = wintypes.HANDLE, [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)  # programs that are started don't inherit it, so they can't hold it open
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000  # end everything in it when it is closed
    if job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) and \
            kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        _job = job
        return True
    print(f"Warning: if this test is stopped, programs that it started may stay open (Windows error {ctypes.get_last_error()}).", file=sys.stderr)
    if job:
        kernel.CloseHandle(job)
    return False
