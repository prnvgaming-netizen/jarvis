"""JARVIS sentinel: a webcam guard that knows who it's looking at.

Modes (started and stopped by server.py; one JSON line per event on stdout):
  --mode sentry    armed after a delay. The owner's face -> "owner"; an enrolled person -> "visitor"; a stranger ->
                   "intruder" (+ an 8 s video clip); movement without a face -> "motion".
  --mode presence  "away" when the owner hasn't been seen for --away seconds, "back" when they return.
  --mode guardian  presence + sentry: arms itself when the owner leaves, disarms when the owner's face returns, and
                   while the owner is at the desk reports a stranger looking over their shoulder ("watcher").
  --enroll NAME    learn a face from ~6 s of webcam (look at the camera, turn your head a little), then exit.

Faces live in data/faces/<name>.npy (SFace embeddings); "owner" is the user. Recognition is OpenCV YuNet + SFace.
A live annotated frame is written to %TEMP%/jarvis_sentinel_live.jpg twice a second (outside OneDrive on purpose).
"""
import argparse
import collections
import ctypes
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent
SNAPS = HERE / "data" / "sentry"
FACES = HERE / "data" / "faces"
LIVE = Path(tempfile.gettempdir()) / "jarvis_sentinel_live.jpg"
MATCH = 0.40          # SFace cosine similarity: same person above this
CYAN, RED, GREEN, AMBER = (255, 220, 60), (60, 60, 255), (120, 220, 60), (40, 180, 255)


def emit(**kw):
    print(json.dumps(kw), flush=True)


def parent_alive(pid):
    if not pid:
        return True
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259


class Faces:
    def __init__(self):
        self.det = cv2.FaceDetectorYN.create(str(HERE / "models" / "face_detection_yunet.onnx"), "", (320, 240), 0.75, 0.3, 50)
        self.rec = cv2.FaceRecognizerSF.create(str(HERE / "models" / "face_recognition_sface.onnx"), "")
        self.known = {}
        FACES.mkdir(parents=True, exist_ok=True)
        for f in FACES.glob("*.npy"):
            try:
                self.known[f.stem] = np.load(f).astype(np.float32)
            except (OSError, ValueError):
                pass

    def detect(self, frame):
        h, w = frame.shape[:2]
        self.det.setInputSize((w, h))
        return self.det.detect(frame)[1]

    def feature(self, frame, face):
        return self.rec.feature(self.rec.alignCrop(frame, face)).astype(np.float32)

    def identify(self, feat):
        best, score = None, 0.0
        for name, feats in self.known.items():
            s = float(np.max((feats @ feat.T).ravel() / (np.linalg.norm(feats, axis=1) * np.linalg.norm(feat) + 1e-9)))
            if s > score:
                best, score = name, s
        return (best if score >= MATCH else None), score


def open_cam(index, hd):
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280 if hd else 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720 if hd else 480)
    return cap


