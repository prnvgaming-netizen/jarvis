"""JARVIS's own voice on the desktop - no browser involved.

"Hey Jarvis" (the launcher's wake-word listener) -> record until you stop talking -> Whisper on the
GPU -> the JARVIS brain (server) -> every sentence spoken the moment it's ready, the next one being
prepared while the current one plays. A small orb floats above the taskbar and shows what JARVIS is
doing; click it to talk, drag it anywhere, right-click for the menu.
"""

import base64
import io
import json
import os
import queue
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

HERE = Path(__file__).parent
MODELS = HERE / "models"
# Names Whisper should expect (it otherwise hears "Arijit Singh" as "a Rajith, sing").
# Words Whisper should spell right. Add your own names (family, friends, places) in data/hotwords.txt, one
# comma-separated line: it stays on your PC and out of the repo.
HOTWORDS = "JARVIS, Amma, Nanna, Arijit Singh, YouTube, WhatsApp, Bravia, VS Code, Forge, Operator."
try:
    HOTWORDS += " " + (Path(__file__).parent / "data" / "hotwords.txt").read_text(encoding="utf-8").strip()
except OSError:
    pass
JUNK = {"", "you", "thank you", "thanks for watching", "bye", "so", "okay", "uh", "um", "hmm"}  # Whisper's noise fillers
STOP = re.compile(r"^(stop|cancel|never ?mind|shut up|be quiet|quiet|that's all|nothing)\W*$", re.I)
YES = re.compile(r"\b(yes|yeah|yep|sure|go ahead|do it|approve|okay|ok|please do|answer|pick( it)? up)\b", re.I)
NO = re.compile(r"\b(no|nope|don't|do not|deny|cancel|stop|decline|reject)\b", re.I)
WAKE_WORDS = re.compile(r"^\W*((hey|hello|hi|ok|okay|yo)\W+)?(jarvis|jervis|travis)\b\W*", re.I)
LOCAL_VOICE = os.environ.get("JARVIS_LOCAL_VOICE", "bm_george")   # Kokoro's deep British male
LOCAL_SPEED = float(os.environ.get("JARVIS_LOCAL_SPEED", "1.12"))
SENTENCE = re.compile(r"[^.!?\n]+[.!?]+[\"')\]]*\s+|[^\n]+\n")


def _cuda_dll_dirs():
    """The CUDA 13 pip wheels keep their DLLs in nvidia/cu13/bin/x86_64, which onnxruntime's preload doesn't look in;
    without this the voice silently falls back to the CPU (several times slower)."""
    import site
    for sp in site.getsitepackages():
        for sub in ("nvidia/cu13/bin/x86_64", "nvidia/cu13/bin", "nvidia/cudnn/bin"):
            d = Path(sp) / sub
            if d.is_dir():
                try:
                    os.add_dll_directory(str(d))
                    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                except OSError:
                    pass


def chime(freqs=(880, 1320), dur=0.09, rate=24000) -> np.ndarray:
    parts = []
    for f in freqs:
        t = np.arange(int(rate * dur)) / rate
        parts.append(np.sin(2 * np.pi * f * t) * np.exp(-t * 18) * 0.25)
    return (np.concatenate(parts) * 32767).astype(np.int16)


# ---------------------------------------------------------------- ears

class Ears:
    """Microphone frames in, what was said out: energy-based end-of-speech, then Whisper."""

    def __init__(self, log):
        from faster_whisper import WhisperModel
        self.log = log
        try:
            self.model = WhisperModel("small.en", device="cuda", compute_type="float16", download_root=str(MODELS / "whisper"))
            self.device = "GPU"
        except Exception as exc:
            log(f"Whisper on the GPU failed ({exc}); using the CPU.")
            self.model = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=str(MODELS / "whisper"))
            self.device = "CPU"
        list(self.model.transcribe(np.zeros(16000, np.float32), beam_size=1)[0])  # first run compiles the GPU kernels
        self.noise = 150.0
        self.level = 0.0
        self.rec: dict | None = None
        self.last_sound: dict | None = None
        self.lock = threading.Lock()

    @property
    def recording(self) -> bool:
        return self.rec is not None

    def listen(self, on_done, wait: float = 6.0):
        """Start recording; on_done(text or "") is called once they've finished (or never started) talking."""
        with self.lock:
            self.rec = {"frames": [], "start": time.time(), "voice": 0, "last": 0.0, "wait": wait, "done": on_done}

    def cancel(self):
        with self.lock:
            self.rec = None

    def feed(self, frame: np.ndarray):
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        self.level = rms
        with self.lock:
            r = self.rec
            if r is None:
                self.noise = 0.97 * self.noise + 0.03 * min(rms, 3000)  # keep learning the room's background level
                return
            r["frames"].append(frame)
            now = time.time()
            if rms > max(350.0, self.noise * 2.8):
                r["voice"] += 1
                r["last"] = now
                r["esum"] = r.get("esum", 0.0) + rms
                r.setdefault("first", now)
            started = r["voice"] >= 2
            finished = (not started and now - r["start"] > r["wait"]) or \
                       (started and now - r["last"] > 0.65) or now - r["start"] > 15
            if not finished:
                return
            self.rec = None
        audio = np.concatenate(r["frames"]).astype(np.float32) / 32768 if started else None
        sound = {"energy": r.get("esum", 0.0) / max(1, r["voice"]), "seconds": max(0.4, r["last"] - r.get("first", r["last"]))}
        threading.Thread(target=self._transcribe, args=(audio, r["done"], sound), daemon=True).start()

    def _transcribe(self, audio, on_done, sound=None):
        text = ""
        if audio is not None:
            try:
                segs, _ = self.model.transcribe(audio, beam_size=1, language="en", initial_prompt=HOTWORDS,
                                                condition_on_previous_text=False, no_speech_threshold=0.5)
                text = " ".join(s.text for s in segs if s.no_speech_prob < 0.7).strip()
            except Exception as exc:
                self.log(f"Whisper failed: {exc}")
        if text.lower().strip(" .!?,") in JUNK:
            text = ""
        if text and sound:  # how they said it: loudness and words per second
            self.last_sound = {"energy": round(sound["energy"]), "wps": round(len(text.split()) / sound["seconds"], 2)}
        on_done(text)


