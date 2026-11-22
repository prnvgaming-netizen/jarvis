"""JARVIS Operator engine: see the screen, understand its UI, and drive the mouse/keyboard.

Plain functions (no Claude here); server.py runs the see -> think -> act loop.
  * observe()   screenshot of the primary monitor + every clickable UI element (Windows UI Automation),
                drawn as numbered boxes ("set of marks") so the model can say "click 14".
  * act()       executes one action (click / type / keys / scroll / drag / open ...).
  * Overlay     a click-through HUD bar + target ring that is hidden from screenshots.
  * Recorder    "watch me": low-level mouse/keyboard hooks that log what the user does, for teachable skills.
"""

import base64
import ctypes
import io
import json
import queue
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

try:  # one coordinate space for screenshots, UI Automation and the mouse (screen is 200% scaled)
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

import powers

user32 = ctypes.windll.user32
HERE = Path(__file__).parent

# ---------------------------------------------------------------- UI Automation

_uia = threading.local()

CT = {50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50007: "listitem",
      50011: "menuitem", 50013: "radio", 50015: "slider", 50019: "tab", 50024: "treeitem", 50029: "dataitem",
      50031: "splitbutton", 50030: "document", 50020: "text", 50006: "image", 50018: "tab-list"}
CLICKABLE = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50015, 50019, 50024, 50029, 50031, 50030}


def _auto():
    if getattr(_uia, "auto", None) is None:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _uia.U = U
        _uia.auto = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        cr = _uia.auto.CreateCacheRequest()
        for pid in (30001, 30003, 30005, 30010, 30022, 30019, 30007):  # rect, type, name, enabled, offscreen, password, accesskey
            cr.AddProperty(pid)
        _uia.cache = cr
        conds = [_uia.auto.CreatePropertyCondition(30003, t) for t in CLICKABLE]
        _uia.cond = _uia.auto.CreateOrConditionFromArray(conds)
    return _uia.auto, _uia.U


def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def foreground() -> str:
    return _title(user32.GetForegroundWindow())


def screen_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _collect(root, sw, sh, limit) -> list[dict]:
    auto, U = _auto()
    out = []
    try:
        arr = root.FindAllBuildCache(U.TreeScope_Descendants, _uia.cond, _uia.cache)
    except Exception:
        return out
    for i in range(min(arr.Length, 1500)):
        try:
            e = arr.GetElement(i)
            r = e.CachedBoundingRectangle
            if e.CachedIsOffscreen or not e.CachedIsEnabled:
                continue
            w, h = r.right - r.left, r.bottom - r.top
            if w < 4 or h < 4 or r.right <= 0 or r.bottom <= 0 or r.left >= sw or r.top >= sh:
                continue
            if w * h > sw * sh * 0.6 and e.CachedControlType != 50004:
                continue  # whole-window panes are noise
            name = (e.CachedName or "").strip().replace("\n", " ")
            ct = e.CachedControlType
            if not name and ct not in (50004, 50003, 50030):
                continue
            out.append({"type": CT.get(ct, "item"), "name": name[:60], "password": bool(e.CachedIsPassword),
                        "box": [max(0, r.left), max(0, r.top), min(sw, r.right), min(sh, r.bottom)]})
            if len(out) >= limit:
                break
        except Exception:
            continue
    return out


