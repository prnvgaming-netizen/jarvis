"""The JARVIS dashboard as a desktop window (Windows' built-in WebView2), not a browser tab.

    pythonw app_window.py [/page]      e.g. /mind, /life, /forge

Only one window per page: opening a page that's already open brings it to the front instead.
"""

import socket
import subprocess
import sys
import zlib
from pathlib import Path

import webview

HERE = Path(__file__).parent
PORT = 8000
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
TITLES = {"/": "JARVIS", "/mind": "JARVIS Mind", "/life": "JARVIS Life", "/brain": "JARVIS Brain", "/forge": "JARVIS Forge",
          "/operator": "JARVIS Operator", "/studio": "JARVIS Studio", "/ops": "JARVIS Ops", "/lab": "JARVIS Lab",
          "/hud": "JARVIS HUD", "/timeline": "JARVIS Timeline", "/holo": "JARVIS Holo", "/lens": "JARVIS Lens",
          "/call": "JARVIS Call", "/insights": "JARVIS Insights", "/study": "JARVIS Study", "/crt": "JARVIS CRT Trainer",
          "/swarm": "JARVIS Mission Control", "/scribe": "JARVIS Scribe"}


def main():
    page = sys.argv[1] if len(sys.argv) > 1 else "/"
    title = TITLES.get(page.split("?")[0], "JARVIS")
    lock = socket.socket()
    try:  # one window per page
        lock.bind(("127.0.0.1", 9100 + zlib.crc32(page.encode()) % 800))
    except OSError:
        subprocess.Popen([POWERSHELL, "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                          f"(New-Object -ComObject WScript.Shell).AppActivate('{title}') | Out-Null"],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    url = f"http://127.0.0.1:{PORT}{page}" + ("&" if "?" in page else "?") + "native=1"
    webview.create_window(title, url, width=1440, height=900, min_size=(900, 600), background_color="#050b12", maximized=True)
    webview.start(private_mode=False, storage_path=str(HERE / "data" / "webview"))


if __name__ == "__main__":
    main()
