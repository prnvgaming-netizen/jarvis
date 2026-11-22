"""Microphone check for JARVIS.

Double-click mic_check.bat (or run: .venv\\Scripts\\python mic_check.py), then talk.
It shows a live level bar for every microphone, works out which one hears you,
and saves it as JARVIS's microphone (data/mic.json).
"""

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

MIC_FILE = Path(__file__).parent / "data" / "mic.json"
SECONDS = 12


def wasapi_inputs():
    apis = sd.query_hostapis()
    wasapi = next((i for i, a in enumerate(apis) if a["name"] == "Windows WASAPI"), None)
    return [(i, d) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0 and d["hostapi"] == wasapi]


def main():
    os.system("")  # turn on cursor movement in the Windows console for the live bars
    devices = wasapi_inputs()
    if not devices:
        print("No microphones found.")
        return
    levels = {i: 0.0 for i, _ in devices}
    peaks = {i: 0.0 for i, _ in devices}
    streams = []
    for i, d in devices:
        def cb(data, frames, t, status, i=i):
            rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
            levels[i] = rms
            peaks[i] = max(peaks[i], rms)
        try:
            s = sd.InputStream(device=i, channels=1, dtype="int16", samplerate=int(d["default_samplerate"]), callback=cb)
            s.start()
            streams.append(s)
        except Exception as exc:
            print(f"  (can't open {d['name']}: {exc})")

    print("\n  JARVIS microphone check")
    print("  Say \"Hello Jarvis\" a few times now, at normal volume...\n")
    names = {i: d["name"][:38] for i, d in devices}
    start = time.time()
    try:
        while time.time() - start < SECONDS:
            lines = []
            for i, _ in devices:
                bar = "#" * min(30, int(levels[i] / 60))
                lines.append(f"  {names[i]:38s} |{bar:30s}| {levels[i]:6.0f}")
            sys.stdout.write("\x1b[%dA" % len(lines) if time.time() - start > 0.15 else "")
            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
            time.sleep(0.15)
    finally:
        for s in streams:
            s.stop()
            s.close()

    best = max(peaks, key=peaks.get)
    print()
    for i, _ in devices:
        print(f"  {names[i]:38s} loudest: {peaks[i]:6.0f}")
    if peaks[best] < 150:
        print("\n  None of your microphones heard you.")
        print("  - Check the mic-mute key on your keyboard (often F8, with a light) is OFF.")
        print("  - Windows Settings > System > Sound > Input: pick your mic and use 'Test your microphone'.")
        print("  - Windows Settings > Privacy & security > Microphone: allow desktop apps.")
        return
    name = devices[[i for i, _ in devices].index(best)][1]["name"]
    MIC_FILE.write_text(json.dumps({"mic": name}, indent=2), encoding="utf-8")
    print(f"\n  Heard you best on: {name}")
    print("  Saved. JARVIS will listen on this microphone (it switches over within a few seconds).")


if __name__ == "__main__":
    main()
    if sys.stdin and sys.stdin.isatty():
        input("\n  Press Enter to close...")
