"""JARVIS mood sense: glances at the webcam now and then and estimates tired / stressed / happy.

Runs as a child process (python mood.py --parent PID). Every --every seconds it opens the camera for ~3 s,
analyses ~20 frames and prints one JSON line:
  {"type": "mood", "present": true, "tired": 0.0-1.0, "happy": 0.0-1.0, "stressed": 0.0-1.0, "frames": n}
Heuristics only (no recording, nothing saved): eyes not found on a visible face -> eyes closed/droopy,
face drifting low/tilted -> slumping, smile detector -> happy, little smiling + tight face + leaning in -> stress.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent
ap = argparse.ArgumentParser()
ap.add_argument("--parent", type=int, default=0)
ap.add_argument("--every", type=float, default=20.0)
ap.add_argument("--camera", type=int, default=0)
args = ap.parse_args()

face_net = cv2.FaceDetectorYN.create(str(HERE / "models" / "face_detection_yunet.onnx"), "", (320, 240), 0.7)
eyes = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye_tree_eyeglasses.xml")
smile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_smile.xml")


def parent_alive() -> bool:
    if not args.parent:
        return True
    try:
        import psutil
        return psutil.pid_exists(args.parent)
    except Exception:
        return True


def emit(**d):
    print(json.dumps(d), flush=True)


def glance() -> dict:
    cap = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    if not cap.isOpened():
        return {"type": "error", "error": "camera unavailable"}
    seen = closed = smiles = 0
    lows, sizes, frames = [], [], 0
    t0 = time.time()
    try:
        for _ in range(8):  # let exposure settle
            cap.read()
        while time.time() - t0 < 3.5:
            ok, img = cap.read()
            if not ok:
                break
            frames += 1
            h, w = img.shape[:2]
            if img.mean() < 25:  # too dark to judge
                continue
            face_net.setInputSize((w, h))
            _, faces = face_net.detect(img)
            if faces is None or not len(faces):
                continue
            x, y, fw, fh = [int(v) for v in faces[0][:4]]
            x, y = max(0, x), max(0, y)
            seen += 1
            lows.append((y + fh / 2) / h)
            sizes.append(fw / w)
            gray = cv2.cvtColor(img[y:y + fh, x:x + fw], cv2.COLOR_BGR2GRAY)
            if gray.size == 0:
                continue
            gray = cv2.equalizeHist(gray)
            top = gray[: int(fh * 0.55)]
            bot = gray[int(fh * 0.55):]
            e = eyes.detectMultiScale(top, 1.1, 6, minSize=(max(8, fw // 10), max(8, fw // 10)))
            if len(e) == 0:
                closed += 1
            s = smile.detectMultiScale(bot, 1.6, 22, minSize=(max(10, fw // 4), max(8, fh // 10)))
            if len(s):
                smiles += 1
    finally:
        cap.release()
    if seen < 3:
        return {"type": "mood", "present": False, "frames": frames}
    eyes_closed = closed / seen
    low = float(np.mean(lows))          # 0.5 = centred; > 0.62 = slumped low in frame
    lean = float(np.mean(sizes))        # bigger face = leaning in towards the screen
    happy = smiles / seen
    tired = min(1.0, eyes_closed * 0.8 + max(0.0, low - 0.58) * 2.0)
    stressed = min(1.0, max(0.0, lean - 0.32) * 2.5 + (0.25 if happy < 0.05 else 0) + (0.2 if eyes_closed < 0.1 else 0))
    return {"type": "mood", "present": True, "tired": round(tired, 2), "happy": round(happy, 2),
            "stressed": round(stressed, 2), "frames": frames}


emit(type="started")
while parent_alive():
    try:
        emit(**glance())
    except Exception as exc:
        emit(type="error", error=str(exc)[:200])
    for _ in range(int(args.every * 2)):
        if not parent_alive():
            break
        time.sleep(0.5)
os._exit(0)
