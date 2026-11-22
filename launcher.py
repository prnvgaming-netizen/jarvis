"""Always-on JARVIS.

Starts the JARVIS server (the brain) in the background and lives on the desktop:
a floating orb above the taskbar, a tray icon, and its own voice (voice.py) -
"Hey Jarvis", then just talk; Whisper on the GPU hears you and JARVIS answers
out loud. The dashboard opens as a desktop window (app_window.py), not a browser.
If the native voice can't start, it falls back to the old Chrome app window.

Run it without a console window:   .venv\\Scripts\\pythonw.exe launcher.py
Run it with logs in the console:    .venv\\Scripts\\python.exe launcher.py
"""

import json
import re
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
PORT = int(os.environ.get("JARVIS_PORT", "8000"))
URL = f"http://127.0.0.1:{PORT}"  # not "localhost": Windows tries IPv6 first and each call costs ~2 s
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Full path, so it works even when PowerShell isn't on PATH (e.g. started at login).
POWERSHELL = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe")
LOG = DATA / "launcher.log"


def log(msg: str):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass  # pythonw has no console
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


DEBUG_LOG = DATA / "wake_debug.log"


def debug(msg: str):
    """Mic level and everything the wake listener heard - for "it doesn't hear me" problems."""
    try:
        if DEBUG_LOG.exists() and DEBUG_LOG.stat().st_size > 500_000:
            DEBUG_LOG.replace(DEBUG_LOG.with_suffix(".old.log"))
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%H:%M:%S}  {msg}\n")
    except OSError:
        pass


def single_instance() -> socket.socket | None:
    """Hold a local port as a lock so only one launcher runs at a time."""
    s = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: never share the lock port
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", PORT + 799))
        return s
    except OSError:
        return None


def server_up() -> bool:
    try:
        urllib.request.urlopen(f"{URL}/api/status", timeout=6)
        return True
    except Exception:
        return False


def start_server() -> subprocess.Popen:
    env = {**os.environ, "JARVIS_NO_BROWSER": "1", "PYTHONIOENCODING": "utf-8"}
    out = open(DATA / "server.log", "a", encoding="utf-8")
    # Run the server with console-mode python.exe inside a *hidden* console. Under
    # pythonw.exe (no console) every program the server starts - each Claude
    # session, PowerShell command... - pops up its own console window.
    py = Path(sys.executable).with_name("python.exe")
    return subprocess.Popen([str(py if py.exists() else sys.executable), str(HERE / "server.py")], cwd=HERE, env=env,
                            stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)


def chosen_mic() -> str:
    """Microphone picked with mic_check.bat (data/mic.json); "" = Windows default."""
    try:
        return json.loads((DATA / "mic.json").read_text(encoding="utf-8")).get("mic") or ""
    except (FileNotFoundError, json.JSONDecodeError):
        return ""


