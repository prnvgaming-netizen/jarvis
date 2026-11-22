"""JARVIS powers: screen capture, Windows PC control and weather.

Plain functions (no Claude code here); server.py wraps them as tools.
Everything is Windows-specific and uses only ctypes, Pillow, pycaw and psutil.
"""

import base64
import ctypes
import difflib
import io
import json
import os
import time
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


# ---------------------------------------------------------------- screen

def screenshot_jpeg_b64(max_side: int = 1600) -> str:
    """All monitors as one JPEG, scaled so the longest side is max_side."""
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=72)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- volume & media

def _endpoint_volume():
    import comtypes
    comtypes.CoInitialize()
    from pycaw.pycaw import AudioUtilities
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):  # pycaw >= 2024
        return speakers.EndpointVolume
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def set_volume(level: int | None = None, change: int | None = None, mute: bool | None = None) -> str:
    vol = _endpoint_volume()
    if mute is not None:
        vol.SetMute(1 if mute else 0, None)
    current = round(vol.GetMasterVolumeLevelScalar() * 100)
    if level is not None or change is not None:
        target = max(0, min(100, level if level is not None else current + change))
        vol.SetMasterVolumeLevelScalar(target / 100, None)
        if target > 0 and mute is None:
            vol.SetMute(0, None)
        current = target
    muted = bool(vol.GetMute())
    return f"Volume is {current}%" + (" (muted)" if muted else "")


VK = {
    "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23,
    "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "delete": 0x2E,
    "win": 0x5B, "printscreen": 0x2C,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4


def _key(vk: int, up: bool = False):
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | (KEYEVENTF_KEYUP if up else 0), 0)


def media(action: str) -> str:
    vk = VK.get(action)
    if vk is None or action not in ("play_pause", "next", "previous", "stop"):
        return f"Unknown media action {action}."
    _key(vk)
    _key(vk, up=True)
    return f"Sent {action.replace('_', '/')}."


def press_keys(combo: str) -> str:
    """e.g. "ctrl+s", "alt+tab", "win+d", "enter"."""
    keys = []
    for part in combo.lower().replace(" ", "").split("+"):
        if part in VK:
            keys.append(VK[part])
        elif len(part) == 1 and part.isalnum():
            keys.append(ord(part.upper()))
        else:
            return f"Unknown key '{part}'."
    for k in keys:
        _key(k)
    for k in reversed(keys):
        _key(k, up=True)
    return f"Pressed {combo}."


# SendInput with unicode characters, so any text (emoji, Hindi, ...) can be typed.
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):  # only here so the union has the right size
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def type_text(text: str) -> str:
    events = []
    for ch in text:
        if ch == "\n":
            for up in (0, KEYEVENTF_KEYUP):
                events.append(INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(VK["enter"], 0, up, 0, 0))))
            continue
        raw = ch.encode("utf-16-le")  # emoji etc. become two UTF-16 units (a surrogate pair)
        for code in (int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)):
            for up in (0, KEYEVENTF_KEYUP):
                events.append(INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | up, 0, 0))))
    for i in range(0, len(events), 200):  # chunks keep slow apps from dropping keys
        batch = (INPUT * len(events[i:i + 200]))(*events[i:i + 200])
        user32.SendInput(len(batch), batch, ctypes.sizeof(INPUT))
        time.sleep(0.02)
    return f"Typed {len(text)} characters."


def lock_pc() -> str:
    user32.LockWorkStation()
    return "Locked the PC."


# ---------------------------------------------------------------- clipboard

CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]


def _open_clipboard():
    for _ in range(20):  # another app may hold it for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def get_clipboard() -> str:
    if not _open_clipboard():
        return "(clipboard is busy)"
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return "(the clipboard has no text)"
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def set_clipboard(text: str) -> str:
    data = text.encode("utf-16-le") + b"\0\0"
    if not _open_clipboard():
        return "Clipboard is busy; try again."
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        user32.SetClipboardData(CF_UNICODETEXT, h)
    finally:
        user32.CloseClipboard()
    return f"Copied {len(text)} characters to the clipboard."


# ---------------------------------------------------------------- windows & apps

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _windows() -> list[tuple[int, str]]:
    found = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value.strip() and buf.value not in ("Program Manager",):
                    found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def list_windows() -> str:
    return "\n".join(title for _, title in _windows()) or "(no windows)"


def focus_window(title_part: str) -> str:
    want = title_part.lower()
    for hwnd, title in _windows():
        if want in title.lower():
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            _key(VK["alt"]); _key(VK["alt"], up=True)  # lets us take the foreground
            user32.SetForegroundWindow(hwnd)
            return f"Switched to: {title}"
    return f"No open window matching '{title_part}'."


