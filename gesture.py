"""JARVIS gesture control: drive the Windows mouse with one hand in front of the webcam.

Started and stopped by server.py (tool gesture_control, or the HUD / Command Center buttons).
Prints one JSON line per event on stdout so the server can show what's happening.

Gestures (palm facing the camera):
  point (index finger up)          move the cursor
  pinch thumb + index              click; hold the pinch to drag
  point + touch thumb to middle    right-click
  index + middle up, move up/down  scroll
  fist                             clutch: freeze the cursor while you reposition your hand
  open palm, hold still 1 s        play / pause media
  open palm, quick swipe L / R     switch window (Alt+Tab / Alt+Shift+Tab)
"""
import argparse
import ctypes
import json
import math
import os
import sys
import time
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

HERE = Path(__file__).parent
user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels on scaled displays
except Exception:
    user32.SetProcessDPIAware()
SW, SH = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)

LEFTDOWN, LEFTUP, RIGHTDOWN, RIGHTUP, WHEEL = 0x0002, 0x0004, 0x0008, 0x0010, 0x0800
VK_ALT, VK_SHIFT, VK_TAB, VK_PLAY = 0x12, 0x10, 0x09, 0xB3


def emit(**kw):
    print(json.dumps(kw), flush=True)


def mouse(flag, data=0):
    user32.mouse_event(flag, 0, 0, data, 0)


def keys(*vks):
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, 2, 0)


class OneEuro:
    """Smooths jitter when the hand is still but stays responsive when it moves fast."""

    def __init__(self, min_cut=1.2, beta=0.02, d_cut=1.0):
        self.min_cut, self.beta, self.d_cut = min_cut, beta, d_cut
        self.x = self.dx = self.t = None

    @staticmethod
    def _a(cut, dt):
        r = 2 * math.pi * cut * dt
        return r / (r + 1)

    def __call__(self, x, t):
        if self.t is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        dx = (x - self.x) / dt
        self.dx += self._a(self.d_cut, dt) * (dx - self.dx)
        cut = self.min_cut + self.beta * abs(self.dx)
        self.x += self._a(cut, dt) * (x - self.x)
        self.t = t
        return self.x


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def fingers_up(lm):
    """index, middle, ring, pinky: tip above the middle joint."""
    return [lm[tip].y < lm[tip - 2].y for tip in (8, 12, 16, 20)]


