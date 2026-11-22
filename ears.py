"""JARVIS Universal Ears: live subtitles / live translation for anything the PC is playing.

Listens to the speakers (WASAPI loopback - YouTube, lectures, movies, calls), runs Whisper on the GPU, shows the words in
a click-through bar at the bottom of the screen and keeps a transcript in data/ears/ so JARVIS can answer
"what did that video say?" later.

    pythonw ears.py --mode subtitles|translate [--parent PID] [--no-overlay]

subtitles = words in the language spoken; translate = any language -> English.
"""

import argparse
import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
DATA = HERE / "data" / "ears"
MODELS = HERE / "models" / "whisper"
STATUS = DATA / "status.json"
RATE = 16000

# Whisper's favourite inventions on silence / music: never show or keep these on their own
JUNK = re.compile(r"^\W*(thank you|thanks for watching|please subscribe|subscribe|you|bye|music|applause|\.+|"
                  r"thank you for watching|i'?ll see you (?:next time|in the next video))\W*$", re.I)


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def write_status(**kw):
    try:
        STATUS.write_text(json.dumps({"time": time.time(), **kw}), encoding="utf-8")
    except OSError:
        pass


def foreground_title() -> str:
    try:
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, buf, n + 1)
        return buf.value[:120]
    except Exception:
        return ""


def parent_alive(pid: int) -> bool:
    if not pid:
        return True
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return True


# ------------------------------------------------------------------ model

def cuda_dirs():
    import site
    for sp in site.getsitepackages():
        for sub in ("nvidia/cu13/bin/x86_64", "nvidia/cu13/bin", "nvidia/cudnn/bin", "nvidia/cublas/bin"):
            d = Path(sp) / sub
            if d.is_dir():
                try:
                    os.add_dll_directory(str(d))
                    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                except OSError:
                    pass


def load_model(mode: str):
    from faster_whisper import WhisperModel
    multi = any((MODELS / "models--Systran--faster-whisper-small" / "snapshots").glob("*/model.bin"))
    name = "small" if multi else "small.en"
    if mode == "translate" and not multi:
        log("Multilingual model missing: translation falls back to English-only subtitles.")
    for dev, ct in (("cuda", "float16"), ("cpu", "int8")):
        try:
            m = WhisperModel(name, device=dev, compute_type=ct, download_root=str(MODELS))
            log(f"Whisper {name} on {dev}")
            return m, multi, dev
        except Exception as exc:
            log(f"Couldn't load on {dev}: {exc}")
    raise SystemExit("No Whisper model could be loaded.")


# ------------------------------------------------------------------ audio (what the speakers play)

class Loopback:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.alive = True

    def run(self):
        import pyaudiowpatch as pa
        p = pa.PyAudio()
        dev = p.get_default_wasapi_loopback()
        rate, ch = int(dev["defaultSampleRate"]), dev["maxInputChannels"]
        log(f"Listening to: {dev['name']} ({rate} Hz, {ch} ch)")
        s = p.open(format=pa.paFloat32, channels=ch, rate=rate, input=True, input_device_index=dev["index"],
                   frames_per_buffer=rate // 10)
        while self.alive:
            try:
                raw = s.read(rate // 10, exception_on_overflow=False)
            except OSError:
                time.sleep(0.1)
                continue
            a = np.frombuffer(raw, dtype=np.float32).reshape(-1, ch).mean(axis=1)
            n = int(len(a) * RATE / rate)
            if n:
                self.q.put(np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32))
        s.close()
        p.terminate()


# ------------------------------------------------------------------ overlay (click-through, invisible to screenshots)

class Overlay:
    def __init__(self, mode: str):
        self.mode = mode
        self.text = ""
        self.at = 0.0
        self.q: queue.Queue = queue.Queue()

    def say(self, text: str):
        self.q.put(text)

    def run(self):
        import tkinter as tk
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.86)
        root.configure(bg="#05080c")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = int(sw * 0.62)
        tag = "LIVE TRANSLATION" if self.mode == "translate" else "LIVE SUBTITLES"
        head = tk.Label(root, text="● JARVIS " + tag, fg="#3fd8ff", bg="#05080c", font=("Segoe UI", 9, "bold"))
        head.pack(anchor="w", padx=16, pady=(8, 0))
        body = tk.Label(root, text="", fg="#ffffff", bg="#05080c", font=("Segoe UI", 19), wraplength=w - 40,
                        justify="center")
        body.pack(padx=16, pady=(2, 12), fill="x")
        root.geometry(f"{w}x110+{(sw - w) // 2}+{sh - 210}")
        root.update_idletasks()
        u = ctypes.windll.user32
        hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
        u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000 | 0x8)
        u.SetWindowDisplayAffinity(hwnd, 0x11)  # never appears in screenshots / screen shares
        hidden = [False]

        def tick():
            try:
                while True:
                    t = self.q.get_nowait()
                    if t is None:
                        root.destroy()
                        return
                    body.configure(text=t)
                    self.at = time.time()
                    if hidden[0]:
                        root.deiconify()
                        hidden[0] = False
                    root.update_idletasks()
                    h = body.winfo_reqheight() + head.winfo_reqheight() + 26
                    root.geometry(f"{w}x{h}+{(sw - w) // 2}+{sh - h - 100}")
            except queue.Empty:
                pass
            if not hidden[0] and time.time() - self.at > 7:  # quiet for a while: get out of the way
                root.withdraw()
                hidden[0] = True
            root.after(120, tick)

        body.configure(text="Listening to your PC's sound...")
        self.at = time.time()
        root.after(120, tick)
        root.mainloop()