START_MENUS = [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
               Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
COMMON = {"notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
          "file explorer": "explorer", "explorer": "explorer", "files": "explorer", "cmd": "cmd",
          "command prompt": "cmd", "task manager": "taskmgr", "settings": "ms-settings:",
          "control panel": "control", "snipping tool": "snippingtool"}
# Websites people ask to "open" (an installed app with the exact same name still wins)
SITES = {"youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
         "github": "https://github.com", "linkedin": "https://www.linkedin.com", "instagram": "https://www.instagram.com",
         "netflix": "https://www.netflix.com", "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
         "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai", "google drive": "https://drive.google.com",
         "drive": "https://drive.google.com", "google calendar": "https://calendar.google.com",
         "calendar": "https://calendar.google.com", "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
         "nptel": "https://onlinecourses.nptel.ac.in", "whatsapp web": "https://web.whatsapp.com",
         "youtube music": "https://music.youtube.com", "wikipedia": "https://www.wikipedia.org",
         "stack overflow": "https://stackoverflow.com", "leetcode": "https://leetcode.com", "hotstar": "https://www.hotstar.com",
         "prime video": "https://www.primevideo.com", "twitter": "https://x.com", "x": "https://x.com",
         "reddit": "https://www.reddit.com", "outlook": "https://outlook.live.com"}


def open_app(name: str, strict: bool = False) -> str:
    """strict (instant voice commands): only exact / contained names, no guessing - a wrong guess opens the wrong app."""
    n = name.strip()
    low = n.lower()
    if low.startswith(("http://", "https://")) or (("." in low) and " " not in low and not low.endswith(".exe")):
        os.startfile(n if low.startswith("http") else "https://" + n)
        return f"Opened {n} in the browser."
    if low in COMMON:
        os.startfile(COMMON[low])
        return f"Opened {n}."
    shortcuts = {}
    for root in START_MENUS:
        if root.is_dir():
            for lnk in root.rglob("*.lnk"):
                if "uninstall" not in lnk.stem.lower():
                    shortcuts.setdefault(lnk.stem.lower(), lnk)
    site = low.removesuffix(" website").removesuffix(" site").removesuffix(".com").strip()
    if low in shortcuts:
        best = low
    elif site in SITES:
        os.startfile(SITES[site])
        return f"Opened {n}."
    else:
        contains = [k for k in shortcuts if low in k]
        best = min(contains, key=len) if contains else \
            (None if strict else (difflib.get_close_matches(low, list(shortcuts), 1, 0.75) or [None])[0])
    if best is None and strict:
        return f"Couldn't find an app called {n}."
    if best:
        os.startfile(str(shortcuts[best]))
        return f"Opened {shortcuts[best].stem}."
    try:
        os.startfile(n)
        return f"Opened {n}."
    except OSError:
        return f"Couldn't find an app called {n}."


PROTECTED = {"system", "idle", "csrss.exe", "winlogon.exe", "wininit.exe", "services.exe", "lsass.exe",
             "smss.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe",
             "python.exe", "pythonw.exe", "powershell.exe", "conhost.exe", "explorer.exe"}


def close_app(name: str) -> str:
    want = name.lower().removesuffix(".exe").strip()
    killed = set()
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            pname = (p.info["name"] or "").lower()
            if pname in PROTECTED or want not in pname.removesuffix(".exe"):
                continue
            if "jarvis-window" in " ".join(p.info["cmdline"] or []):
                continue  # never close the JARVIS window itself
            p.terminate()
            killed.add(p.info["name"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return f"Closed {', '.join(sorted(killed))}." if killed else f"No running app matching '{name}'."


# ---------------------------------------------------------------- weather

WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers", 81: "rain showers",
       82: "violent rain showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.load(r)


def weather(city: str) -> str:
    geo = _get_json("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + urllib.parse.quote(city))
    if not geo.get("results"):
        return f"I couldn't find a place called {city}."
    g = geo["results"][0]
    f = _get_json(
        "https://api.open-meteo.com/v1/forecast?timezone=auto&forecast_days=2"
        f"&latitude={g['latitude']}&longitude={g['longitude']}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code")
    c, d = f["current"], f["daily"]
    days = [f"{'Today' if i == 0 else 'Tomorrow'}: {WMO.get(d['weather_code'][i], 'mixed')}, "
            f"{d['temperature_2m_min'][i]:.0f} to {d['temperature_2m_max'][i]:.0f} C, "
            f"{d['precipitation_probability_max'][i]}% chance of rain" for i in range(2)]
    return (f"{g['name']}, {g.get('country', '')}: now {c['temperature_2m']:.0f} C (feels {c['apparent_temperature']:.0f} C), "
            f"{WMO.get(c['weather_code'], 'mixed')}, humidity {c['relative_humidity_2m']}%, wind {c['wind_speed_10m']:.0f} km/h. "
            + " ".join(days))