# ---------------------------------------------------------------- mouth

class Mouth:
    """Speaks sentences in order; each is fetched from the server's voice as soon as it's queued, so the next
    one is ready by the time the current one ends. stop() silences it at once (barge-in)."""

    def __init__(self, base_url: str, log):
        self.base, self.log = base_url, log
        self.q: queue.Queue = queue.Queue()
        self.gen = 0
        self.playing = False
        self.level = 0.0
        self.local, self.local_lock = None, threading.Lock()
        try:  # the voice runs right here on the GPU (Kokoro): ~0.5 s a sentence and no internet needed
            import onnxruntime as ort
            _cuda_dll_dirs()
            ort.preload_dlls()
            from kokoro_onnx import Kokoro
            sess = ort.InferenceSession(str(MODELS / "kokoro" / "kokoro-v1.0.onnx"),
                                        providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
            self.local = Kokoro.from_session(sess, str(MODELS / "kokoro" / "voices-v1.0.bin"))
            self.local.create("Ready.", voice=LOCAL_VOICE, lang="en-gb")  # warm up
            dev = sess.get_providers()[0].replace("ExecutionProvider", "")
            t = time.time()
            self.local.create("All done, the brightness is at seventy percent now.", voice=LOCAL_VOICE, lang="en-gb")
            secs = time.time() - t
            # On the CPU a sentence can take ~10 s - far slower than the online voice (~1 s). Use it only as backup then.
            self.local_first = secs < 1.5
            log(f"Local voice ready ({LOCAL_VOICE} on {dev}, {secs:.1f} s a sentence)"
                + ("" if self.local_first else " - too slow, so the online voice speaks and this is the offline backup."))
        except Exception as exc:
            self.local = None
            self.local_first = False
            log(f"Local voice unavailable ({exc}); using the online voice.")
        self.style = {"speed": LOCAL_SPEED, "pitch": 1.0, "blend": None, "rgb": None}
        self.blends: dict = {}
        threading.Thread(target=self._player, daemon=True).start()
        threading.Thread(target=self._follow_mood, daemon=True).start()

    def _follow_mood(self):
        """How JARVIS feels decides how it sounds (and the orb's resting colour): checked every few seconds."""
        while True:
            try:
                with urllib.request.urlopen(f"{self.base}/api/voice_style", timeout=5) as r:
                    self.style = {**self.style, **json.loads(r.read())}
            except Exception:
                pass
            time.sleep(8)

    def _voice(self):
        b = self.style.get("blend")
        if not (b and self.local):
            return LOCAL_VOICE
        key = (b[0], round(b[1], 2))
        if key not in self.blends:  # mix a little of another voice in: softer, brighter or deeper
            base, other = self.local.get_voice_style(LOCAL_VOICE), self.local.get_voice_style(b[0])
            self.blends = {key: base * (1 - b[1]) + other * b[1]}
        return self.blends[key]

    def say(self, text: str):
        text = re.sub(r"[*_#`>]", "", text).strip()
        if not text:
            return
        item = {"text": text, "gen": self.gen, "pcm": None, "ready": threading.Event()}
        threading.Thread(target=self._synth, args=(item,), daemon=True).start()
        self.q.put(item)

    def play(self, pcm: np.ndarray):
        item = {"text": "", "gen": self.gen, "pcm": pcm, "ready": threading.Event()}
        item["ready"].set()
        self.q.put(item)

    def stop(self):
        self.gen += 1
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    @property
    def busy(self) -> bool:
        return self.playing or not self.q.empty()

    def _synth(self, item):
        if self.local and not getattr(self, "local_first", True):
            if self._synth_online(item):
                return
            self.log("Online voice failed; using the local voice for this sentence.")
            self._synth_local(item)
            item["ready"].set()
            return
        if self._synth_local(item):
            item["ready"].set()
            return
        self._synth_online(item)
        item["ready"].set()

    def _synth_online(self, item) -> bool:
        try:
            import av
            with urllib.request.urlopen(f"{self.base}/tts?text={urllib.parse.quote(item['text'])}", timeout=20) as r:
                mp3 = r.read()
            box = av.open(io.BytesIO(mp3))
            rs = av.AudioResampler(format="s16", layout="mono", rate=24000)
            chunks = [f.to_ndarray().reshape(-1) for fr in box.decode(audio=0) for f in rs.resample(fr)]
            item["pcm"] = np.concatenate(chunks).astype(np.int16) if chunks else None
            if item["pcm"] is not None:
                item["ready"].set()
                return True
        except Exception as exc:
            self.log(f"Voice failed for '{item['text'][:30]}': {exc}")
        return False

    def _synth_local(self, item) -> bool:
        if self.local:
            try:
                st, text = self.style, item["text"].strip()
                speed, pitch = float(st.get("speed") or LOCAL_SPEED), float(st.get("pitch") or 1.0)
                if text.endswith("!"):  # a little lift on exclamations, a rise on questions
                    speed, pitch = speed * 1.04, pitch * 1.02
                elif text.endswith("?"):
                    pitch *= 1.015
                with self.local_lock:
                    # made slower by the pitch factor, then sped back up by resampling: same pace, shifted pitch
                    a, _ = self.local.create(text, voice=self._voice(), speed=speed / pitch, lang="en-gb")
                if abs(pitch - 1.0) > 0.004:
                    n = max(1, int(len(a) / pitch))
                    a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
                item["pcm"] = (np.clip(a, -1, 1) * 32767).astype(np.int16)
                return True
            except Exception as exc:
                self.log(f"Local voice failed ({exc}); using the online voice for this sentence.")
        return False

    def _player(self):
        stream = sd.OutputStream(samplerate=24000, channels=1, dtype="int16")
        stream.start()
        while True:
            item = self.q.get()
            if item["gen"] != self.gen:
                continue
            self.playing = True
            item["ready"].wait(20)
            pcm = item["pcm"]
            if pcm is not None:
                for i in range(0, len(pcm), 2400):  # 0.1 s at a time, so stop() is instant
                    if item["gen"] != self.gen:
                        break
                    block = pcm[i:i + 2400]
                    self.level = float(np.sqrt(np.mean(block.astype(np.float32) ** 2)))
                    stream.write(block.reshape(-1, 1))
            self.level = 0.0
            self.playing = not self.q.empty()


# ---------------------------------------------------------------- the floating orb

class Orb:
    """A small arc-reactor orb floating above the taskbar: colour = state, spinning rings = activity, the core pulses
    with the voice, and a glass caption bubble shows what was said. Drawn with Pillow and shown through a Windows
    layered window, so it has real soft edges and glow over whatever is behind it."""
    COLORS = {"idle": (0, 190, 255), "listening": (61, 220, 151), "thinking": (169, 155, 255),
              "speaking": (0, 225, 255), "offline": (127, 155, 179)}
    SPIN = {"idle": 14, "listening": 70, "thinking": 220, "speaking": 50, "offline": 0}  # degrees per second

    def __init__(self, on_click, on_menu: dict, level, mood=None):
        self.inbox: queue.Queue = queue.Queue()
        self.on_click, self.on_menu, self.level, self.mood = on_click, on_menu, level, mood
        self.state, self.caption, self.cap_until = "idle", "", 0.0
        self.heard = ""  # the user's last words, shown above JARVIS's reply
        threading.Thread(target=self._run, daemon=True, name="orb").start()

    def set(self, state: str | None = None, caption: str | None = None, secs: float = 7.0, who: str = "jarvis"):
        """who: 'jarvis' (its reply), 'you' (what the user said; clears the reply) or 'new' (JARVIS speaking first)."""
        self.inbox.put((state, caption, secs, who))

    # -- drawing

    @staticmethod
    def _layers(rgb, S):
        """The orb's parts for one colour, drawn 3x oversize and scaled down for smooth edges."""
        from PIL import Image, ImageDraw, ImageFilter
        ss = 3
        N, c = S * ss, S * ss / 2
        R = N * 0.34
        new = lambda: Image.new("RGBA", (N, N), (0, 0, 0, 0))  # noqa: E731
        box = lambda r: [c - r, c - r, c + r, c + r]  # noqa: E731

        base = new()
        glow = new()
        ImageDraw.Draw(glow).ellipse(box(R * 1.02), fill=rgb + (120,))
        base.alpha_composite(glow.filter(ImageFilter.GaussianBlur(N * 0.06)))
        d = ImageDraw.Draw(base)
        d.ellipse(box(R), fill=(3, 12, 20, 225))                                  # dark glass
        d.ellipse(box(R), outline=rgb + (235,), width=int(2.2 * ss))               # rim
        d.ellipse(box(R * 0.58), outline=rgb + (70,), width=ss)                    # inner guide ring
        for i in range(60):                                                         # tick marks
            a = np.radians(i * 6)
            r1, r2 = R * 0.88, R * (0.80 if i % 5 == 0 else 0.84)
            d.line([(c + np.cos(a) * r1, c + np.sin(a) * r1), (c + np.cos(a) * r2, c + np.sin(a) * r2)],
                   fill=rgb + (200 if i % 5 == 0 else 90,), width=max(1, int(1.3 * ss)))

        arcs = new()
        d = ImageDraw.Draw(arcs)
        for k in range(3):
            d.arc(box(R * 0.72), start=k * 120, end=k * 120 + 78, fill=rgb + (240,), width=int(3.4 * ss))
        dashes = new()
        d = ImageDraw.Draw(dashes)
        for k in range(16):
            d.arc(box(R * 0.64), start=k * 22.5, end=k * 22.5 + 9, fill=rgb + (150,), width=int(2 * ss))

        core = new()
        bloom = new()
        ImageDraw.Draw(bloom).ellipse(box(R * 0.42), fill=rgb + (200,))
        core.alpha_composite(bloom.filter(ImageFilter.GaussianBlur(N * 0.04)))
        d = ImageDraw.Draw(core)
        for i in range(14):                                                         # white-hot centre fading out
            t = i / 13
            col = tuple(int(v + (255 - v) * t) for v in rgb)
            d.ellipse(box(R * 0.30 * (1 - t * 0.85)), fill=col + (255,))
        return {k: v.resize((S, S), Image.LANCZOS) for k, v in
                {"base": base, "arcs": arcs, "dashes": dashes, "core": core}.items()}

    LABELS = {"idle": "STANDBY", "listening": "LISTENING", "thinking": "THINKING", "speaking": "SPEAKING", "offline": "OFFLINE"}

    @staticmethod
    def _font(size, bold=False):
        from PIL import ImageFont
        for name in (("seguisb.ttf", "segoeuib.ttf") if bold else ("segoeui.ttf",)):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default()

    @staticmethod
    def _wrap(d, text, font, width, max_lines):
        lines, line = [], ""
        for w in text.split():
            trial = (line + " " + w).strip()
            if d.textlength(trial, font=font) > width and line:
                lines.append(line)
                line = w
            else:
                line = trial
        return (lines + [line])[-max_lines:] if line or lines else []

    def _panel_text(self, heard, reply, rgb, width, s):
        """The words part of the panel (re-drawn only when the words change)."""
        from PIL import Image, ImageDraw
        pad = int(18 * s)
        f_small, f_you, f_reply = self._font(int(9.5 * s), True), self._font(int(12.5 * s)), self._font(int(14 * s))
        d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        you = self._wrap(d, heard, f_you, width - 2 * pad, 2) if heard else []
        rep_lines = self._wrap(d, reply, f_reply, width - 2 * pad, 4) if reply else []
        h = (int(16 * s) + len(you) * int(18 * s) + int(8 * s) if you else 0) + len(rep_lines) * int(21 * s)
        img = Image.new("RGBA", (width, max(1, h)), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        y = 0
        if you:
            d.text((pad, y), "YOU", font=f_small, fill=(127, 155, 179, 255))
            y += int(16 * s)
            for ln in you:
                d.text((pad, y), ln, font=f_you, fill=(170, 195, 215, 255))
                y += int(18 * s)
            y += int(8 * s)
        for ln in rep_lines:
            d.text((pad, y), ln, font=f_reply, fill=(228, 244, 255, 255))
            y += int(21 * s)
        return img

    def _panel(self, rgb, text_img, levels, now, width, s):
        """Glass HUD panel: header with status, a live voice waveform, then the words."""
        from PIL import Image, ImageDraw
        pad = int(18 * s)
        head, wave = int(34 * s), int(40 * s)
        h = head + wave + (text_img.height + int(12 * s) if text_img.height > 1 else 0) + int(10 * s)
        img = Image.new("RGBA", (width, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        r = int(14 * s)
        d.rounded_rectangle([0, 0, width - 1, h - 1], radius=r, fill=(5, 13, 22, 238), outline=rgb + (110,), width=max(1, int(s)))
        for i in range(int(width * 0.55)):  # a light catching the top edge
            d.point((r + i, 0), fill=rgb + (int(200 * (1 - i / (width * 0.55))),))
        L, t = int(16 * s), max(2, int(2 * s))  # HUD corner brackets
        for x, y, dx, dy in ((0, 0, 1, 1), (width - 1, 0, -1, 1), (0, h - 1, 1, -1), (width - 1, h - 1, -1, -1)):
            d.line([(x, y + dy * r * 0.6), (x, y + dy * (r * 0.6 + L))], fill=rgb + (230,), width=t)
            d.line([(x + dx * r * 0.6, y), (x + dx * (r * 0.6 + L), y)], fill=rgb + (230,), width=t)
        d.text((pad, int(11 * s)), "J . A . R . V . I . S", font=self._font(int(11 * s), True), fill=rgb + (255,))
        label = self.LABELS.get(self.state, "")
        f = self._font(int(9.5 * s), True)
        tw = d.textlength(label, font=f)
        cx = width - pad - tw
        pulse = 0.55 + 0.45 * np.sin(now * 6) if self.state in ("listening", "thinking", "speaking") else 0.6
        d.ellipse([cx - 13 * s, int(15 * s), cx - 6 * s, int(22 * s)], fill=rgb + (int(255 * pulse),))
        d.text((cx, int(12 * s)), label, font=f, fill=(200, 225, 240, 255))
        d.line([(pad, head), (width - pad, head)], fill=(40, 70, 95, 255), width=max(1, int(s)))
        n = len(levels)  # the waveform: newest on the right, mirrored around the middle
        bw = (width - 2 * pad) / n
        mid = head + wave / 2
        for i, v in enumerate(levels):
            if self.state == "thinking":
                v = 0.25 + 0.2 * np.sin(now * 5 + i * 0.45)
            amp = max(1.5 * s, v * (wave * 0.42))
            x = pad + i * bw + bw * 0.2
            fade = 0.35 + 0.65 * (i / n)
            d.rounded_rectangle([x, mid - amp, x + bw * 0.6, mid + amp], radius=bw * 0.3, fill=rgb + (int(235 * fade),))
        if text_img.height > 1:
            img.alpha_composite(text_img, dest=(0, head + wave + int(4 * s)))
        return img

    # -- the window

    def _run(self):
        import ctypes
        import tkinter as tk
        from ctypes import wintypes
        from PIL import Image

        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        for fn, res, args in ((user32.GetDC, ctypes.c_void_p, [ctypes.c_void_p]),
                              (user32.ReleaseDC, ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p]),
                              (gdi32.CreateCompatibleDC, ctypes.c_void_p, [ctypes.c_void_p]),
                              (gdi32.CreateDIBSection, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                                                         ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint]),
                              (gdi32.SelectObject, ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
                              (gdi32.DeleteObject, ctypes.c_int, [ctypes.c_void_p]),
                              (gdi32.DeleteDC, ctypes.c_int, [ctypes.c_void_p]),
                              (user32.GetWindowLongPtrW, ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int]),
                              (user32.SetWindowLongPtrW, ctypes.c_ssize_t, [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]),
                              (user32.UpdateLayeredWindow, ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                                           ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint])):
            fn.restype, fn.argtypes = res, args

        class BLEND(ctypes.Structure):
            _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]

        class BMIH(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("w", ctypes.c_long), ("h", ctypes.c_long), ("planes", wintypes.WORD),
                        ("bits", wintypes.WORD), ("comp", wintypes.DWORD), ("img", wintypes.DWORD), ("xp", ctypes.c_long),
                        ("yp", ctypes.c_long), ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]

        try:  # draw at the screen's real resolution (crisp at 150-200% scaling)
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        root = tk.Tk()
        s = max(1.0, root.winfo_fpixels("1i") / 96)
        W, H, S = int(400 * s), int(380 * s), int(128 * s)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{W}x{H}+{root.winfo_screenwidth() - W - int(8 * s)}+{root.winfo_screenheight() - H - int(52 * s)}")
        root.update()
        hwnd = ctypes.c_void_p(int(root.wm_frame(), 16))
        ex = user32.GetWindowLongPtrW(hwnd, -20)
        user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x80)  # layered + no taskbar button

        fb = {"on": False, "label": None, "photo": None}

        def use_fallback():
            """Windows refused per-pixel transparency here: colour-key transparency always works."""
            fb["on"] = True
            user32.SetWindowLongPtrW(hwnd, -20, user32.GetWindowLongPtrW(hwnd, -20) & ~0x80000)
            root.configure(bg="#010203")
            root.attributes("-transparentcolor", "#010203")
            fb["label"] = tk.Label(root, bd=0, bg="#010203", highlightthickness=0)
            fb["label"].place(x=0, y=0, width=W, height=H)

        def show_fallback(img):
            from PIL import ImageTk
            a = np.asarray(img, dtype=np.float32)
            al = a[..., 3:4] / 255
            rgbf = a[..., :3] * al + np.array([5, 14, 22], np.float32) * (1 - al)  # soft edges blend into dark glass
            out = np.where(a[..., 3:4] < 60, np.array([1, 2, 3], np.float32), rgbf).astype(np.uint8)
            fb["photo"] = ImageTk.PhotoImage(Image.fromarray(out))
            fb["label"].configure(image=fb["photo"])

        def push(img):
            if fb["on"]:
                show_fallback(img)
                return
            a = np.asarray(img, dtype=np.uint16)
            al = a[..., 3]
            bgra = np.dstack([a[..., 2] * al // 255, a[..., 1] * al // 255, a[..., 0] * al // 255, al]).astype(np.uint8)
            screen = user32.GetDC(None)
            dc = gdi32.CreateCompatibleDC(screen)
            bmi = BMIH(40, W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            bmp = gdi32.CreateDIBSection(dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
            ctypes.memmove(bits, bgra.tobytes(), W * H * 4)
            old = gdi32.SelectObject(dc, bmp)
            size, src = wintypes.SIZE(W, H), wintypes.POINT(0, 0)
            ok = user32.UpdateLayeredWindow(hwnd, screen, None, ctypes.byref(size), dc, ctypes.byref(src), 0,
                                            ctypes.byref(BLEND(0, 0, 255, 1)), 2)
            if not ok and not push.failed:  # Windows refused: note it once and switch to the fallback
                push.failed = True
                with open(HERE / "data" / "orb_error.log", "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} UpdateLayeredWindow failed (error "
                            f"{ctypes.GetLastError()}); using colour-key transparency\n")
                root.after(0, lambda: (use_fallback(), show_fallback(img)))
            gdi32.SelectObject(dc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(dc)
            user32.ReleaseDC(None, screen)

        push.failed = False
        menu = tk.Menu(root, tearoff=0)
        for label, fn in self.on_menu.items():
            menu.add_separator() if label == "-" else menu.add_command(label=label, command=fn)
        drag = {"x": 0, "y": 0, "moved": False}

        def press(e):
            drag.update(x=e.x_root - root.winfo_x(), y=e.y_root - root.winfo_y(), moved=False)

        def motion(e):
            drag["moved"] = True
            root.geometry(f"+{e.x_root - drag['x']}+{e.y_root - drag['y']}")

        def release(e):
            if not drag["moved"]:
                threading.Thread(target=self.on_click, daemon=True).start()

        root.bind("<ButtonPress-1>", press)
        root.bind("<B1-Motion>", motion)
        root.bind("<ButtonRelease-1>", release)
        root.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

        def fullscreen_in_front() -> bool:
            h = user32.GetForegroundWindow()
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(h, cls, 64)
            if not h or cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "TkTopLevel"):
                return False
            r = wintypes.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            return r.left <= 0 and r.top <= 0 and r.right >= user32.GetSystemMetrics(0) and r.bottom >= user32.GetSystemMetrics(1)

        cache, cap = {}, {"key": None, "img": None}
        st = {"angle": 0.0, "last": time.time(), "shown": True, "checked": 0.0, "ripple": 0.0, "panel": 0.0}
        levels = deque([0.0] * 38, maxlen=38)

        def frame():
            """Draw one frame; an error in one frame is logged, never the end of the orb."""
            delay = 500
            try:
                ex = user32.GetWindowLongPtrW(hwnd, -20)
                if not fb["on"] and not ex & 0x80000:  # Windows can drop the transparency (e.g. after hiding): put it back
                    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x80)
                delay = draw()
            except Exception:
                import traceback
                with open(HERE / "data" / "orb_error.log", "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
            root.after(delay, frame)

        def draw() -> int:
            """Render and show one frame; returns how long until the next one (ms)."""
            now = time.time()
            dt, st["last"] = now - st["last"], now
            while not self.inbox.empty():
                state, caption, secs, who = self.inbox.get()
                if state:
                    if state == "listening" and self.state != "listening":
                        st["ripple"] = now
                    self.state = state
                if caption is not None:
                    if who == "you":
                        self.heard, self.caption = caption, ""
                    else:
                        if who == "new":
                            self.heard = ""
                        self.caption = caption
                    self.cap_until = now + secs
            if now - st["checked"] > 1:  # stay out of the way of full-screen films and games
                st["checked"] = now
                want = self.state not in ("idle", "offline") or not fullscreen_in_front()
                if want != st["shown"]:
                    st["shown"] = want
                    if want:
                        root.deiconify()
                        root.attributes("-topmost", True)
                    else:
                        root.withdraw()
            if not st["shown"]:
                return 250
            rgb = self.COLORS.get(self.state, self.COLORS["idle"])
            mood = self.mood() if self.mood and self.state == "idle" else None
            if mood:  # resting colour = how JARVIS feels (rounded, so only a few colour sets get drawn)
                rgb = tuple(min(255, int(round(c / 24) * 24)) for c in mood)
            if rgb not in cache:
                cache[rgb] = self._layers(rgb, S)
            L = cache[rgb]
            lvl = min(1.0, self.level() / 3500)
            levels.append(lvl)
            st["angle"] = (st["angle"] + self.SPIN.get(self.state, 14) * dt * (1 + lvl)) % 360
            orb = L["base"].copy()
            orb.alpha_composite(L["dashes"].rotate(st["angle"] * 0.6, resample=Image.BICUBIC))
            orb.alpha_composite(L["arcs"].rotate(-st["angle"], resample=Image.BICUBIC))
            breathe = 0.04 * np.sin(now * 2.2) if self.state == "idle" else 0.06 * np.sin(now * 5) if self.state == "thinking" else 0
            k = 1 + 0.35 * lvl + breathe
            cs = max(8, int(S * k))
            core = L["core"].resize((cs, cs), Image.BILINEAR)
            if cs > S:
                core = core.crop(((cs - S) // 2, (cs - S) // 2, (cs - S) // 2 + S, (cs - S) // 2 + S))
                orb.alpha_composite(core)
            else:
                orb.alpha_composite(core, dest=((S - cs) // 2, (S - cs) // 2))
            img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ox, oy = W - S, H - S  # orb in the corner, the panel rises above it
            if self.state == "listening":  # ripples going out while it listens
                from PIL import ImageDraw
                d = ImageDraw.Draw(img)
                for j in range(2):
                    p = ((now - st["ripple"]) * 0.8 + j * 0.5) % 1
                    r = S * (0.36 + 0.16 * p)
                    cx, cy = ox + S / 2, oy + S / 2
                    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=rgb + (int(170 * (1 - p)),), width=max(1, int(2 * s)))
            img.alpha_composite(orb, dest=(ox, oy))
            want = 1.0 if self.state in ("listening", "thinking", "speaking") or now < self.cap_until else 0.0
            st["panel"] += max(-dt * 4, min(dt * 5, want - st["panel"]))  # fade in / out
            if st["panel"] > 0.01:
                key = (self.heard, self.caption, rgb)
                if cap["key"] != key:
                    cap["key"], cap["img"] = key, self._panel_text(self.heard, self.caption, rgb, W, s)
                pan = self._panel(rgb, cap["img"], list(levels), now, W, s)
                if st["panel"] < 0.99:
                    a = pan.getchannel("A").point(lambda v: int(v * st["panel"]))
                    pan.putalpha(a)
                rise = int((1 - st["panel"]) * 14 * s)  # slides up a little as it appears
                y = oy - pan.height - int(8 * s) + rise
                if y < 0:  # a long message: show its latest part rather than overflow the window
                    pan, y = pan.crop((0, -y, pan.width, pan.height)), 0
                img.alpha_composite(pan, dest=(0, y))
            push(img)
            return 33 if self.state != "idle" or lvl or st["panel"] > 0.01 else 166  # slow, cheap animation while idle

        frame()
        root.mainloop()


# ---------------------------------------------------------------- the assistant

class Assistant:
    """Ties ears, mouth, orb and the brain (server websocket) together."""

    def __init__(self, base_url: str, log, menu: dict | None = None):
        self.base, self.log = base_url, log
        self.state = "idle"
        self.turn: str | None = None
        self.mirror = None  # a conversation typed in a window: this voice speaks its reply
        self.buf = ""
        self.reply = ""
        self.approval: str | None = None
        self.followup = 0.0          # listen without the wake word until this moment
        self.ws = None
        self.send_lock = threading.Lock()
        self.ears = Ears(log)
        self.mouth = Mouth(base_url, log)
        self.ding = chime()
        self.orb = Orb(lambda: self.wake("orb"), menu or {}, lambda: max(self.mouth.level, self.ears.level if self.ears.recording else 0),
                       mood=lambda: self.mouth.style.get("rgb"))
        threading.Thread(target=self._link, daemon=True, name="brain-link").start()
        threading.Thread(target=self._watch, daemon=True, name="voice-watch").start()
        log(f"Native voice ready (Whisper on the {self.ears.device}).")

    # -- state

    def _set(self, state: str, caption: str | None = None, secs: float = 7.0, who: str = "jarvis"):
        if state != self.state and self.ws:
            self.send({"type": "state", "state": state})  # the dashboard's core animates with the same JARVIS
        self.state = state
        self.orb.set(state, caption, secs, who)

    # -- the brain

    def _link(self):
        from websockets.sync.client import connect
        ws_url = self.base.replace("http", "ws", 1) + "/ws"
        while True:
            try:
                with connect(ws_url, max_size=None, open_timeout=10) as ws:
                    self.ws = ws
                    self.send({"type": "hello", "client": "native"})  # browser windows go quiet while we're here
                    if self.state == "offline":
                        self._set("idle")
                    for raw in ws:
                        try:
                            self._on_msg(json.loads(raw))
                        except Exception as exc:
                            self.log(f"voice: message failed: {exc}")
            except Exception:
                pass
            self.ws = None
            self._set("offline")
            time.sleep(3)

    def send(self, msg: dict) -> bool:
        with self.send_lock:
            try:
                self.ws.send(json.dumps(msg))
                return True
            except Exception:
                return False

    # -- listening

    def wake(self, source: str = "wake word"):
        """Start listening (also interrupts JARVIS if it's talking)."""
        if self.ears.recording:
            return
        self.mouth.stop()
        if self.turn:
            self.send({"type": "stop"})
            self.turn = None
        self.mouth.play(self.ding)
        time.sleep(0.2)
        self._set("listening", "", 15, who="new")
        self.ears.listen(self._heard, wait=6)

    def _heard(self, text: str):
        if text and WAKE_WORDS.match(text):  # the tail of "Hey Jarvis" got recorded: keep only what came after
            rest = WAKE_WORDS.sub("", text, count=1).strip(" .,!?")
            if not rest:  # they only called its name: answer and keep listening
                self.mouth.say("Yes, sir?")
                time.sleep(0.2)
                while self.mouth.busy:
                    time.sleep(0.05)
                self._set("listening", None, 15)
                self.ears.listen(self._heard, wait=7)
                return
            text = rest
        if not text:
            self._set("idle", "", 0)
            return
        self.log(f"Heard: {text}")
        if self.approval:
            req, self.approval = self.approval, None
            ok = bool(YES.search(text)) and not NO.search(text)
            self.send({"type": "approval_reply", "req": req, "approve": ok})
            self._set("thinking", text, who="you")
            return
        if STOP.match(text.strip()):
            self.mouth.stop()
            self.send({"type": "stop"})
            self._set("idle", "OK.", 2)
            return
        self.turn = uuid.uuid4().hex[:8]
        self.buf = self.reply = ""
        sound, self.ears.last_sound = self.ears.last_sound, None
        if not self.send({"type": "ask", "text": text, "id": self.turn, "voice": sound}):
            self.mouth.say("I can't reach my brain right now, sir. It should be back in a moment.")
            self.turn = None
            self._set("offline")
            return
        self._set("thinking", text, 12, who="you")

    # -- what the brain sends

    def _flush(self, everything: bool = False):
        last = 0
        for m in SENTENCE.finditer(self.buf):
            self.mouth.say(m.group(0))
            last = m.end()
        self.buf = self.buf[last:]
        if not last and len(self.buf) > 140 and "," in self.buf[60:]:  # a long first sentence: start at a comma
            cut = self.buf.index(",", 60) + 1
            self.mouth.say(self.buf[:cut])
            self.buf = self.buf[cut:]
        if everything and self.buf.strip():
            self.mouth.say(self.buf)
            self.buf = ""

    def _on_msg(self, m: dict):
        kind = m.get("type")
        if kind == "delta" and self.turn and m.get("id") == self.turn:
            self.buf += m.get("text", "")
            self.reply += m.get("text", "")
            self._flush()
            if self.state != "speaking":
                self._set("speaking")
            self.orb.set(None, self.reply[-400:], 10)
        elif kind == "done" and self.turn and m.get("id") == self.turn:
            self._flush(everything=True)
            self.turn = None
            if self.reply.rstrip().endswith("?"):
                self.followup = -1  # set once speaking ends
        elif kind == "error" and self.turn and m.get("id") == self.turn:
            self.mouth.say("Sorry, sir, that went wrong: " + str(m.get("text", ""))[:120])
        elif kind == "mirror_user" and m.get("from") == "phone":
            self.orb.set(None, "📱 " + str(m.get("text") or ""), 8, "you")  # shown, not spoken: the phone answers
        elif kind == "mirror_user":
            self.mouth.stop()
            self.mirror, self.buf, self.reply = m.get("id"), "", ""
            self._set("thinking", str(m.get("text") or ""), 12, who="you")
        elif kind == "mirror_delta" and self.mirror is not None and m.get("id") == self.mirror:
            self.buf += m.get("text", "")
            self.reply += m.get("text", "")
            self._flush()
            if self.state != "speaking":
                self._set("speaking")
            self.orb.set(None, self.reply[-400:], 10)
        elif kind in ("mirror_done", "mirror_error") and self.mirror is not None and m.get("id") == self.mirror:
            self._flush(everything=True)
            self.mirror = None
        elif kind == "announce":
            text = str(m.get("text") or "")
            self.mouth.play(self.ding)
            self.mouth.say(text)
            self._set("speaking", text[-400:], 12, who="new")
            if text.rstrip().endswith("?"):
                self.followup = -1
        elif kind == "wake":
            threading.Thread(target=self.wake, args=("dashboard",), daemon=True).start()
        elif kind == "approval":
            self.approval = m.get("req")
            self.mouth.say(f"{m.get('title', 'An action')}. Shall I go ahead?")
            self.followup = -1
        elif kind == "approval_closed" and self.approval == m.get("req"):
            self.approval = None
        elif kind == "camera":
            threading.Thread(target=self._camera, args=(m.get("req"),), daemon=True).start()
        elif kind == "call_mode":
            if m.get("on"):
                if getattr(self, "call", None) != m.get("id"):
                    self.call = m.get("id")
                    threading.Thread(target=self._call_loop, args=(m.get("id"), str(m.get("who") or "the caller")),
                                     daemon=True, name="phone-call").start()
            else:
                self.call = None
                self.ears.cancel()

    def _call_turn(self, heard: str) -> dict:
        try:
            req = urllib.request.Request(f"{self.base}/api/call/turn", data=json.dumps({"heard": heard}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except Exception as exc:
            self.log(f"Call turn failed: {exc}")
            return {"say": "", "done": False}

    def _call_loop(self, cid, who: str):
        """A phone call on speaker next to the PC: JARVIS speaks, then listens to the caller, until the call ends."""
        self.log(f"Phone call: JARVIS is talking to {who}")
        self.mouth.stop()
        self.turn = None
        r, silent = self._call_turn(""), 0  # JARVIS opens the conversation
        while getattr(self, "call", None) == cid:
            if r.get("say"):
                self._set("speaking", "📞 " + r["say"], 15)
                self.mouth.say(r["say"])
                time.sleep(0.3)
                while self.mouth.busy and getattr(self, "call", None) == cid:
                    time.sleep(0.05)
            if r.get("done") or getattr(self, "call", None) != cid:
                break
            self._set("listening", f"📞 {who}", 25, who="new")
            got, ev = {}, threading.Event()
            self.ears.listen(lambda t: (got.update(t=t), ev.set()), wait=8)
            ev.wait(35)
            if getattr(self, "call", None) != cid:
                break
            heard = got.get("t", "")
            if not heard:
                silent += 1
                r = self._call_turn("(the line has been silent for a while)") if silent >= 3 else {}
                if silent >= 3:
                    silent = 0
                continue
            silent = 0
            self.log(f"Caller: {heard}")
            self._set("thinking", f"📞 {heard}", 15, who="you")
            r = self._call_turn(heard)
        self.call = None
        self._set("idle", "Call ended.", 3)

    def _camera(self, req):
        try:
            import cv2
            cam = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            for _ in range(8):  # let exposure settle
                ok, img = cam.read()
            cam.release()
            if not ok:
                raise RuntimeError("no picture from the webcam")
            _, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            self.send({"type": "camera_frame", "req": req, "image": base64.b64encode(jpg.tobytes()).decode()})
        except Exception as exc:
            self.send({"type": "camera_frame", "req": req, "error": str(exc)})

    def _watch(self):
        """When JARVIS finishes talking: back to idle, or keep listening if it asked a question."""
        quiet_since = None
        while True:
            time.sleep(0.1)
            if self.ears.recording or self.turn or self.mirror is not None:
                quiet_since = None
                continue
            if self.mouth.busy:
                quiet_since = None
                if self.state != "speaking":
                    self._set("speaking")
                continue
            quiet_since = quiet_since or time.time()
            if time.time() - quiet_since < 0.3:
                continue
            if self.followup == -1:  # it asked something: hear the answer without "Hey Jarvis"
                self.followup = 0
                self._set("listening", None, 10)
                self.ears.listen(self._heard, wait=7)
            elif self.state in ("speaking", "thinking"):
                self._set("idle", None)
