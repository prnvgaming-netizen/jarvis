"""Operator overlay: a click-through status bar + target ring, invisible to screen capture.

Reads JSON lines on stdin: {"text": "...", "step": 3} | {"ring": [x, y]} | {"state": "wait"|"run"|"done"} | {"quit": true}
"""

import ctypes
import json
import os
import sys
import threading
import tkinter as tk

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

user32 = ctypes.windll.user32
PARENT = int(sys.argv[1]) if len(sys.argv) > 1 else 0
GWL_EXSTYLE = -20
EX = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000 | 0x00000008  # layered, transparent, toolwindow, noactivate, topmost


def harden(win):
    win.update_idletasks()
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, user32.GetWindowLongW(hwnd, GWL_EXSTYLE) | EX)
    user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE: JARVIS never sees its own overlay


root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.attributes("-alpha", 0.92)
root.configure(bg="#03141f")
sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
W, H = min(1100, int(sw * 0.55)), 64
root.geometry(f"{W}x{H}+{(sw - W) // 2}+{sh - H - 110}")
frame = tk.Frame(root, bg="#03141f", highlightthickness=2, highlightbackground="#00d8f0")
frame.pack(fill="both", expand=True)
dot = tk.Label(frame, text="●", fg="#00d8f0", bg="#03141f", font=("Segoe UI", 18))
dot.pack(side="left", padx=(14, 6))
title = tk.Label(frame, text="JARVIS OPERATOR", fg="#00d8f0", bg="#03141f", font=("Segoe UI Semibold", 11))
title.pack(side="left", padx=(0, 12))
label = tk.Label(frame, text="Taking the wheel...", fg="#dcefff", bg="#03141f", font=("Segoe UI", 12), anchor="w")
label.pack(side="left", fill="x", expand=True)
hint = tk.Label(frame, text="move mouse or Ctrl+Alt+Q to stop", fg="#7f9bb3", bg="#03141f", font=("Segoe UI", 9))
hint.pack(side="right", padx=14)

R = 70
ring = tk.Toplevel(root)
ring.overrideredirect(True)
ring.attributes("-topmost", True)
ring.attributes("-transparentcolor", "#010101")
ring.configure(bg="#010101")
ring.geometry(f"{R}x{R}+-500+-500")
cv = tk.Canvas(ring, width=R, height=R, bg="#010101", highlightthickness=0)
cv.pack()
oval = cv.create_oval(6, 6, R - 6, R - 6, outline="#00e5ff", width=4)
cv.create_oval(R // 2 - 4, R // 2 - 4, R // 2 + 4, R // 2 + 4, fill="#00e5ff", outline="")

harden(root)
harden(ring)

COLORS = {"run": "#00d8f0", "think": "#a99bff", "wait": "#f5b942", "done": "#3ddc97", "fail": "#ff5d73"}
pulse = {"on": True, "k": 0}


def animate():
    pulse["k"] = (pulse["k"] + 1) % 20
    dot.configure(font=("Segoe UI", 16 + (pulse["k"] // 5) % 2 * 3))
    root.after(120, animate)


def show_ring(x, y):
    ring.geometry(f"{R}x{R}+{int(x) - R // 2}+{int(y) - R // 2}")
    ring.deiconify()
    root.after(900, lambda: ring.geometry(f"{R}x{R}+-500+-500"))


def handle(msg):
    if msg.get("quit"):
        root.destroy()
        return
    if "text" in msg:
        step = msg.get("step")
        label.configure(text=(f"Step {step} · " if step else "") + str(msg["text"])[:140])
    if "state" in msg:
        c = COLORS.get(msg["state"], "#00d8f0")
        dot.configure(fg=c)
        title.configure(fg=c)
        frame.configure(highlightbackground=c)
    if "ring" in msg:
        show_ring(*msg["ring"])


def reader():
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        root.after(0, handle, msg)
        if msg.get("quit"):
            break
    root.after(0, root.destroy)


def watchdog():
    if PARENT:
        try:
            import psutil
            if not psutil.pid_exists(PARENT):
                root.destroy()
                return
        except Exception:
            pass
    root.after(3000, watchdog)


threading.Thread(target=reader, daemon=True).start()
animate()
watchdog()
root.mainloop()
os._exit(0)