def parent_alive(pid):
    if not pid:
        return True
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--parent", type=int, default=0)
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0)
    a = ap.parse_args()

    cap = cv2.VideoCapture(a.camera, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        emit(error="Couldn't open the webcam (is another app using it?)")
        return
    lmk = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(HERE / "models" / "hand_landmarker.task")),
        running_mode=vision.RunningMode.VIDEO, num_hands=1,
        min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.6, min_tracking_confidence=0.5))
    emit(event="started", screen=[SW, SH])

    fx, fy = OneEuro(), OneEuro()
    # active box in the (mirrored) camera frame that maps to the whole screen; smaller box = less arm movement
    span = 0.55 / max(0.4, min(a.speed, 2.5))
    bx0, by0 = 0.5 - span / 2, 0.42 - span * 0.42
    pinch = mid_pinch = dragging = False
    pinch_at = 0.0
    scroll_y = None
    palm_since, palm_pos, palm_fired = 0.0, None, 0.0
    trail = []  # (t, x) of the palm for swipes
    last_pose, frames, fps_t = "", 0, time.time()
    preview = not a.no_preview
    win = "JARVIS hand control (close to hide)"
    t0 = time.time()

    while True:
        ok, frame = cap.read()
        if not ok:
            time.sleep(0.05)
            continue
        frame = cv2.flip(frame, 1)
        now = time.time()
        frames += 1
        if now - fps_t >= 3:
            emit(fps=round(frames / (now - fps_t), 1))
            frames, fps_t = 0, now
            if not parent_alive(a.parent):
                break
        res = lmk.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
                                            data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), int((now - t0) * 1000))
        pose = "none"
        if res.hand_landmarks:
            lm = res.hand_landmarks[0]
            scale = max(dist(lm[0], lm[9]), 1e-3)
            up = fingers_up(lm)
            d_idx, d_mid = dist(lm[4], lm[8]) / scale, dist(lm[4], lm[12]) / scale
            # a fingertip curled into the palm (fist, resting thumb) must not count as a pinch
            idx_out = dist(lm[8], lm[0]) / scale > 0.95
            mid_out = dist(lm[12], lm[0]) / scale > 1.05
            # hysteresis so a pinch doesn't flicker on and off
            pinch = idx_out and d_idx < (0.42 if pinch else 0.30)
            new_mid = (not pinch) and mid_out and up[0] and d_mid < (0.40 if mid_pinch else 0.28)
            n_up = sum(up)
            if pinch:
                pose = "pinch"
            elif n_up == 0:
                pose = "fist"
            elif n_up == 4:
                pose = "palm"
            elif up[0] and up[1] and not up[2]:
                pose = "scroll"
            elif up[0]:
                pose = "point"

            # cursor follows the index knuckle: it stays put while the fingertips pinch
            ax, ay = lm[5].x, lm[5].y
            if pose in ("point", "pinch"):
                sx = min(max((ax - bx0) / span, 0), 1) * (SW - 1)
                sy = min(max((ay - by0) / (span * 0.75), 0), 1) * (SH - 1)
                user32.SetCursorPos(int(fx(sx, now)), int(fy(sy, now)))
            else:
                fx.t = fy.t = None  # re-anchor smoothly after a clutch

            # left click / drag
            if pose == "pinch" and pinch_at == 0.0:
                pinch_at = now
            if pose == "pinch" and not dragging and now - pinch_at > 0.45:
                mouse(LEFTDOWN)
                dragging = True
                emit(event="drag")
            if pose != "pinch" and pinch_at:
                if dragging:
                    mouse(LEFTUP)
                    dragging = False
                elif now - pinch_at < 0.45:
                    mouse(LEFTDOWN)
                    mouse(LEFTUP)
                    emit(event="click")
                pinch_at = 0.0

            # right click on the rising edge of a thumb+middle pinch
            if new_mid and not mid_pinch:
                mouse(RIGHTDOWN)
                mouse(RIGHTUP)
                emit(event="right-click")
            mid_pinch = new_mid

            # scroll
            if pose == "scroll":
                if scroll_y is not None:
                    dy = (scroll_y - ay) * 4000
                    if abs(dy) >= 40:
                        mouse(WHEEL, int(dy))
                        scroll_y = ay
                else:
                    scroll_y = ay
            else:
                scroll_y = None

            # open palm: hold still = play/pause, quick swipe = switch window
            if pose == "palm":
                trail.append((now, lm[9].x))
                trail = [p for p in trail if now - p[0] < 0.35]
                swing = trail[-1][1] - trail[0][1] if len(trail) > 2 else 0
                if abs(swing) > 0.22 and now - palm_fired > 1.0:
                    if swing > 0:
                        keys(VK_ALT, VK_TAB)
                    else:
                        keys(VK_ALT, VK_SHIFT, VK_TAB)
                    emit(event="swipe " + ("right" if swing > 0 else "left"))
                    palm_fired, palm_since, trail = now, now, []
                if palm_pos is None or dist(lm[9], palm_pos) > 0.05:
                    palm_since, palm_pos = now, lm[9]
                elif now - palm_since > 1.0 and now - palm_fired > 2.0:
                    keys(VK_PLAY)
                    emit(event="play/pause")
                    palm_fired = now
            else:
                trail, palm_pos = [], None
        else:
            if dragging:
                mouse(LEFTUP)
                dragging = False
            pinch_at, scroll_y, trail, palm_pos = 0.0, None, [], None
            fx.t = fy.t = None
        if pose != last_pose:
            emit(pose=pose)
            last_pose = pose

        if preview:
            h, w = frame.shape[:2]
            cv2.rectangle(frame, (int(bx0 * w), int(by0 * h)), (int((bx0 + span) * w), int((by0 + span * 0.75) * h)),
                          (255, 200, 0), 1)
            if res.hand_landmarks:
                for p in res.hand_landmarks[0]:
                    cv2.circle(frame, (int(p.x * w), int(p.y * h)), 3, (255, 230, 80), -1)
            cv2.putText(frame, pose.upper(), (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 230, 80), 2)
            small = cv2.resize(frame, (320, 240))
            cv2.imshow(win, small)
            cv2.setWindowProperty(win, cv2.WND_PROP_TOPMOST, 1)
            cv2.waitKey(1)
            try:
                if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                    preview = False
                    cv2.destroyAllWindows()
            except cv2.error:
                preview = False
    if dragging:
        mouse(LEFTUP)
    cap.release()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        emit(error=f"{type(exc).__name__}: {exc}")
        sys.exit(1)