class MicPump:
    """Captures the microphone with WASAPI and streams 16 kHz mono PCM into the
    wake listener. (On some laptops the old default-device path the Windows
    recognizer uses on its own only ever delivers silence.)"""

    def __init__(self, proc: subprocess.Popen, want: str):
        import numpy as np
        import sounddevice as sd
        self.np, self.proc, self.peak = np, proc, 0.0
        apis = sd.query_hostapis()
        wasapi = next(i for i, a in enumerate(apis) if a["name"] == "Windows WASAPI")
        inputs = [(i, d) for i, d in enumerate(sd.query_devices()) if d["hostapi"] == wasapi and d["max_input_channels"] > 0]
        match = [i for i, d in inputs if want and want.lower() in d["name"].lower()]
        self.device = match[0] if match else apis[wasapi]["default_input_device"]
        self.name = sd.query_devices(self.device)["name"]
        self.stream = sd.InputStream(device=self.device, samplerate=16000, channels=1, dtype="int16", blocksize=1600,
                                     extra_settings=sd.WasapiSettings(auto_convert=True), callback=self._audio)
        self.stream.start()

    def _audio(self, data, frames, t, status):
        self.peak = max(self.peak, float(self.np.sqrt(self.np.mean(data.astype(self.np.float32) ** 2))))
        try:
            self.proc.stdin.write(data.tobytes())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass  # listener is restarting

    def take_peak(self) -> float:
        p, self.peak = self.peak, 0.0
        return p

    def close(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


MODELS = HERE / "models"
WAKE_THRESHOLD = 0.3  # "Hey Jarvis" scores ~0.7-1.0, "Hello Jarvis" ~0.3-0.4, normal speech < 0.1


class WakeWordListener:
    """openWakeWord's "hey jarvis" model on the chosen microphone - offline, works
    with Indian-accented speech (the Windows recognizer heard gibberish)."""

    def __init__(self, want_mic: str, on_wake):
        import queue
        import numpy as np
        import sounddevice as sd
        from openwakeword.model import Model

        self.np, self.on_wake = np, on_wake
        self.tap = None  # the native voice listens to the same microphone frames
        self.on_clap = None  # double clap -> wake (set by main)
        self.clap = {"noise": 300.0, "last": 0.0, "hold": 0}
        self.model = Model(wakeword_models=[str(MODELS / "hey_jarvis_v0.1.onnx")], inference_framework="onnx",
                           melspec_model_path=str(MODELS / "melspectrogram.onnx"),
                           embedding_model_path=str(MODELS / "embedding_model.onnx"))
        self.frames: queue.Queue = queue.Queue(maxsize=200)
        self.peak = self.best = 0.0
        self.alive = True
        apis = sd.query_hostapis()
        wasapi = next(i for i, a in enumerate(apis) if a["name"] == "Windows WASAPI")
        inputs = [(i, d) for i, d in enumerate(sd.query_devices()) if d["hostapi"] == wasapi and d["max_input_channels"] > 0]
        match = [i for i, d in inputs if want_mic and want_mic.lower() in d["name"].lower()]
        device = match[0] if match else apis[wasapi]["default_input_device"]
        self.name = sd.query_devices(device)["name"]
        # 16 kHz mono in 80 ms frames - exactly what the model expects
        self.stream = sd.InputStream(device=device, samplerate=16000, channels=1, dtype="int16", blocksize=1280,
                                     extra_settings=sd.WasapiSettings(auto_convert=True), callback=self._audio)
        self.stream.start()
        threading.Thread(target=self._detect, daemon=True).start()

    def _audio(self, data, frames, t, status):
        try:
            self.frames.put_nowait(data[:, 0].copy())
        except Exception:
            pass  # detector fell behind for a moment: drop a frame rather than lag

    def _detect(self):
        last = 0.0
        while self.alive:
            frame = self.frames.get()
            if self.tap:
                try:
                    self.tap(frame)
                except Exception:
                    pass
            self.peak = max(self.peak, float(self.np.sqrt(self.np.mean(frame.astype(self.np.float32) ** 2))))
            if self.on_clap:
                try:
                    self._clap(frame)
                except Exception:
                    pass
            score = float(self.model.predict(frame)["hey_jarvis_v0.1"])
            self.best = max(self.best, score)
            if score >= WAKE_THRESHOLD and time.time() - last > 3:
                last = time.time()
                self.model.reset()
                self.on_wake(score)

    def _clap(self, frame):
        """Two sharp claps 0.2-1.0 s apart. A clap is a very short, loud spike: its peak towers over the frame's
        average (speech and music have a low peak-to-average ratio) and over the room's background noise."""
        np, c = self.np, self.clap
        a = np.abs(frame.astype(np.float32))
        peak, rms = float(a.max()), float(np.sqrt(np.mean(a ** 2)))
        if c["hold"] > 0:  # let the clap's echo die away
            c["hold"] -= 1
            return
        if peak > 2500 and time.time() - c.get("logged", 0) > 0.15:  # loud sounds, for tuning the clap detector
            c["logged"] = time.time()
            debug(f"loud: peak {peak:.0f} rms {rms:.0f} noise {c['noise']:.0f} peak/rms {peak / max(rms, 1):.1f}")
        sharp = peak > 9000 and peak > 10 * max(c["noise"], 60) and peak > 5.5 * rms
        if not sharp:
            c["noise"] = 0.97 * c["noise"] + 0.03 * min(rms, 4000)
            return
        now = time.time()
        gap = now - c["last"]
        c["hold"] = 2
        if 0.2 <= gap <= 1.0:
            c["last"] = 0.0
            self.on_clap()
        else:
            c["last"] = now

    def take_stats(self) -> tuple[float, float]:
        p, b, self.peak, self.best = self.peak, self.best, 0.0, 0.0
        return p, b

    def close(self):
        self.alive = False
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


class ClapEar:
    """Listens for a double clap on the room microphone (the laptop's built-in mic array), separately from the
    voice microphone - a headset mic is made to ignore room sounds, so claps never reach it."""

    def __init__(self, voice_mic_name: str, on_clap):
        import numpy as np
        import sounddevice as sd
        self.np, self.on_clap = np, on_clap
        self.clap = {"noise": 300.0, "last": 0.0, "hold": 0}
        apis = sd.query_hostapis()
        wasapi = next(i for i, a in enumerate(apis) if a["name"] == "Windows WASAPI")
        inputs = [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                  if d["hostapi"] == wasapi and d["max_input_channels"] > 0]
        room = [i for i, n in inputs if re.search(r"(?i)array|internal|built-?in|realtek|intel", n) and n != voice_mic_name]
        if not room:
            raise RuntimeError("no separate room microphone")
        self.name = sd.query_devices(room[0])["name"]
        self.stream = sd.InputStream(device=room[0], samplerate=16000, channels=1, dtype="int16", blocksize=1280,
                                     extra_settings=sd.WasapiSettings(auto_convert=True), callback=self._audio)
        self.stream.start()

    def _audio(self, data, frames, t, status):
        try:
            WakeWordListener._clap(self, data[:, 0])
        except Exception:
            pass

    def close(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


def start_listener() -> tuple[subprocess.Popen, MicPump | None]:
    args = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", str(HERE / "wake_listener.ps1")]
    proc = subprocess.Popen(args + ["-Stdin"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    try:
        pump = MicPump(proc, chosen_mic())
        log(f"Microphone: {pump.name}")
        return proc, pump
    except Exception as exc:  # no sounddevice / no WASAPI mic: let Windows pick the device
        log(f"Couldn't open the microphone directly ({exc}); using the Windows default instead.")
        proc.kill()
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        return proc, None


def browser() -> str | None:
    for p in (Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
              Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
              Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
              Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"):
        if p.is_file():
            return str(p)
    return shutil.which("chrome") or shutil.which("msedge")


def open_app(page: str = "/"):
    """The dashboard (or any page) as a desktop window."""
    pyw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else sys.executable), str(HERE / "app_window.py"), page], cwd=HERE,
                     creationflags=NO_WINDOW)


def open_window():
    try:
        import webview  # noqa: F401  (pywebview available: use the desktop window)
        open_app("/")
        return
    except ImportError:
        pass
    exe = browser()
    if not exe:
        log("No Chrome or Edge found; opening the default browser instead.")
        os.startfile(f"{URL}/?wake=1")
        return
    # Own profile, so the app window remembers mic permission and is allowed to
    # speak without a click first (autoplay flag only applies to this profile).
    subprocess.Popen([exe, f"--user-data-dir={DATA / 'jarvis-window'}", f"--app={URL}/?wake=1",
                      "--autoplay-policy=no-user-gesture-required", "--no-first-run",
                      "--no-default-browser-check", "--window-size=1440,900"], creationflags=NO_WINDOW)


def focus_window():
    subprocess.Popen([POWERSHELL, "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                      "(New-Object -ComObject WScript.Shell).AppActivate('JARVIS Command Center') | Out-Null"],
                     creationflags=NO_WINDOW)


def on_wake():
    try:
        req = urllib.request.Request(f"{URL}/api/wake", method="POST")
        connected = json.load(urllib.request.urlopen(req, timeout=3)).get("connected")
    except Exception as exc:
        log(f"Wake request failed: {exc}")
        connected = False
    if connected:
        focus_window()
    else:
        open_window()


TRAY_STATE = {"muted": False, "mic": "", "icon": None}


def _mic_image(color: str, slash: bool = False):
    """A round microphone badge for the system tray, drawn big then scaled down for crisp edges."""
    from PIL import Image, ImageDraw
    s = 256
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([8, 8, s - 8, s - 8], fill="#03141f", outline=color, width=16)
    d.rounded_rectangle([98, 46, 158, 150], radius=30, fill=color)       # capsule
    d.arc([70, 90, 186, 182], start=0, end=180, fill=color, width=14)    # cradle
    d.line([128, 182, 128, 212], fill=color, width=14)                   # stand
    d.line([96, 212, 160, 212], fill=color, width=14)
    if slash:
        d.line([60, 60, 196, 196], fill="#ff5d73", width=20)
    return img.resize((64, 64), Image.LANCZOS)


def start_tray(talk, quit_all):
    """Microphone icon in the taskbar tray: click to talk, right-click to mute 'Hey Jarvis' or open pages."""
    try:
        import pystray
    except ImportError:
        log("pystray not installed; no tray icon.")
        return

    def tip():
        return ("JARVIS - wake word muted (click to talk)" if TRAY_STATE["muted"]
                else "JARVIS - say \"Hey Jarvis\" or click to talk")[:127]

    def refresh(icon):
        icon.icon = _mic_image("#7f9bb3" if TRAY_STATE["muted"] else "#00d8f0", slash=TRAY_STATE["muted"])
        icon.title = tip()

    def toggle_mute(icon, item):
        TRAY_STATE["muted"] = not TRAY_STATE["muted"]
        log("Wake word " + ("muted" if TRAY_STATE["muted"] else "listening") + " (tray).")
        refresh(icon)

    def page(path):
        return lambda icon, item: open_app(path)

    menu = pystray.Menu(
        pystray.MenuItem("Talk to JARVIS", lambda icon, item: threading.Thread(target=talk, daemon=True).start(), default=True),
        pystray.MenuItem("Listen for \"Hey Jarvis\"", toggle_mute, checked=lambda item: not TRAY_STATE["muted"]),
        pystray.MenuItem("Clap twice to wake", lambda icon, item: TRAY_STATE.update(clap=not TRAY_STATE.get("clap", True)),
                         checked=lambda item: TRAY_STATE.get("clap", True)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Command Center", page("/")),
        pystray.MenuItem("Mind", page("/mind")),
        pystray.MenuItem("Pair my phone", page("/pair")),
        pystray.MenuItem("Operator", page("/operator")),
        pystray.MenuItem("Life", page("/life")),
        pystray.MenuItem("Brain", page("/brain")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Pick microphone...", lambda icon, item: subprocess.Popen(
            ["cmd", "/c", "start", "", str(HERE / "mic_check.bat")], cwd=HERE, creationflags=NO_WINDOW)),
        pystray.MenuItem("Quit JARVIS", lambda icon, item: quit_all(icon)),
    )
    icon = pystray.Icon("JARVIS", _mic_image("#00d8f0"), tip(), menu)
    TRAY_STATE["icon"] = icon
    icon.run_detached()
    log("Tray microphone ready.")


def tray_flash():
    """Light the tray mic up for a moment when JARVIS is woken."""
    icon = TRAY_STATE["icon"]
    if not icon:
        return

    def run():
        try:
            icon.icon = _mic_image("#3ddc97")
            time.sleep(2.5)
            icon.icon = _mic_image("#7f9bb3" if TRAY_STATE["muted"] else "#00d8f0", slash=TRAY_STATE["muted"])
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


def main():
    lock = single_instance()
    if not lock:
        log("JARVIS launcher is already running.")
        return
    log("JARVIS launcher starting.")

    server = None if server_up() else start_server()
    up = False
    for _ in range(60):
        if server_up():
            up = True
            break
        time.sleep(1)
    log("Server is up." if up else "Server did not come up yet; see data/server.log.")

    state = {"server": server, "last_wake": 0.0, "started": time.time()}

    def watchdog():
        """Restart the server if it dies, instead of waiting for the next wake word."""
        misses = 0
        while True:
            time.sleep(20)
            if server_up():
                misses = 0
                continue
            proc = state["server"]
            if proc is not None and proc.poll() is None and time.time() - state["started"] < 90:
                continue  # still starting up
            misses += 1
            if misses >= 3:  # not answering for about a minute (a busy moment is not a crash)
                if proc is not None and proc.poll() is None:
                    log("Server is not answering; restarting it.")
                    proc.kill()
                else:
                    log("Server had stopped; restarting it (watchdog).")
                state["server"], state["started"], misses = start_server(), time.time(), 0

    threading.Thread(target=watchdog, daemon=True, name="watchdog").start()

    def quit_all(icon):
        log("Quit from the tray.")
        try:
            icon.stop()
        except Exception:
            pass
        proc = state["server"]
        if proc is not None and proc.poll() is None:
            proc.terminate()
        else:  # server was started by someone else (e.g. an earlier launcher): stop it by its command line
            try:
                import psutil
                for p in psutil.process_iter(["cmdline"]):
                    if any(str(c).endswith("server.py") for c in (p.info["cmdline"] or [])):
                        p.terminate()
            except Exception:
                pass
        os._exit(0)

    voice = {"assistant": None, "ww": None}

    def talk():
        tray_flash()
        if voice["assistant"]:
            voice["assistant"].wake("tray")
        else:
            on_wake()

    start_tray(talk, quit_all)

    def start_voice():
        """JARVIS's own ears and voice (Whisper + the server's voice) and the desktop orb."""
        try:
            import voice as voice_mod
            menu = {"Talk to JARVIS": talk, "Open JARVIS": lambda: open_app("/"), "Mind": lambda: open_app("/mind"),
                    "Life": lambda: open_app("/life")}  # Quit lives in the tray menu only, away from stray clicks
            voice["assistant"] = voice_mod.Assistant(URL, log, menu)
            if voice["ww"]:
                voice["ww"].tap = voice["assistant"].ears.feed
        except Exception as exc:
            log(f"Native voice couldn't start ({exc}); using the browser window for voice.")

    threading.Thread(target=start_voice, daemon=True, name="voice-start").start()

    def handle_wake(what: str):
        debug(what)
        if TRAY_STATE["muted"]:
            return
        if time.time() - state["last_wake"] < 4:
            return  # one phrase can be recognised twice
        state["last_wake"] = time.time()
        log(f"Heard: {what}")
        tray_flash()
        if state["server"] is not None and state["server"].poll() is not None:
            log("Server had stopped; restarting it.")
            state["server"], state["started"] = start_server(), time.time()
            time.sleep(5)
        if voice["assistant"]:
            threading.Thread(target=voice["assistant"].wake, daemon=True).start()
        else:
            on_wake()

    # Preferred: openWakeWord ("Hey Jarvis"), with the old Windows recognizer as a fallback.
    if (MODELS / "hey_jarvis_v0.1.onnx").exists():
        while True:
            try:
                mic_now = chosen_mic()
                ww = WakeWordListener(mic_now, lambda s: handle_wake(f"WAKE {s:.2f} (openWakeWord)"))
            except Exception as exc:
                log(f"openWakeWord couldn't start ({exc}); using the Windows recognizer instead.")
                break
            voice["ww"] = ww
            if voice["assistant"]:
                ww.tap = voice["assistant"].ears.feed

            def clapped():
                a = voice["assistant"]
                if not TRAY_STATE.get("clap", True) or (a and (a.mouth.busy or a.ears.recording or getattr(a, "call", None))):
                    return  # JARVIS's own voice or a phone call mustn't wake it
                handle_wake("CLAP (double clap)")

            ww.on_clap = clapped
            if not voice.get("clap_ear"):
                try:  # claps are heard best by the room mic, not a headset
                    voice["clap_ear"] = ClapEar(ww.name, clapped)
                    log(f"Clap detection on: {voice['clap_ear'].name}")
                except Exception as exc:
                    log(f"Clap detection uses the voice mic ({exc}).")
            log(f"Microphone: {ww.name}")
            log("Listening for \"Hey Jarvis\" / \"Hello Jarvis\" (openWakeWord).")
            ticks = 0
            while ww.stream.active and chosen_mic() == mic_now:
                time.sleep(5)
                ticks += 1
                if ticks % 6 == 0:  # every 30 s: how loud the mic was and the best wake score
                    peak, best = ww.take_stats()
                    debug(f"mic level ({ww.name[:30]}): {peak:.0f}  best wake score: {best:.2f} (wakes at {WAKE_THRESHOLD})")
            ww.close()
            log("Microphone changed or stopped; restarting the listener.")
            time.sleep(2)

    while True:
        listener, pump = start_listener()
        mic_now = chosen_mic()

        def watch(listener=listener, pump=pump, mic_now=mic_now):
            # log the mic level now and then, and restart if a different mic is chosen
            while listener.poll() is None:
                time.sleep(5)
                if pump and int(time.time()) % 30 < 5:
                    debug(f"mic level ({pump.name[:30]}): {pump.take_peak():.0f}  (silence <50, speech 300+)")
                if chosen_mic() != mic_now:
                    log("Microphone changed; restarting the listener.")
                    listener.kill()
        threading.Thread(target=watch, daemon=True).start()

        for raw in listener.stdout:  # blocks until the listener prints something
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("DBG"):
                debug(line[4:])
            elif line == "READY":
                log("Listening for \"Hello Jarvis\".")
            elif line.startswith("WAKE"):
                handle_wake(line)
            elif line:
                log(f"listener: {line}")
        if pump:
            pump.close()
        log("Listener stopped; restarting in 3 seconds.")
        time.sleep(3)


if __name__ == "__main__":
    main()
