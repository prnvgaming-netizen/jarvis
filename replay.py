"""Instant replay of a skill the user taught by demonstration ("watch me").

The Operator (AI looking at screenshots) is smart but slow: ~5-10 s per step. Most taught skills are the same clicks
every time, so this replays the recording directly and only asks the AI for help when the screen has changed too much:

  click   -> find the SAME UI element again (Windows UI Automation: same type + name, nearest to where it was),
             else the picture that was under the mouse (template match), else the same spot if the same window is open
  type    -> types the text again ({inputs} swapped in: "Mom" -> "Dad")
  keys    -> presses the same keys / shortcuts
  scroll  -> scrolls the same amount

replay() returns (done_steps, error): error is "" when every step ran.
"""

import base64
import time

import numpy as np

import pilot
import powers


def patch_at(x: int, y: int, r: int = 36) -> str:
    """A small picture of the screen around (x, y), as base64 PNG (kept with the recording)."""
    try:
        import cv2
        import mss
        with mss.MSS() as g:
            img = np.array(g.grab({"left": max(0, x - r), "top": max(0, y - r), "width": 2 * r, "height": 2 * r}))[:, :, :3]
        ok, png = cv2.imencode(".png", img)
        return base64.b64encode(png.tobytes()).decode() if ok else ""
    except Exception:
        return ""


def _find_patch(b64: str, near: tuple[int, int]) -> tuple[int, int] | None:
    try:
        import cv2
        import mss
        pat = cv2.imdecode(np.frombuffer(base64.b64decode(b64), np.uint8), cv2.IMREAD_COLOR)
        with mss.MSS() as g:
            mon = g.monitors[1]
            scr = np.ascontiguousarray(np.array(g.grab(mon))[:, :, :3])
        res = cv2.matchTemplate(scr, pat, cv2.TM_CCOEFF_NORMED)
        _, best, _, loc = cv2.minMaxLoc(res)
        if best < 0.86:
            return None
        h, w = pat.shape[:2]
        return mon["left"] + loc[0] + w // 2, mon["top"] + loc[1] + h // 2
    except Exception:
        return None


def _app_part(title: str) -> str:
    """'Chat | Mom - WhatsApp' -> 'WhatsApp': the stable part of a window title."""
    for sep in (" - ", " — ", " | "):
        if sep in title:
            return title.rsplit(sep, 1)[-1].strip()
    return title.strip()


def _same_app(a: str, b: str) -> bool:
    return bool(a and b) and _app_part(a).lower() == _app_part(b).lower()


def _locate(ev: dict, wait: float) -> tuple[int, int] | None:
    want_type, want_name = ev.get("etype", ""), (ev.get("ename") or "").strip()
    x0, y0 = ev.get("x", 0), ev.get("y", 0)
    end = time.time() + wait
    while True:
        if want_name:
            hits = [e for e in pilot.elements(220) if e["name"].strip() == want_name
                    and (not want_type or e["type"] == want_type)]
            if not hits:
                low = want_name.lower()
                hits = [e for e in pilot.elements(220) if e["name"].strip().lower() == low]
            if hits:
                def dist(e):
                    b = e["box"]
                    return abs((b[0] + b[2]) / 2 - x0) + abs((b[1] + b[3]) / 2 - y0)
                b = min(hits, key=dist)["box"]
                return (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
        if ev.get("patch"):
            p = _find_patch(ev["patch"], (x0, y0))
            if p:
                return p
        if time.time() >= end:
            break
        time.sleep(0.4)
    # last resort: the same spot, if we are in the same app and the thing there looks the same
    if _same_app(pilot.foreground(), ev.get("window", "")):
        here = pilot.element_at(x0, y0)
        if not want_name or here["name"].strip() == want_name:
            return x0, y0
    return None


def _bring(window: str):
    if not window or _same_app(pilot.foreground(), window):
        return
    try:
        powers.focus_window(_app_part(window))
    except Exception:
        pass
    time.sleep(0.35)


def describe(ev: dict) -> str:
    k = ev["kind"]
    if k in ("click", "right_click", "double_click"):
        return f"{k.replace('_', ' ')} '{ev.get('ename') or ev.get('element', '')}'"
    if k == "type":
        return f"type \"{ev.get('text', '')[:40]}\""
    if k == "scroll":
        return f"scroll {'up' if ev.get('amount', 0) > 0 else 'down'}"
    return f"press {ev.get('keys', '')}"


def replay(events: list[dict], inputs: dict, input_values: dict, should_stop, on_step, speed: float = 1.0):
    """Replay the recording. inputs = {name: new value}; input_values = {name: value typed in the recording}."""
    swaps = [(str(input_values[k]), str(v)) for k, v in inputs.items() if input_values.get(k)]
    prev_at = None
    for i, ev in enumerate(events):
        if should_stop():
            return i, "stopped"
        # keep the user's rhythm (apps need time to open), but never wait long
        gap = (ev.get("at", 0) - prev_at) if prev_at is not None else 0
        prev_at = ev.get("at", 0)
        time.sleep(max(0.15, min(gap, 1.6) / speed))
        on_step(i, describe(ev))
        k = ev["kind"]
        if k in ("click", "right_click", "double_click"):
            if "x" not in ev:  # recorded before instant replay existed
                return i, "old recording"
            _bring(ev.get("window", ""))
            pt = _locate(ev, wait=6 if gap > 1 else 3.5)
            if not pt:
                return i, f"couldn't find '{ev.get('ename') or 'the thing you clicked'}' on screen"
            pilot.click(pt[0], pt[1], "right" if k == "right_click" else "left", double=k == "double_click")
        elif k == "type":
            if ev.get("secret"):
                return i, "this step needs your password; type it yourself"
            text = ev.get("text", "")
            for old, new in swaps:
                if old and old in text:
                    text = text.replace(old, new)
            if pilot.focused_is_password():
                return i, "a password box is focused; I never type passwords"
            powers.type_text(text)
        elif k in ("key", "shortcut"):
            powers.press_keys(ev.get("keys", ""))
        elif k == "scroll":
            x, y = pilot.cursor()
            pilot.scroll(x, y, int(ev.get("amount", 0)) * 3)
    return len(events), ""
