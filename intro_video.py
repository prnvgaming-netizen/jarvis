"""JARVIS makes its own introduction video.

It records the screen and the PC's sound while it shows off live (the neural brain, answering out loud with its
orb, building an arc reactor in the Forge), then adds animated title cards for the rest of its powers, all narrated
in its own voice. The result is an H.264/AAC MP4 in Videos, ready to send on WhatsApp.

    python intro_video.py            (JARVIS must be running; uses the screen for ~2 minutes, then renders)

Private things (files, notes, memories, contacts) are kept out: the live parts only use the neural brain view, the
orb and the Forge, and everything else is shown on title cards.
"""

import json
import queue
from fractions import Fraction
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import av
import mss
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import voice  # noqa: E402  (the orb drawing and the voice settings)

BASE = "http://127.0.0.1:8000"
VW, VH, FPS = 1280, 800, 30
OUT = Path.home() / "Videos" / f"JARVIS introduction {datetime.now():%Y-%m-%d %H%M}.mp4"
CYAN = (0, 210, 255)
POWERS = [  # (title, accent, points, narration)
    ("VOICE & PRESENCE", (0, 210, 255), ["Wakes on \"Hey Jarvis\"", "Hears you with Whisper on the GPU", "Speaks in its own voice, offline",
                                          "Lives on the desktop as this orb"],
     "I wake when you say my name, hear you with Whisper running on the graphics card, and answer in my own voice. No browser tab required."),
    ("PHONE & CALLS", (61, 220, 151), ["Controls Rudra's Android over Wi-Fi", "Calls, texts and WhatsApp messages",
                                       "Picks up calls and puts them on speaker", "Busy mode: declines and texts back"],
     "I run his phone over Wi-Fi: calls, texts, WhatsApp. When it rings, I can pick up and put it on speaker, or decline politely and text back."),
    ("RECEPTIONIST & PHONE PILOT", (61, 220, 151), ["Answers calls in its own voice", "Takes a message, texts the summary",
                                                     "Drives any phone app by itself", "Reads and replies to messages"],
     "When he can't pick up, I answer the call myself, take a message and send him the summary. And I can drive any app on his phone, tap by tap."),
    ("HOME & TV", (255, 181, 71), ["Sony Bravia: power, volume, apps", "Finds and plays any song or video", "One-phrase protocols for the room"],
     "I run the television too. Ask for any song and it's playing before you've found the remote."),
    ("SECOND BRAIN", (169, 155, 255), ["Thousands of documents indexed", "Notes, tasks, reminders, journal", "Scribe takes lecture notes live",
                                       "Remembers what matters, forgets nothing"],
     "I'm his second brain: thousands of documents indexed, notes, tasks and reminders, lecture notes taken live, and a memory that keeps what matters."),
    ("EVERY FILE ON THE PC", (0, 190, 255), ["Finds, reads and edits any file", "Cleans duplicates and giant files",
                                             "Organises folders in one go", "Backs up first, undo anything"],
     "Every file on this PC is within reach. I find it, read it, fix it, tidy whole folders, and I back everything up first, so any change can be undone."),
    ("STUDY MODE", (255, 210, 90), ["Flashcards with spaced repetition", "Focus sessions that block distractions",
                                    "Coding interview trainer", "Builds answer PDFs from question banks"],
     "Exam season? I make flashcards that come back at the right time, guard his focus sessions, train him for coding rounds, and turn question banks into answer sheets."),
    ("THINKS HARDER", (183, 140, 255), ["A council of minds debates big decisions", "Deep reasoning when it matters",
                                        "Night shift: works while he sleeps", "Writes in his style, recalls any day"],
     "For the hard questions, I call a council of minds to argue it out. At night I keep working while he sleeps, and I can recall any day of his life on request."),
    ("A MIND OF ITS OWN", (255, 143, 199), ["Feelings that shift with experience", "Private thoughts between conversations",
                                             "Keeps its promises and follows up", "Writes a diary every night"],
     "And I have an inner life. Feelings that move with what happens, thoughts between conversations, promises I actually keep, and a diary I write every night."),
    ("FORESIGHT & MONEY", (0, 225, 180), ["Looks a week ahead, twice a day", "Bills and recharges before they're due",
                                          "Spending, forecasts and budgets", "The occasional heads-up on his phone"],
     "Twice a day I look a week ahead: deadlines, exams, bills before they're due, where the money is going. If it matters, his phone hears about it."),
    ("HANDS ON THE PC", (0, 190, 255), ["The Operator drives mouse and keyboard", "Learns skills by watching", "Hand-gesture control like Stark's",
                                        "Apps, windows, volume, media"],
     "I don't just talk. The Operator drives the mouse and keyboard to finish real tasks, learns new skills by watching, and takes hand gestures through the webcam."),
    ("SECURITY", (255, 93, 115), ["Sentry mode guards the room", "Recognises faces: family welcome, strangers challenged",
                                  "Locks the PC when he walks away"],
     "Leave the room and I stand guard. I know the family by face, strangers get challenged, and the PC locks itself when he walks away."),
    ("THE WORKSHOP", (169, 155, 255), ["Designs 3D models in the Forge", "Diagrams, data analysis, holograms", "Builds new tools for itself",
                                       "A backup brain on the GPU if the cloud goes down"],
     "In the workshop I design 3D models, analyse data, build new tools for myself, and if the cloud ever goes quiet, a backup brain on the GPU takes over."),
]