def enroll(name, camera):
    cap = open_cam(camera, False)
    if not cap.isOpened():
        emit(error="Couldn't open the webcam.")
        return
    fx = Faces()
    feats, thumb, t_end, last = [], None, time.time() + 7, 0
    while time.time() < t_end and len(feats) < 24:
        ok, frame = cap.read()
        if not ok:
            continue
        faces = fx.detect(frame)
        if faces is None or len(faces) != 1 or faces[0][-1] < 0.85 or time.time() - last < 0.2:
            continue
        last = time.time()
        feats.append(fx.feature(frame, faces[0])[0])
        if thumb is None:
            x, y, w, h = [int(v) for v in faces[0][:4]]
            pad = int(0.25 * max(w, h))
            thumb = frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
    cap.release()
    if len(feats) < 5:
        emit(error="I couldn't see one clear face. Sit in good light, alone, facing the camera, and try again.")
        return
    f = FACES / f"{name}.npy"
    arr = np.array(feats, np.float32)
    if f.exists():
        arr = np.vstack([np.load(f), arr])[-80:]
    np.save(f, arr)
    if thumb is not None and thumb.size:
        cv2.imwrite(str(FACES / f"{name}.jpg"), cv2.resize(thumb, (160, int(160 * thumb.shape[0] / max(thumb.shape[1], 1)))))
    emit(enrolled=name, samples=len(feats))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["sentry", "presence", "guardian"], default="sentry")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--away", type=float, default=60)
    ap.add_argument("--arm", type=float, default=15)
    ap.add_argument("--parent", type=int, default=0)
    ap.add_argument("--enroll", default="")
    a = ap.parse_args()
    if a.enroll:
        return enroll(a.enroll, a.camera)

    cap = open_cam(a.camera, True)
    if not cap.isOpened():
        emit(error="Couldn't open the webcam (is another app, or hand control, using it?)")
        return
    fx = Faces()
    has_owner = "owner" in fx.known
    SNAPS.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    armed = a.mode == "sentry"
    armed_at = t0 + (a.arm if a.mode == "sentry" else 0)
    emit(event="started", mode=a.mode, armed_at=armed_at, owner_enrolled=has_owner, known=sorted(fx.known))

    bg = None
    last = collections.defaultdict(float)          # cooldowns per event key
    recent = collections.deque(maxlen=6)           # identity sets of recent frames
    owner_seen, present, owner_streak = time.time(), True, 0
    clip, clip_until, clip_for, live_t, check_t = None, 0.0, "", 0.0, time.time()

    def snapshot(frame, label):
        name = datetime.now().strftime("%Y%m%d-%H%M%S") + ".jpg"
        stamp = datetime.now().strftime("%d %b %Y %H:%M:%S") + "  JARVIS SENTRY  " + label
        img = frame.copy()
        cv2.putText(img, stamp, (12, img.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4)
        cv2.putText(img, stamp, (12, img.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (80, 230, 255), 2)
        cv2.imwrite(str(SNAPS / name), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return name

    while True:
        ok, frame = cap.read()
        now = time.time()
        if now - check_t > 3:
            check_t = now
            if not parent_alive(a.parent):
                break
        if not ok:
            time.sleep(0.2)
            continue
        view = cv2.resize(frame, (640, int(640 * frame.shape[0] / frame.shape[1])))
        sc = frame.shape[1] / 640

        # who is here?
        faces = fx.detect(view)
        people = []
        if faces is not None:
            for f in faces:
                name, score = fx.identify(fx.feature(view, f)) if fx.known else (None, 0.0)
                people.append((name, score, f))
        ids = {p[0] or "unknown" for p in people}
        recent.append(ids)
        stable = lambda who: sum(who in s for s in recent) >= 3
        owner_here = "owner" in ids if has_owner else bool(people)

        # annotate (for the live view, snapshots and clips)
        for name, score, f in people:
            x, y, w, h = [int(v * sc) for v in f[:4]]
            col = GREEN if name == "owner" else CYAN if name else RED
            label = ("YOU" if name == "owner" else name.upper()) if name else "UNKNOWN"
            cv2.rectangle(frame, (x, y), (x + w, y + h), col, 2)
            cv2.putText(frame, f"{label} {score:.2f}" if name else label, (x, max(18, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
        state = ("ARMED" if armed and now >= armed_at else "ARMING" if armed else "WATCHING")
        cv2.putText(frame, f"JARVIS {a.mode.upper()} - {state}", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                    RED if state == "ARMED" else AMBER, 2)

        # presence / guardian: is the owner at the desk?
        if a.mode in ("presence", "guardian"):
            owner_streak = owner_streak + 1 if owner_here else 0
            if owner_here:
                owner_seen = now
            if present and now - owner_seen > a.away:
                present = False
                emit(event="away", seconds=round(now - owner_seen))
                if a.mode == "guardian":
                    armed, armed_at = True, now + 3
            elif not present and owner_streak >= 2:
                present = True
                armed = False
                emit(event="back")
            # a stranger behind the owner
            if a.mode == "guardian" and present and has_owner and "owner" in ids and stable("unknown") \
                    and now - last["watcher"] > 120:
                last["watcher"] = now
                emit(event="watcher", file=snapshot(frame, "WATCHER"))

        # armed: react to whoever shows up
        if armed and now >= armed_at:
            if has_owner and stable("owner") and a.mode == "sentry":
                if now - last["owner"] > 30:
                    last["owner"] = now
                    emit(event="owner", file=snapshot(frame, "OWNER"))
            for name in [n for n in ids if n not in ("owner", "unknown")]:
                if stable(name) and now - last["v:" + name] > 120:
                    last["v:" + name] = now
                    emit(event="visitor", name=name, file=snapshot(frame, name.upper()))
            if stable("unknown") and now - last["intruder"] > 25:
                last["intruder"] = now
                snap = snapshot(frame, "INTRUDER")
                emit(event="intruder", file=snap, faces=len(people))
                if clip is None and now - last["clip"] > 60:
                    clip_for = snap
                    path = SNAPS / snap.replace(".jpg", ".webm")
                    clip = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"VP80"), 5, (960, 540))
                    clip_until, last["clip"] = now + 8, now
            # movement without any face
            gray = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(view, (320, 180)), cv2.COLOR_BGR2GRAY), (21, 21), 0).astype("float")
            if bg is None:
                bg = gray.copy()
            diff = cv2.absdiff(gray, bg)
            cv2.accumulateWeighted(gray, bg, 0.05)
            moving = cv2.countNonZero(cv2.threshold(diff.astype("uint8"), 25, 255, cv2.THRESH_BINARY)[1]) / diff.size
            if moving > 0.015 and not people and now - last["motion"] > 20 and now - last["intruder"] > 20:
                last["motion"] = now
                emit(event="motion", file=snapshot(frame, "MOTION"), motion=round(moving * 100, 1))
        else:
            bg = None

        if clip is not None:
            clip.write(cv2.resize(frame, (960, 540)))
            if now >= clip_until:
                clip.release()
                clip = None
                emit(event="clip", file=clip_for.replace(".jpg", ".webm"), snap=clip_for)

        if now - live_t > 0.5:
            live_t = now
            tmp = LIVE.with_suffix(".tmp.jpg")
            cv2.imwrite(str(tmp), cv2.resize(frame, (960, 540)), [cv2.IMWRITE_JPEG_QUALITY, 70])
            try:
                os.replace(tmp, LIVE)
            except OSError:
                pass
        time.sleep(0.08)
    if clip is not None:
        clip.release()
    cap.release()
    try:
        LIVE.unlink()
    except OSError:
        pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        emit(error=f"{type(exc).__name__}: {exc}")
        sys.exit(1)