def elements(limit: int = 140) -> list[dict]:
    """Clickable things on screen: the window in front first, then the taskbar."""
    auto, U = _auto()
    sw, sh = screen_size()
    found = []
    fg = user32.GetForegroundWindow()
    try:
        found += _collect(auto.ElementFromHandle(fg), sw, sh, limit)
    except Exception:
        pass
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    if tray and tray != fg:
        try:
            found += [e for e in _collect(auto.ElementFromHandle(tray), sw, sh, 40) if e["type"] == "button"]
        except Exception:
            pass
    # drop near-duplicates (same box) keeping the named one
    seen, uniq = set(), []
    for e in found:
        k = tuple(v // 6 for v in e["box"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    return uniq


def focused_is_password() -> bool:
    try:
        auto, U = _auto()
        return bool(auto.GetFocusedElement().CurrentIsPassword)
    except Exception:
        return False


def element_at(x: int, y: int) -> dict:
    try:
        auto, U = _auto()
        pt = wintypes.POINT(x, y)
        e = auto.ElementFromPoint(pt)
        return {"type": CT.get(e.CurrentControlType, "item"), "name": (e.CurrentName or "")[:60],
                "password": bool(e.CurrentIsPassword)}
    except Exception:
        return {"type": "item", "name": "", "password": False}


# ---------------------------------------------------------------- observe

MAX_W = 1400
PALETTE = [(255, 64, 129), (0, 200, 255), (255, 179, 0), (118, 255, 3), (213, 0, 249), (255, 87, 34)]


def observe(marks: bool = True) -> dict:
    """Screenshot + numbered elements. Coordinates given to the model are in IMAGE pixels."""
    from PIL import ImageDraw, ImageFont, ImageGrab
    img = ImageGrab.grab().convert("RGB")
    sw, sh = img.size
    scale = min(1.0, MAX_W / sw)
    small = img.resize((round(sw * scale), round(sh * scale))) if scale < 1 else img
    els = elements() if marks else []
    d = ImageDraw.Draw(small)
    try:
        font = ImageFont.truetype("segoeuib.ttf", 13)
        rfont = ImageFont.truetype("segoeui.ttf", 11)
    except OSError:
        font = rfont = ImageFont.load_default()
    W, H = small.size
    for x in range(100, W, 100):  # light ruler so free coordinates are easy to read
        d.line([(x, 0), (x, 6)], fill=(255, 255, 0))
        d.text((x + 2, 6), str(x), fill=(255, 255, 0), font=rfont)
    for y in range(100, H, 100):
        d.line([(0, y), (6, y)], fill=(255, 255, 0))
        d.text((8, y - 6), str(y), fill=(255, 255, 0), font=rfont)
    listing = []
    for i, e in enumerate(els, 1):
        x1, y1, x2, y2 = [round(v * scale) for v in e["box"]]
        e["id"] = i
        e["center"] = [round((e["box"][0] + e["box"][2]) / 2), round((e["box"][1] + e["box"][3]) / 2)]
        col = PALETTE[i % len(PALETTE)]
        d.rectangle([x1, y1, x2, y2], outline=col, width=2)
        tag = str(i)
        tw = d.textlength(tag, font=font)
        ty = y1 - 15 if y1 >= 15 else y1
        d.rectangle([x1, ty, x1 + tw + 6, ty + 15], fill=col)
        d.text((x1 + 3, ty), tag, fill=(0, 0, 0), font=font)
        cx, cy = round(e["center"][0] * scale), round(e["center"][1] * scale)
        listing.append(f"[{i}] {e['type']} \"{e['name']}\" at ({cx},{cy})" + (" PASSWORD FIELD" if e["password"] else ""))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=70)
    raw = buf.getvalue()
    return {"b64": base64.b64encode(raw).decode(), "jpeg": raw, "scale": scale, "size": [W, H],
            "elements": els, "listing": "\n".join(listing), "window": foreground()}


# ---------------------------------------------------------------- act

MOUSE = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}


def _move(x, y, glide=True):
    if glide:
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        for k in range(1, 9):  # short visible glide instead of a teleport
            t = k / 8
            user32.SetCursorPos(int(p.x + (x - p.x) * t), int(p.y + (y - p.y) * t))
            time.sleep(0.012)
    user32.SetCursorPos(int(x), int(y))


def click(x, y, button="left", double=False):
    _move(x, y)
    down, up = MOUSE.get(button, MOUSE["left"])
    for _ in range(2 if double else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.06)


def scroll(x, y, amount: int):
    _move(x, y, glide=False)
    for _ in range(abs(amount)):
        user32.mouse_event(0x0800, 0, 0, 120 if amount > 0 else -120, 0)
        time.sleep(0.03)


def drag(x1, y1, x2, y2):
    _move(x1, y1)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.08)
    for k in range(1, 21):
        user32.SetCursorPos(int(x1 + (x2 - x1) * k / 20), int(y1 + (y2 - y1) * k / 20))
        time.sleep(0.015)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def minimize_jarvis() -> int:
    """Minimise JARVIS's own app window (the --app browser window), never the user's normal browser."""
    import psutil
    n = 0
    for hwnd, title in powers._windows():
        if not title.startswith("JARVIS"):
            continue
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            if "jarvis-window" in " ".join(psutil.Process(pid.value).cmdline()):
                user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                n += 1
        except Exception:
            continue
    return n