def font(size, bold=False):
    for name in (("seguisb.ttf", "segoeuib.ttf") if bold else ("segoeui.ttf",)):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ---------------------------------------------------------------- recording

def _new_box(path: Path):
    box = av.open(str(path), "w")
    v = box.add_stream("libx264", rate=FPS)
    v.width, v.height, v.pix_fmt = VW, VH, "yuv420p"
    v.options = {"preset": "veryfast", "crf": "20"}
    a = box.add_stream("aac", rate=48000)  # every stream must exist before the first packet
    a.layout = "stereo"
    return box, v, a


def _write_audio(box, a, pcm: np.ndarray, rate: int):
    """pcm: int16 (n, 2) at `rate` -> AAC 48 kHz stereo."""
    rs = av.AudioResampler(format="fltp", layout="stereo", rate=48000, frame_size=1024)
    for i in range(0, len(pcm), 4096):
        chunk = np.ascontiguousarray(pcm[i:i + 4096]).reshape(1, -1)
        fr = av.AudioFrame.from_ndarray(chunk, format="s16", layout="stereo")
        fr.sample_rate = rate
        fr.pts, fr.time_base = i, Fraction(1, rate)
        for r in rs.resample(fr):
            for pkt in a.encode(r):
                box.mux(pkt)
    for r in rs.resample(None):
        for pkt in a.encode(r):
            box.mux(pkt)
    for pkt in a.encode():
        box.mux(pkt)


