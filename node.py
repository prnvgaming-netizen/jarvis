"""JARVIS node: lets your main JARVIS control THIS computer over the same Wi-Fi.

Run it on the other laptop (needs only Python 3.9+; Pillow is optional, for screenshots):
    python node.py
It prints this computer's address and a secret token. In JARVIS open Insights > Devices,
add a name, the address and the token. Only someone with the token can control this PC.
Stop it any time with Ctrl+C (or close the window).
"""

import base64
import hmac
import io
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(os.environ.get("JARVIS_NODE_PORT", "8765"))
CONF = Path.home() / ".jarvis_node.json"
WIN = sys.platform == "win32"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PS_EXE = shutil.which("powershell") or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                                   "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def token() -> str:
    try:
        return json.loads(CONF.read_text())["token"]
    except Exception:
        t = secrets.token_urlsafe(18)
        CONF.write_text(json.dumps({"token": t}))
        return t


TOKEN = token()


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def ps(cmd: str, timeout=60) -> str:
    if WIN:
        args = [PS_EXE, "-NoProfile", "-NonInteractive", "-Command", cmd]
    else:
        args = ["bash", "-lc", cmd]
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    return ((r.stdout or "") + (("\n" + r.stderr) if r.stderr.strip() else "")).strip()[-6000:]


def info() -> dict:
    d = {"host": socket.gethostname(), "os": f"{platform.system()} {platform.release()}", "user": os.getlogin()}
    try:
        import psutil
        d.update(cpu=psutil.cpu_percent(interval=0.3), ram=psutil.virtual_memory().percent)
        b = psutil.sensors_battery()
        if b:
            d.update(battery=round(b.percent), plugged=b.power_plugged)
    except ImportError:
        pass
    return d


def screen() -> dict:
    try:
        from PIL import ImageGrab
    except ImportError:
        return {"error": "Install Pillow on this computer for screenshots: pip install pillow"}
    img = ImageGrab.grab(all_screens=True).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return {"jpeg_b64": base64.b64encode(buf.getvalue()).decode()}


def say(text: str) -> str:
    if WIN:
        t = text.replace("'", "''")
        subprocess.Popen([PS_EXE, "-NoProfile", "-Command",
                          f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{t}')"],
                         creationflags=NO_WINDOW)
    else:
        subprocess.Popen(["say" if sys.platform == "darwin" else "spd-say", text])
    return "Speaking."


def notify(text: str) -> str:
    if WIN:
        t = text.replace("'", "''")
        subprocess.Popen([PS_EXE, "-NoProfile", "-Command",
                          "Add-Type -AssemblyName PresentationFramework; "
                          f"[System.Windows.MessageBox]::Show('{t}','JARVIS')"], creationflags=NO_WINDOW)
        return "Shown."
    return say(text)


def open_target(target: str) -> str:
    t = target.strip()
    if t.startswith(("http://", "https://")) or "." in t and " " not in t and not Path(t).exists():
        webbrowser.open(t if "://" in t else "https://" + t)
        return f"Opened {t}."
    if WIN:
        subprocess.Popen([PS_EXE, "-NoProfile", "-Command", f"Start-Process '{t.replace(chr(39), chr(39) * 2)}'"],
                         creationflags=NO_WINDOW)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", t])
    return f"Opened {t}."


def lock() -> str:
    if WIN:
        import ctypes
        ctypes.windll.user32.LockWorkStation()
        return "Locked."
    return ps("loginctl lock-session || pmset displaysleepnow")


def media(action: str) -> str:
    if not WIN:
        return "Media keys only on Windows."
    import ctypes
    vk = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}.get(action)
    if not vk:
        return "action: play_pause, next, previous, volume_up, volume_down, mute"
    for _ in range(5 if action.startswith("volume") else 1):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    return f"Pressed {action}."


ACTIONS = {
    "run": lambda p: {"output": ps(p["command"], int(p.get("timeout") or 60))},
    "open": lambda p: {"result": open_target(p["target"])},
    "say": lambda p: {"result": say(p["text"])},
    "notify": lambda p: {"result": notify(p["text"])},
    "lock": lambda p: {"result": lock()},
    "media": lambda p: {"result": media(p["action"])},
}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self) -> bool:
        if hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return True
        time.sleep(1)  # slow down guessing
        self._send(401, {"error": "bad token"})
        return False

    def do_GET(self):
        if not self._authed():
            return
        if self.path == "/info":
            return self._send(200, info())
        if self.path == "/screen":
            return self._send(200, screen())
        self._send(404, {"error": "unknown"})

    def do_POST(self):
        if not self._authed():
            return
        name = self.path.strip("/")
        if name not in ACTIONS:
            return self._send(404, {"error": "unknown action"})
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            print(time.strftime("%H:%M:%S"), "JARVIS:", name, json.dumps(payload)[:120])
            self._send(200, ACTIONS[name](payload))
        except Exception as e:
            self._send(500, {"error": str(e)[:300]})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print("=" * 56)
    print(" JARVIS node is running on", socket.gethostname())
    print(f" Address : {lan_ip()}:{PORT}")
    print(f" Token   : {TOKEN}")
    print(" Add these in JARVIS > Insights > Devices. Ctrl+C to stop.")
    print("=" * 56)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