def act(a: dict, obs: dict) -> str:
    """Run one action from the model. Image coordinates are mapped back to real screen pixels."""
    kind = a.get("action")
    scale = obs["scale"] or 1
    by_id = {e["id"]: e for e in obs["elements"]}

    def point():
        if a.get("id") is not None:
            e = by_id.get(int(a["id"]))
            if not e:
                raise ValueError(f"no element [{a['id']}] on screen")
            return e["center"], e
        if a.get("x") is not None and a.get("y") is not None:
            x, y = round(float(a["x"]) / scale), round(float(a["y"]) / scale)
            return [x, y], element_at(x, y)
        raise ValueError("needs an element id or x,y")

    if kind in ("click", "double_click", "right_click"):
        (x, y), e = point()
        click(x, y, "right" if kind == "right_click" else "left", double=kind == "double_click")
        return f"{kind.replace('_', ' ')} on {e.get('type', '')} '{e.get('name', '')}' at {x},{y}"
    if kind == "type":
        if a.get("id") is not None or a.get("x") is not None:
            (x, y), e = point()
            if e.get("password"):
                raise PermissionError("that is a password field - the user must type passwords themselves")
            click(x, y)
            time.sleep(0.15)
        if focused_is_password():
            raise PermissionError("the focused field is a password field - the user must type passwords themselves")
        text = str(a.get("text", ""))
        if a.get("clear"):
            powers.press_keys("ctrl+a")
            time.sleep(0.05)
        powers.type_text(text)
        if a.get("enter"):
            time.sleep(0.1)
            powers.press_keys("enter")
        return f"typed {len(text)} chars" + (" + enter" if a.get("enter") else "")
    if kind == "key":
        return powers.press_keys(str(a.get("keys", "")))
    if kind == "scroll":
        if a.get("id") is not None or a.get("x") is not None:
            (x, y), _ = point()
        else:
            sw, sh = screen_size()
            x, y = sw // 2, sh // 2
        amt = int(a.get("amount", 5))
        scroll(x, y, amt if a.get("direction", "down") == "up" else -amt)
        return f"scrolled {a.get('direction', 'down')} {amt}"
    if kind == "drag":
        (x1, y1), _ = point()
        x2, y2 = round(float(a["to_x"]) / scale), round(float(a["to_y"]) / scale)
        drag(x1, y1, x2, y2)
        return f"dragged to {x2},{y2}"
    if kind == "open":
        return powers.open_app(str(a.get("target", "")))
    if kind == "focus":
        return powers.focus_window(str(a.get("target", "")))
    if kind == "wait":
        time.sleep(min(10.0, float(a.get("seconds", 2))))
        return "waited"
    raise ValueError(f"unknown action {kind}")


# ---------------------------------------------------------------- overlay (hidden from screenshots)

class Overlay:
    def __init__(self):
        self.p = None

    def show(self):
        if self.p and self.p.poll() is None:
            return
        flags = 0x08000000  # CREATE_NO_WINDOW
        self.p = subprocess.Popen([sys.executable, str(HERE / "pilot_overlay.py"), str(__import__("os").getpid())],
                                  stdin=subprocess.PIPE, text=True, creationflags=flags)

    def send(self, **msg):
        try:
            if self.p and self.p.poll() is None:
                self.p.stdin.write(json.dumps(msg) + "\n")
                self.p.stdin.flush()
        except Exception:
            pass

    def hide(self):
        self.send(quit=True)
        p, self.p = self.p, None
        if p:
            try:
                p.wait(2)
            except Exception:
                p.kill()


# ---------------------------------------------------------------- recorder ("watch me")

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MOUSEWHEEL = 0x0201, 0x0204, 0x020A
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK


