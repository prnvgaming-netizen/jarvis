"""JARVIS Holographic Desktop: a live 3D wallpaper behind the desktop icons.

A frameless WebView2 window showing /wallpaper is re-parented into the desktop (behind the icons, like Wallpaper
Engine / Lively). The speakers are listened to (WASAPI loopback) so the reactor pulses with your music.

    pythonw wallpaper.py [--parent PID] [--windowed]
"""

import argparse
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).parent
PORT = 8000
TITLE = "JARVIS Holographic Desktop"
u = ctypes.WinDLL("user32", use_last_error=True)  # private copy: our argtypes must not leak into pywebview

try:
    u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: real pixels
except Exception:
    pass

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_CAPTION, WS_THICKFRAME, WS_VISIBLE = 0x40000000, 0x80000000, 0x00C00000, 0x00040000, 0x10000000
WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x80, 0x40000, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_FRAMECHANGED = 1, 2, 4, 0x10, 0x40, 0x20

u.FindWindowExW.restype = wintypes.HWND
u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
u.FindWindowW.restype = wintypes.HWND
u.SetParent.restype = wintypes.HWND
u.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_uint]
u.SendMessageTimeoutW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM, ctypes.c_uint,
                                  ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def restore_wallpaper():
    """Repaint the normal wallpaper (the desktop keeps the last frame otherwise)."""
    buf = ctypes.create_unicode_buffer(520)
    if ctypes.windll.user32.SystemParametersInfoW(0x0073, 520, buf, 0):  # SPI_GETDESKWALLPAPER
        ctypes.windll.user32.SystemParametersInfoW(0x0014, 0, buf, 0)     # SPI_SETDESKWALLPAPER (no ini write)


def _spawn_workerw(progman):
    res = ctypes.c_size_t()
    u.SendMessageTimeoutW(progman, 0x052C, 0xD, 0x1, 0, 1000, ctypes.byref(res))
    u.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(res))


def attach(hwnd) -> str:
    """Put our window behind the desktop icons. Handles the Windows 11 24H2+ desktop and the classic one."""
    progman = u.FindWindowW("Progman", None)
    if not progman:
        return "no Progman"
    _spawn_workerw(progman)
    time.sleep(0.3)
    vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)    # virtual screen origin
    sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)      # primary monitor
    style = u.GetWindowLongPtrW(hwnd, GWL_STYLE)
    style = (style & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME)) | WS_CHILD | WS_VISIBLE
    u.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
    ex = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    ex = (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE

    worker = u.FindWindowExW(progman, None, "WorkerW", None)
    if worker:  # 24H2+: icons (SHELLDLL_DefView) and WorkerW are both children of Progman
        defview = u.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)  # LWA_ALPHA, fully opaque
        u.SetParent(hwnd, progman)
        u.SetWindowPos(hwnd, defview, -vx, -vy, sw, sh, SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
        u.SetWindowPos(worker, hwnd, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        return "progman (24H2 desktop)"

    # classic desktop: the WorkerW right after the top-level window that hosts the icons
    found = {"w": None}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(top, _):
        if u.FindWindowExW(top, None, "SHELLDLL_DefView", None):
            found["w"] = u.FindWindowExW(None, top, "WorkerW", None)
        return True

    u.EnumWindows(enum, 0)
    if not found["w"]:
        return "no WorkerW"
    u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex)
    u.SetParent(hwnd, found["w"])
    u.SetWindowPos(hwnd, None, -vx, -vy, sw, sh, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
    return "workerw (classic desktop)"


# ------------------------------------------------------------------ music: speakers -> beat level for the page

class Beat:
    def __init__(self):
        self.level = 0.0
        self.bass = 0.0
        self.alive = True

    def run(self):
        import numpy as np
        try:
            import pyaudiowpatch as pa
        except ImportError:
            return
        while self.alive:
            try:
                p = pa.PyAudio()
                dev = p.get_default_wasapi_loopback()
                rate, ch = int(dev["defaultSampleRate"]), dev["maxInputChannels"]
                n = rate // 30
                s = p.open(format=pa.paFloat32, channels=ch, rate=rate, input=True, input_device_index=dev["index"],
                           frames_per_buffer=n)
                win = np.hanning(n)
                freqs = np.fft.rfftfreq(n, 1 / rate)
                low = (freqs > 30) & (freqs < 160)
                while self.alive:
                    a = np.frombuffer(s.read(n, exception_on_overflow=False), dtype=np.float32)
                    a = a.reshape(-1, ch).mean(axis=1)
                    if len(a) != n:
                        continue
                    self.level = float(np.sqrt(np.mean(a * a)))
                    spec = np.abs(np.fft.rfft(a * win))
                    self.bass = float(spec[low].mean() / n * 40)
                s.close()
                p.terminate()
            except Exception as exc:  # device changed (headphones plugged in...): reopen
                log("audio:", exc)
                time.sleep(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parent", type=int, default=0)
    ap.add_argument("--windowed", action="store_true", help="debug: a normal window instead of the desktop")
    args = ap.parse_args()
    import webview

    sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    win = webview.create_window(TITLE, f"http://127.0.0.1:{PORT}/wallpaper?native=1", width=sw if not args.windowed else 1280,
                                height=sh if not args.windowed else 720, frameless=not args.windowed,
                                background_color="#01060b", focus=False, x=0, y=0,
                                easy_drag=False)
    beat = Beat()
    threading.Thread(target=beat.run, daemon=True).start()

    def life():
        hwnd = None
        for _ in range(100):
            hwnd = u.FindWindowW(None, TITLE)
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            log("window not found")
            return
        if not args.windowed:
            time.sleep(0.6)
            log("attached:", attach(hwnd))
        explorer_pid = None
        last_check = 0.0
        while True:
            time.sleep(1 / 30)
            try:
                win.run_js(f"window.beat && beat({beat.level:.4f},{beat.bass:.4f})")
            except Exception:
                pass
            now = time.time()
            if now - last_check > 3:
                last_check = now
                if args.parent:
                    try:
                        import psutil
                        if not psutil.pid_exists(args.parent):
                            break
                    except Exception:
                        pass
                # Explorer restarted -> the desktop is new: attach again
                try:
                    import psutil
                    pids = [p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "explorer.exe"]
                    pid = min(pids) if pids else None
                    if explorer_pid and pid and pid != explorer_pid and not args.windowed:
                        time.sleep(2)
                        log("explorer restarted; re-attached:", attach(hwnd))
                    explorer_pid = pid
                except Exception:
                    pass
        beat.alive = False
        try:
            win.destroy()
        except Exception:
            pass

    webview.start(life, private_mode=False, storage_path=str(HERE / "data" / "webview-wall"))
    if not args.windowed:
        restore_wallpaper()


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            restore_wallpaper()
        except Exception:
            pass
