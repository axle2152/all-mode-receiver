"""
radio/winpower.py - full speed from Windows, in the background and on battery
=============================================================================
Windows 11 slows programs it takes for background work, most of all on battery: a lower clock, the
efficient cores, coarser timers. It spares a process that plays sound, but FM's helpers
(radio/fm/helper.py) play none: the receiver waits on them, and the sound drops out. full_speed()
tells Windows that the process calling it is not to be slowed. Each process asks for itself.
Elsewhere it does nothing.
"""
import ctypes
import os

PROCESS_POWER_THROTTLING = 4         # which setting (PROCESS_INFORMATION_CLASS)
EXECUTION_SPEED = 0x1                # slower clock, efficient cores
IGNORE_TIMER_RESOLUTION = 0x4        # coarse timers (Windows 11; Windows 10 refuses to hear of it)


class _State(ctypes.Structure):
    _fields_ = [('version', ctypes.c_uint32), ('control', ctypes.c_uint32), ('state', ctypes.c_uint32)]


def full_speed():
    """True if Windows agreed, or it isn't Windows; False if it wouldn't (Windows older than 10
    1709)."""
    if os.name != 'nt':
        return True
    try:
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetProcessInformation.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
        k.SetProcessInformation.restype = ctypes.c_int
        for mask in (EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION, EXECUTION_SPEED):
            s = _State(1, mask, 0)               # ours to say (control), and the answer is no (state)
            if k.SetProcessInformation(k.GetCurrentProcess(), PROCESS_POWER_THROTTLING,
                                       ctypes.byref(s), ctypes.sizeof(s)):
                return True
    except (OSError, AttributeError):
        pass
    return False