# ------------------------------------------------------------------ main loop

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="subtitles", choices=["subtitles", "translate"])
    ap.add_argument("--parent", type=int, default=0)
    ap.add_argument("--no-overlay", action="store_true")
    args = ap.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    cuda_dirs()
    write_status(state="loading", mode=args.mode)
    model, multi, dev = load_model(args.mode)
    task = "translate" if args.mode == "translate" and multi else "transcribe"

    ear = Loopback()
    threading.Thread(target=ear.run, daemon=True).start()
    ov = None
    if not args.no_overlay:
        ov = Overlay(args.mode)
        threading.Thread(target=ov.run, daemon=True).start()
    write_status(state="on", mode=args.mode, model="small" if multi else "small.en", device=dev, pid=os.getpid())

    buf = np.zeros(0, np.float32)
    lines: list[str] = []
    last_heard = time.time()
    while parent_alive(args.parent):
        try:
            buf = np.concatenate([buf, ear.q.get(timeout=1.0)])
        except queue.Empty:
            pass
        while not ear.q.empty():
            buf = np.concatenate([buf, ear.q.get_nowait()])
        if len(buf) < RATE * 1.2:
            continue
        tail = buf[-int(RATE * 0.5):]
        pause = float(np.sqrt(np.mean(tail ** 2))) < 0.004
        # cut at a natural pause (1.2 s+), or every 4.5 s while someone keeps talking
        if not pause and len(buf) < RATE * 4.5:
            continue
        chunk, buf = buf, buf[-int(RATE * 0.3):] if not pause else np.zeros(0, np.float32)
        if float(np.sqrt(np.mean(chunk ** 2))) < 0.003:
            continue  # silence
        try:
            segs, info = model.transcribe(chunk, task=task, beam_size=1, vad_filter=True,
                                          condition_on_previous_text=False, without_timestamps=True,
                                          language=None if multi else "en")
            text = " ".join(s.text.strip() for s in segs).strip()
        except Exception as exc:
            log("transcribe failed:", exc)
            continue
        if not text or JUNK.match(text):
            continue
        last_heard = time.time()
        lang = getattr(info, "language", "en") if multi else "en"
        lines = (lines + [text])[-2:]
        if ov:
            ov.say("\n".join(lines))
        rec = {"time": datetime.now().isoformat(timespec="seconds"), "text": text, "lang": lang, "task": task,
               "window": foreground_title()}
        with open(DATA / f"{datetime.now():%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        write_status(state="on", mode=args.mode, model="small" if multi else "small.en", device=dev, pid=os.getpid(),
                     last=text[-120:], lang=lang)
    ear.alive = False
    if ov:
        ov.say(None)
    write_status(state="off")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        log("ears crashed:", exc)
        write_status(state="error", error=str(exc)[:200])
        sys.exit(1)