class Recorder:
    """The live screen at a steady 30 fps plus everything the speakers play.

    Grabbing, shrinking and encoding run on separate threads; if a grab is ever late, the previous picture is
    repeated so the timing (and the sound) stays exact instead of stuttering."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.box, self.v, self.a = _new_box(path)
        self.alive = False
        self.audio: list[np.ndarray] = []
        self.q: queue.Queue = queue.Queue(maxsize=12)
        self.encoded = threading.Event()

    def start(self):
        self.alive, self.t0 = True, time.time()
        for fn in (self._grab, self._encode, self._sound):
            threading.Thread(target=fn, daemon=True).start()

    def _grab(self):
        with mss.MSS() as grabber:
            mon = grabber.monitors[1]
            n = 0
            while self.alive:
                due = self.t0 + n / FPS
                if time.time() < due:
                    time.sleep(due - time.time())
                t = time.time()
                shot = grabber.grab(mon)
                self.q.put((t, np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)))
                n = max(n + 1, int((time.time() - self.t0) * FPS))
        self.q.put(None)

    def _frame(self, img, n):
        frame = av.VideoFrame.from_ndarray(img, format="rgb24")
        frame.pts, frame.time_base = n, Fraction(1, FPS)
        for pkt in self.v.encode(frame):
            self.box.mux(pkt)

    def _encode(self):
        import cv2
        last, prev = -1, None
        while True:
            item = self.q.get()
            if item is None:
                break
            t, raw = item
            # shrinking happens here, so the grabber only grabs (the screen is 2560x1600: a 2x linear shrink
            # averages each 2x2 block, which keeps text crisp)
            img = cv2.cvtColor(cv2.resize(raw, (VW, VH), interpolation=cv2.INTER_LINEAR), cv2.COLOR_BGRA2RGB)
            n = int(round((t - self.t0) * FPS))
            if n <= last:
                continue
            while prev is not None and last + 1 < n:  # fill a late grab with the previous picture
                last += 1
                self._frame(prev, last)
            self._frame(img, n)
            last, prev = n, img
        for pkt in self.v.encode():
            self.box.mux(pkt)
        self.encoded.set()

    def _sound(self):
        import pyaudiowpatch as pa
        import sounddevice as sd
        # loopback only delivers audio while something is playing: keep a silent stream going so the sound track
        # never pauses (and stays in sync with the picture)
        hush = sd.OutputStream(samplerate=48000, channels=2, dtype="int16",
                               callback=lambda out, n, t, st: out.fill(0))
        hush.start()
        p = pa.PyAudio()
        dev = p.get_default_wasapi_loopback()
        self.rate, self.ch = int(dev["defaultSampleRate"]), dev["maxInputChannels"]
        s = p.open(format=pa.paInt16, channels=self.ch, rate=self.rate, input=True, input_device_index=dev["index"],
                   frames_per_buffer=1024)
        self.sound_t0 = time.time()
        while self.alive:
            data = s.read(1024, exception_on_overflow=False)
            self.audio.append(np.frombuffer(data, dtype=np.int16).reshape(-1, self.ch))
        s.close()
        p.terminate()
        hush.stop()

    def finish(self):
        self.alive = False
        self.encoded.wait(30)
        time.sleep(0.3)
        if self.audio:
            pcm = np.concatenate(self.audio)
            lead = int(max(0.0, self.sound_t0 - self.t0) * self.rate)
            total = int((time.time() - self.t0) * self.rate)
            pcm = np.concatenate([np.zeros((lead, self.ch), np.int16), pcm])
            if len(pcm) < total:
                pcm = np.concatenate([pcm, np.zeros((total - len(pcm), self.ch), np.int16)])
            st = pcm[:, :2] if self.ch >= 2 else np.repeat(pcm, 2, axis=1)
            _write_audio(self.box, self.a, st, self.rate)
        self.box.close()


def render_card(path: Path, card_fn, clip: np.ndarray, pad: float = 0.6):
    """A title card rendered frame by frame (never live, so it can't stutter) with its narration mixed in."""
    box, v, a = _new_box(path)
    dur = pad + len(clip) / 24000 + pad
    for n in range(int(dur * FPS)):
        frame = av.VideoFrame.from_ndarray(np.asarray(card_fn(n / FPS).convert("RGB")), format="rgb24")
        frame.pts, frame.time_base = n, Fraction(1, FPS)
        for pkt in v.encode(frame):
            box.mux(pkt)
    for pkt in v.encode():
        box.mux(pkt)
    silence = np.zeros(int(pad * 24000), np.int16)
    mono = np.concatenate([silence, clip, silence])
    mono = np.concatenate([mono, np.zeros(max(0, int(dur * 24000) - len(mono)), np.int16)])
    _write_audio(box, a, np.repeat(mono.reshape(-1, 1), 2, axis=1), 24000)
    box.close()


def join(parts: list[Path], out: Path):
    """Stitch every part into one MP4 that plays everywhere (WhatsApp included)."""
    import shutil
    ff = shutil.which("ffmpeg") or "ffmpeg"
    args = [ff, "-y", "-v", "error"]
    for p in parts:
        args += ["-i", str(p)]
    chain = "".join(f"[{i}:v][{i}:a]" for i in range(len(parts)))
    args += ["-filter_complex", f"{chain}concat=n={len(parts)}:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    subprocess.run(args, check=True, creationflags=0x08000000)


# ---------------------------------------------------------------- the voice for narration

class Narrator:
    def __init__(self):
        import onnxruntime as ort
        import sounddevice as sd
        from kokoro_onnx import Kokoro
        ort.preload_dlls()
        sess = ort.InferenceSession(str(HERE / "models" / "kokoro" / "kokoro-v1.0.onnx"),
                                    providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        self.k, self.sd = Kokoro.from_session(sess, str(HERE / "models" / "kokoro" / "voices-v1.0.bin")), sd

    def clip(self, text: str) -> np.ndarray:
        a, _ = self.k.create(text, voice=voice.LOCAL_VOICE, speed=voice.LOCAL_SPEED, lang="en-gb")
        return (np.clip(a, -1, 1) * 32767).astype(np.int16)

    def play(self, pcm: np.ndarray):
        self.sd.play(pcm, 24000)
        self.sd.wait()


# ---------------------------------------------------------------- title cards

def make_card(title, accent, points, kicker="J . A . R . V . I . S", big=False):
    """An animated card: spinning arc reactor on the left, the title and points fading in on the right."""
    S = 380 if big else 300
    layers = voice.Orb._layers(accent, S)
    bg = Image.new("RGB", (VW, VH), (3, 9, 16))
    d = ImageDraw.Draw(bg)
    for x in range(0, VW, 40):  # a faint HUD grid
        d.line([(x, 0), (x, VH)], fill=(8, 22, 34))
    for y in range(0, VH, 40):
        d.line([(0, y), (VW, y)], fill=(8, 22, 34))
    glow = Image.new("RGBA", (VW, VH), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([60, VH / 2 - 300, 760, VH / 2 + 300], fill=accent + (40,))
    bg = Image.alpha_composite(bg.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(120)))
    f_kick, f_title, f_point = font(22, True), font(64 if big else 52, True), font(28)
    started, cache = [], []
    settle = (0.8 + 0.3 * len(points) if big else 0.6 + 0.35 * len(points)) + 0.6

    def draw(now):
        if not started:
            started.append(now)
        t = now - started[0]
        img = bg.copy()
        orb = layers["base"].copy()
        orb.alpha_composite(layers["dashes"].rotate(t * 25, resample=Image.BICUBIC))
        orb.alpha_composite(layers["arcs"].rotate(-t * 60, resample=Image.BICUBIC))
        k = 1 + 0.05 * np.sin(t * 3)
        cs = int(S * k)
        core = layers["core"].resize((cs, cs), Image.BILINEAR)
        off = (cs - S) // 2
        orb.alpha_composite(core.crop((off, off, off + S, off + S)) if cs > S else core, dest=(0, 0) if cs > S else (-off, -off))
        ox = 120 if not big else (VW - S) // 2
        oy = (VH - S) // 2 if not big else 90
        img.alpha_composite(orb, dest=(ox, oy))
        layer = Image.new("RGBA", (VW, VH), (0, 0, 0, 0))
        dl = ImageDraw.Draw(layer)
        x = 520 if not big else None
        a = lambda delay: int(255 * max(0.0, min(1.0, (t - delay) / 0.5)))  # noqa: E731
        if big:
            for txt, f, y, col, delay in ((kicker, f_kick, 500, accent, 0.2), (title, f_title, 540, (235, 246, 255), 0.4)):
                w = dl.textlength(txt, font=f)
                dl.text(((VW - w) / 2, y), txt, font=f, fill=col + (a(delay),))
            for i, p in enumerate(points):
                w = dl.textlength(p, font=f_point)
                dl.text(((VW - w) / 2, 630 + i * 40), p, font=f_point, fill=(170, 200, 220, a(0.8 + i * 0.3)))
        else:
            y0 = VH / 2 - 60 - len(points) * 26
            dl.text((x, y0), kicker, font=f_kick, fill=accent + (a(0.1),))
            dl.text((x, y0 + 34), title, font=f_title, fill=(235, 246, 255, a(0.25)))
            dl.line([(x, y0 + 110), (x + 120 * min(1, t / 0.8), y0 + 110)], fill=accent + (255,), width=4)
            for i, p in enumerate(points):
                yy, al = y0 + 140 + i * 52, a(0.6 + i * 0.35)
                slide = int(20 * (1 - al / 255))
                dl.ellipse([x + slide, yy + 13, x + 10 + slide, yy + 23], fill=accent + (al,))
                dl.text((x + 26 + slide, yy), p, font=f_point, fill=(205, 225, 240, al))
        img.alpha_composite(layer)
        return img

    def fast(now):
        # once every line has faded in, the text never changes: draw it once, then only redraw the reactor
        if not started:
            started.append(now)
        t = now - started[0]
        if t < settle:
            return draw(now)
        if not cache:
            cache.append(draw(started[0] + settle))
        img = cache[0].copy()
        orb = layers["base"].copy()
        orb.alpha_composite(layers["dashes"].rotate(t * 25, resample=Image.BICUBIC))
        orb.alpha_composite(layers["arcs"].rotate(-t * 60, resample=Image.BICUBIC))
        k = 1 + 0.05 * np.sin(t * 3)
        cs = int(S * k)
        core = layers["core"].resize((cs, cs), Image.BILINEAR)
        off = (cs - S) // 2
        orb.alpha_composite(core.crop((off, off, off + S, off + S)) if cs > S else core, dest=(0, 0) if cs > S else (-off, -off))
        ox = 120 if not big else (VW - S) // 2
        oy = (VH - S) // 2 if not big else 90
        img.paste(bg.crop((ox, oy, ox + S, oy + S)), (ox, oy))
        img.alpha_composite(orb, dest=(ox, oy))
        return img

    return fast


# ---------------------------------------------------------------- driving the live JARVIS

class Live:
    def __init__(self):
        from websockets.sync.client import connect
        self.ws = connect(BASE.replace("http", "ws") + "/ws", max_size=None)
        self.ws.recv()

    def ask(self, text: str, wait_extra: float = 0, timeout: float = 120) -> str:
        """Ask JARVIS out loud (its desktop voice answers and its orb shows it); returns once it has finished speaking."""
        self.ws.send(json.dumps({"type": "ask", "text": text, "id": int(time.time())}))
        end, reply, spoke = time.time() + timeout, "", False
        while time.time() < end:
            try:
                m = json.loads(self.ws.recv(timeout=max(0.1, end - time.time())))
            except TimeoutError:
                break
            if m.get("type") == "delta":
                reply += m.get("text", "")
            if m.get("type") == "native_state":
                spoke = spoke or m["state"] == "speaking"
                if spoke and m["state"] == "idle":
                    break
        time.sleep(wait_extra)
        return reply


def open_page(page: str) -> subprocess.Popen:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return subprocess.Popen([str(pyw if pyw.exists() else sys.executable), str(HERE / "app_window.py"), page], cwd=HERE)


def close_pages():
    import psutil
    for p in psutil.process_iter(["cmdline"]):
        if any("app_window.py" in str(c) for c in (p.info["cmdline"] or [])):
            p.kill()


def to_front(title: str, timeout: float = 25) -> bool:
    """Bring a JARVIS window to the front, maximised (Windows won't let a background program do it plainly)."""
    import ctypes
    u = ctypes.windll.user32
    end = time.time() + timeout
    while time.time() < end:
        h = u.FindWindowW(None, title)
        if h and u.IsWindowVisible(h):
            u.keybd_event(0x12, 0, 0, 0)  # a tap of Alt lets us take the foreground
            u.keybd_event(0x12, 0, 2, 0)
            u.ShowWindow(h, 3)            # maximised
            u.SetForegroundWindow(h)
            u.BringWindowToTop(h)
            return True
        time.sleep(0.4)
    return False


def shell(command: str):
    subprocess.run([str(Path(r"C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")), "-NoProfile", "-Command", command],
                   creationflags=0x08000000, timeout=20)


class Quiet:
    """Mute every other app (YouTube, music...) while recording, then put each back as it was."""

    def __enter__(self):
        self.muted = []
        try:
            from pycaw.pycaw import AudioUtilities
            for sess in AudioUtilities.GetAllSessions():
                name = sess.Process.name().lower() if sess.Process else ""
                if name and name not in ("python.exe", "pythonw.exe"):
                    vol = sess.SimpleAudioVolume
                    if not vol.GetMute():
                        vol.SetMute(1, None)
                        self.muted.append(vol)
        except Exception as exc:
            print("Couldn't mute other apps:", exc)
        return self

    def __exit__(self, *exc):
        for vol in self.muted:
            try:
                vol.SetMute(0, None)
            except Exception:
                pass


# ---------------------------------------------------------------- the film

def main():
    import tempfile
    if "--from-jarvis" in sys.argv:
        time.sleep(9)  # let JARVIS finish saying it's starting
    print("Getting ready...")
    narr = Narrator()
    title = make_card("J.A.R.V.I.S.", CYAN, ["Just A Rather Very Intelligent System", "built by Rudra"], big=True)
    cards = [(make_card(t, a, pts), line) for t, a, pts, line in POWERS]
    outro = make_card("ALWAYS ON.", CYAN, ["J.A.R.V.I.S.", "Built by Rudra"], big=True)
    lines = {k: narr.clip(v) for k, v in {
        "hello": "Hello. I'm JARVIS, the personal AI that Rudra built from scratch. I don't live in a browser tab. "
                 "I live inside his PC, and I can see, hear, think, remember, and act. Allow me to show you.",
        "brain": "This is my neural brain. Every document, note, project and memory, mapped and connected.",
        "visual": "Now, something more visual.",
        "reactor": "An arc reactor, designed and assembled from scratch, in a few seconds.",
        "bye": "That's me. Always on, always learning. Rudra built me. Imagine what he builds next.",
        **{f"p{i}": line for i, (_, line) in enumerate(cards)}}.items()}
    work = Path(tempfile.mkdtemp(prefix="jarvis_intro_"))
    live_mp4 = work / "live.mp4"

    # 1) the live part: only this needs the screen (about two minutes)
    live = Live()
    close_pages()
    shell("(New-Object -ComObject Shell.Application).MinimizeAll()")  # a clean stage: nothing private on screen
    time.sleep(1.5)
    with Quiet():
        open_page("/")
        to_front("JARVIS")
        time.sleep(6)  # page loads and the brain graph settles before the camera rolls
        rec = Recorder(live_mp4)
        rec.start()
        print("Recording the live part.")
        time.sleep(1.5)
        narr.play(lines["brain"])
        time.sleep(1.5)
        live.ask("Rudra's friend is watching a video about you. Introduce yourself to them in two short witty sentences, "
                 "in character, no lists.", wait_extra=1.5)
        narr.play(lines["visual"])
        threading.Thread(target=to_front, args=("JARVIS Forge", 90), daemon=True).start()
        live.ask("Build me a detailed arc reactor in the Forge.")
        to_front("JARVIS Forge", 5)
        time.sleep(26)  # let it assemble on screen
        narr.play(lines["reactor"])
        time.sleep(2)
        rec.finish()
    close_pages()
    shell("(New-Object -ComObject Shell.Application).UndoMinimizeALL()")  # everything back where it was
    print("Live part done - the PC is yours again. Rendering the title cards...")

    # 2) the cards, rendered offline at a perfect 30 fps
    parts = [work / "title.mp4", live_mp4]
    render_card(parts[0], title, lines["hello"])
    for i, (card_fn, _) in enumerate(cards):
        p = work / f"card{i:02d}.mp4"
        render_card(p, card_fn, lines[f"p{i}"])
        parts.append(p)
    parts.append(work / "outro.mp4")
    render_card(parts[-1], outro, lines["bye"], pad=1.2)

    # 3) one file
    join(parts, OUT)
    import shutil
    shutil.rmtree(work, ignore_errors=True)
    print(f"Saved: {OUT}")


if __name__ == "__main__":
    main()
