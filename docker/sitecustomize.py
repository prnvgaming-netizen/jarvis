"""Loaded automatically by Python inside the Docker image (Linux).

JARVIS is a Windows assistant: a few modules call Windows system libraries (user32, kernel32) as soon
as they are imported. On Linux those names don't exist, so the import would crash the whole server. This shim
provides harmless stand-ins: the server, web dashboard, Claude brain, memory, notes, phone (ADB over Wi-Fi) and TV
(network API) all run; the Windows-only desktop tools simply report that they are unavailable when called.
"""
import ctypes
import sys

if sys.platform != "win32":

    class _Unavailable:
        """Any attribute is another stand-in; calling one returns 0 (the Win32 'failed / nothing' value)."""

        def __getattr__(self, name):
            return _Unavailable()

        def __call__(self, *a, **k):
            return 0

    if not hasattr(ctypes, "windll"):
        ctypes.windll = _Unavailable()
    if not hasattr(ctypes, "WinDLL"):
        ctypes.WinDLL = lambda *a, **k: _Unavailable()
    if not hasattr(ctypes, "WINFUNCTYPE"):
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