class KBD(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MSLL(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


NAMED_VK = {0x0D: "enter", 0x09: "tab", 0x1B: "esc", 0x08: "backspace", 0x2E: "delete", 0x25: "left", 0x26: "up",
            0x27: "right", 0x28: "down", 0x21: "pageup", 0x22: "pagedown", 0x24: "home", 0x23: "end",
            **{0x6F + i: f"f{i}" for i in range(1, 13)}}


class TakeoverWatch:
    """Detects the user physically grabbing the mouse (injected/synthetic input from JARVIS is ignored)."""

    def __init__(self, threshold: int = 350):
        self.threshold = threshold
        self.tid = None
        self.moved = 0.0
        self.clicked = False
        self.last = None
        self.paused = False

    @property
    def triggered(self) -> bool:
        return self.clicked or self.moved >= self.threshold

    def reset(self):
        self.moved, self.clicked, self.last = 0.0, False, None

    def start(self):
        self.reset()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)
            self.tid = None

    def _run(self):
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()

        def cb(n, w, l):
            if n == 0 and not self.paused:
                m = ctypes.cast(l, ctypes.POINTER(MSLL)).contents
                if not (m.flags & 0x3):  # LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED -> not a real hand
                    if w == 0x0200:  # WM_MOUSEMOVE
                        p = (m.pt.x, m.pt.y)
                        if self.last:
                            self.moved += abs(p[0] - self.last[0]) + abs(p[1] - self.last[1])
                        self.last = p
                    elif w in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
                        self.clicked = True
            return user32.CallNextHookEx(None, n, w, l)

        self._cb = HOOKPROC(cb)
        h = user32.SetWindowsHookExW(WH_MOUSE_LL, self._cb, None, 0)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(h)


class Recorder:
    """Logs clicks (with the UI element under them), typed text and shortcuts until stop()."""

    def __init__(self):
        self.events: list[dict] = []
        self.q: queue.Queue = queue.Queue()
        self.tid = None
        self.on = False
        self.started = 0.0

    def start(self):
        if self.on:
            return
        self.events, self.on, self.started = [], True, time.time()
        threading.Thread(target=self._hooks, daemon=True).start()
        threading.Thread(target=self._worker, daemon=True).start()

    def stop(self) -> list[dict]:
        if self.on and self.tid:
            user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)  # WM_QUIT
        self.on = False
        time.sleep(0.4)
        self._flush_typing()
        return self.events

    # hooks must return fast: they only queue raw facts
    def _hooks(self):
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()

        def mouse_cb(n, w, l):
            if n == 0 and w in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MOUSEWHEEL):
                m = ctypes.cast(l, ctypes.POINTER(MSLL)).contents
                self.q.put(("mouse", w, m.pt.x, m.pt.y, ctypes.c_short(m.mouseData >> 16).value))
            return user32.CallNextHookEx(None, n, w, l)

        def kbd_cb(n, w, l):
            if n == 0 and w in (WM_KEYDOWN, WM_SYSKEYDOWN):
                k = ctypes.cast(l, ctypes.POINTER(KBD)).contents
                if not (k.flags & 0x10):  # ignore injected keys (JARVIS's own typing)
                    st = (ctypes.c_ubyte * 256)()
                    for vk in (0x10, 0x11, 0x12, 0x14):  # shift, ctrl, alt, caps state
                        st[vk] = (user32.GetKeyState(vk) & 0xFF)
                    buf = ctypes.create_unicode_buffer(8)
                    got = user32.ToUnicode(k.vkCode, k.scanCode, st, buf, 8, 4)
                    mods = [m for m, vk in (("ctrl", 0x11), ("alt", 0x12), ("win", 0x5B)) if user32.GetKeyState(vk) & 0x8000]
                    self.q.put(("key", k.vkCode, buf.value[:got] if got > 0 else "", mods))
            return user32.CallNextHookEx(None, n, w, l)

        self._m, self._k = HOOKPROC(mouse_cb), HOOKPROC(kbd_cb)
        hm = user32.SetWindowsHookExW(WH_MOUSE_LL, self._m, None, 0)
        hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._k, None, 0)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(hm)
        user32.UnhookWindowsHookEx(hk)
        self.q.put(None)

    def _flush_typing(self):
        t = getattr(self, "_typing", None)
        if t and t["text"]:
            self.events.append(t)
        self._typing = None

    def _worker(self):
        self._typing = None
        while True:
            item = self.q.get()
            if item is None:
                break
            at = round(time.time() - self.started, 1)
            if item[0] == "mouse":
                _, w, x, y, delta = item
                self._flush_typing()
                if w == WM_MOUSEWHEEL:
                    if self.events and self.events[-1]["kind"] == "scroll":
                        self.events[-1]["amount"] += 1 if delta > 0 else -1
                    else:
                        self.events.append({"kind": "scroll", "amount": 1 if delta > 0 else -1, "at": at})
                    continue
                try:
                    import replay
                    patch = replay.patch_at(x, y)
                except Exception:
                    patch = ""
                el = element_at(x, y)
                prev = self.events[-1] if self.events else None
                if (prev and prev["kind"] == "click" and w != WM_RBUTTONDOWN and at - prev["at"] <= 0.4
                        and abs(prev.get("x", -99) - x) < 6 and abs(prev.get("y", -99) - y) < 6):
                    prev["kind"] = "double_click"
                    continue
                self.events.append({"kind": "right_click" if w == WM_RBUTTONDOWN else "click", "at": at,
                                    "element": f"{el['type']} '{el['name']}'", "window": foreground(),
                                    "x": x, "y": y, "etype": el["type"], "ename": el["name"], "patch": patch})
            else:
                _, vk, ch, mods = item
                if mods and vk not in (0x10, 0x11, 0x12, 0x5B, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
                    self._flush_typing()
                    name = NAMED_VK.get(vk) or (chr(vk).lower() if 0x30 <= vk <= 0x5A else hex(vk))
                    self.events.append({"kind": "shortcut", "keys": "+".join(mods + [name]), "at": at})
                elif vk in NAMED_VK and vk not in (0x08,):
                    self._flush_typing()
                    self.events.append({"kind": "key", "keys": NAMED_VK[vk], "at": at, "window": foreground()})
                elif ch and ch.isprintable() or vk == 0x08:
                    if self._typing is None:
                        secret = focused_is_password()
                        self._typing = {"kind": "type", "text": "", "secret": secret, "at": at, "window": foreground()}
                    if vk == 0x08:
                        self._typing["text"] = self._typing["text"][:-1]
                    elif not self._typing["secret"]:
                        self._typing["text"] += ch
                    else:
                        self._typing["text"] = "{password}"
            if len(self.events) > 400:
                self.events = self.events[-400:]
