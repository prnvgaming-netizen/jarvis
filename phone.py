"""JARVIS phone link: control an Android phone over Wi-Fi with adb (Wireless debugging).

Plain functions (no Claude code here); server.py wraps them as tools.
Setup on the phone: Settings > About phone > tap "Build number" 7 times, then
Settings > Developer options > Wireless debugging ON > "Pair device with pairing code",
and type the IP:port + 6-digit code into JARVIS Settings > Phone.
"""

import base64
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_adb() -> str | None:
    for p in (os.environ.get("JARVIS_ADB"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
              Path(__file__).parent / "tools" / "platform-tools" / "adb.exe",
              shutil.which("adb")):
        if p and Path(p).exists():
            return str(p)
    return None


def sh_quote(s: str) -> str:
    """Quote for the phone's /system/bin/sh."""
    return "'" + str(s).replace("'", "'\\''") + "'"


# Common apps -> package names (adb can't read app labels, so popular ones are listed here).
APPS = {
    "whatsapp": "com.whatsapp", "whatsapp business": "com.whatsapp.w4b", "youtube": "com.google.android.youtube",
    "instagram": "com.instagram.android", "chrome": "com.android.chrome", "maps": "com.google.android.apps.maps",
    "google maps": "com.google.android.apps.maps", "spotify": "com.spotify.music", "gmail": "com.google.android.gm",
    "telegram": "org.telegram.messenger", "play store": "com.android.vending", "photos": "com.google.android.apps.photos",
    "gallery": "com.google.android.apps.photos", "messages": "com.google.android.apps.messaging",
    "contacts": "com.google.android.contacts", "calendar": "com.google.android.calendar", "drive": "com.google.android.apps.docs",
    "youtube music": "com.google.android.apps.youtube.music", "snapchat": "com.snapchat.android", "facebook": "com.facebook.katana",
    "twitter": "com.twitter.android", "x": "com.twitter.android", "linkedin": "com.linkedin.android", "netflix": "com.netflix.mediaclient",
    "prime video": "com.amazon.avod.thirdpartyclient", "amazon": "in.amazon.mShop.android.shopping", "flipkart": "com.flipkart.android",
    "swiggy": "in.swiggy.android", "zomato": "com.application.zomato", "uber": "com.ubercab", "ola": "com.olacabs.customer",
    "phonepe": "com.phonepe.app", "paytm": "net.one97.paytm", "google pay": "com.google.android.apps.nbu.paisa.user",
    "gpay": "com.google.android.apps.nbu.paisa.user", "discord": "com.discord", "clock": "com.google.android.deskclock",
    "calculator": "com.google.android.calculator", "files": "com.google.android.apps.nbu.files", "keep": "com.google.android.keep",
    "chatgpt": "com.openai.chatgpt", "claude": "com.anthropic.claude", "hotstar": "in.startv.hotstar", "jiocinema": "com.jio.media.ondemand",
}
INTENTS = {  # things better opened with an intent than a package
    "camera": "-a android.media.action.STILL_IMAGE_CAMERA", "settings": "-a android.settings.SETTINGS",
    "phone": "-a android.intent.action.DIAL", "dialer": "-a android.intent.action.DIAL",
    "wifi settings": "-a android.settings.WIFI_SETTINGS", "bluetooth settings": "-a android.settings.BLUETOOTH_SETTINGS",
    "battery settings": "-a android.intent.action.POWER_USAGE_SUMMARY",
}
KEYS = {"home": 3, "back": 4, "recents": 187, "app_switch": 187, "power": 26, "volume_up": 24, "volume_down": 25,
        "mute": 164, "enter": 66, "delete": 67, "backspace": 67, "tab": 61, "search": 84, "play_pause": 85,
        "next": 87, "previous": 88, "lock": 223, "sleep": 223, "wake": 224, "camera": 27, "menu": 82}
DIALERS = ("dialer", "incallui", "telecom", "phone", "contacts")
SEND_WORDS = ("send", "send message", "send sms", "sms")


class PhoneError(Exception):
    pass


class Phone:
    def __init__(self, data_dir: Path, name: str = "phone", only_own: bool = False, missing: str = ""):
        """only_own: use just the device at state["address"] (the TV); otherwise any device except
        the hosts in exclude_hosts() (so the phone link never grabs the TV)."""
        self.file = data_dir / f"{name}.json"
        self.only_own = only_own
        self.exclude_hosts = lambda: ()
        self.missing = missing or ("No phone connected. Turn on Wireless debugging on the phone (same Wi-Fi as the PC); "
                                   "first-time setup is in JARVIS Settings > Phone.")
        try:
            self.state = json.loads(self.file.read_text(encoding="utf-8"))
        except Exception:
            self.state = {}
        self.adb = find_adb()
        self.serial: str | None = None
        self.model = ""
        self.error = "" if self.adb else "adb not found (install Android platform-tools)"
        self.scale = 1.0  # screen pixels per screenshot pixel, from the last look
        self.lock = threading.Lock()

    def save(self):
        self.file.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    # ---------------------------------------------------------- adb plumbing

    def _adb(self, *args, timeout=20, device=True, binary=False):
        if not self.adb:
            raise PhoneError("adb isn't installed on this PC.")
        cmd = [self.adb] + (["-s", self.serial] if device and self.serial else []) + [str(a) for a in args]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise PhoneError("The phone didn't respond in time.")
        out = r.stdout if binary else r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
        return r.returncode, out

    def shell(self, command: str, timeout=20) -> str:
        self.require()
        code, out = self._adb("shell", command, timeout=timeout)
        if code != 0 and re.search(r"error: (device offline|closed|no devices)|device '.*' not found", out):
            self.serial = None
            raise PhoneError("Lost the connection to the phone.")
        return out.strip()

    def require(self):
        if not self.serial:
            self.refresh()
        if not self.serial:
            raise PhoneError(self.missing)

    def mine(self, serial: str) -> bool:
        if self.only_own:
            return serial == self.state.get("address")
        return serial.split(":")[0] not in self.exclude_hosts()

    def devices(self) -> list[tuple[str, str]]:
        _, out = self._adb("devices", device=False, timeout=10)
        return [tuple(l.split()[:2]) for l in out.splitlines()[1:] if len(l.split()) >= 2]

    def refresh(self) -> bool:
        """Pick the connected phone; reconnect to a known one if needed."""
        if not self.adb:
            return False
        with self.lock:
            try:
                ready = [s for s, st in self.devices() if st == "device" and self.mine(s)]
                if not ready:
                    self.reconnect()
                    ready = [s for s, st in self.devices() if st == "device" and self.mine(s)]
            except PhoneError as exc:
                self.error, self.serial = str(exc), None
                return False
            if not ready:
                self.serial = None
                return False
            pref = self.state.get("address")
            new = pref if pref in ready else ready[0]
            if new != self.serial:
                self.serial = new
                _, m = self._adb("shell", "getprop ro.product.manufacturer; getprop ro.product.model", timeout=10)
                self.model = " ".join(w.strip().title() if w.strip().islower() else w.strip() for w in m.splitlines() if w.strip())
            self.error = ""
            return True

    def reconnect(self):
        """Wireless debugging changes port every time; find it with mDNS, else try the last address."""
        found = []
        if not self.only_own:
            _, out = self._adb("mdns", "services", device=False, timeout=8)
            found = [a for a in re.findall(r"_adb-tls-connect\._tcp\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)", out)
                     if a.split(":")[0] not in self.exclude_hosts()]
        for addr in found + ([self.state["address"]] if self.state.get("address") else []):
            _, res = self._adb("connect", addr, device=False, timeout=8)
            if "connected to" in res:
                self.state["address"] = addr
                self.save()
                return

    def pair(self, host_port: str, code: str) -> str:
        host_port, code = host_port.strip(), re.sub(r"\D", "", code)
        if not re.fullmatch(r"[\w.\-\[\]:]+:\d+", host_port) or len(code) != 6:
            return "Enter the IP address and port (like 192.168.1.5:37123) and the 6-digit code shown on the phone."
        _, out = self._adb("pair", host_port, code, device=False, timeout=25)
        if "Successfully paired" not in out:
            return "Pairing failed: " + (out.strip().splitlines() or ["no answer"])[-1]
        self.state["paired_host"] = host_port.rsplit(":", 1)[0]
        self.save()
        for _ in range(6):  # the phone advertises its connect port right after pairing
            self.serial = None
            if self.refresh():
                return f"Paired and connected to {self.model or 'your phone'}."
            time.sleep(1.5)
        return ("Paired. Now connect: type the IP address & port shown at the top of the Wireless debugging "
                "screen (not the pairing one).")

    def connect(self, host_port: str) -> str:
        _, out = self._adb("connect", host_port.strip(), device=False, timeout=12)
        if "connected to" not in out:
            return "Couldn't connect: " + out.strip()
        self.state["address"] = host_port.strip()
        self.save()
        self.serial = None
        self.refresh()
        return f"Connected to {self.model or 'your phone'}."

    def disconnect(self) -> str:
        if self.serial:
            self._adb("disconnect", self.serial, device=False, timeout=8)
        self.state.pop("address", None)
        self.save()
        self.serial, self.model = None, ""
        return "Disconnected."

    def status(self) -> dict:
        return {"adb": bool(self.adb), "connected": bool(self.serial), "model": self.model,
                "address": self.serial or self.state.get("address", ""), "error": self.error,
                "paired_before": bool(self.state.get("paired_host") or self.state.get("address"))}

    # ---------------------------------------------------------- reading

    def info(self) -> str:
        out = self.shell("dumpsys battery | grep -E 'level|AC powered|USB powered|Wireless powered|temperature'; "
                         "getprop ro.build.version.release; "
                         "dumpsys wifi | grep -m1 'mWifiInfo' ; df -h /data | tail -1")
        lines = out.splitlines()
        level = next((l.split(":")[1].strip() for l in lines if l.strip().startswith("level")), "?")
        charging = any(l.split(":")[1].strip() == "true" for l in lines if "powered" in l)
        temp = next((int(l.split(":")[1]) / 10 for l in lines if "temperature" in l and l.split(":")[1].strip().isdigit()), None)
        android = next((l.strip() for l in lines if re.fullmatch(r"\d+(\.\d+)*", l.strip())), "?")
        ssid = re.search(r'SSID: "?([^",]+)', out)
        disk = next((l.split() for l in lines if l.startswith("/") or "/data" in l), None)
        parts = [f"{self.model or 'Phone'} (Android {android})", f"battery {level}%" + (" and charging" if charging else "")]
        if temp:
            parts.append(f"battery temperature {temp:.0f}°C")
        if ssid:
            parts.append(f"Wi-Fi {ssid.group(1)}")
        if disk and len(disk) >= 5:
            parts.append(f"storage {disk[4]} used, {disk[3]} free")
        st = self.call_state()
        if st["state"] != "idle":
            parts.append(f"call: {st['state']}" + (f" ({st['who']})" if st["who"] else ""))
        return ", ".join(parts) + "."

    def is_locked(self) -> bool:
        out = self.shell("dumpsys window | grep -E 'mDreamingLockscreen|isKeyguardShowing|mShowingLockscreen|KeyguardShowing'")
        return bool(re.search(r"(mDreamingLockscreen|isKeyguardShowing|mShowingLockscreen|KeyguardShowing)=true", out))

    def screenshot_b64(self, max_side=1400) -> tuple[str, str]:
        from PIL import Image
        self.require()
        code, png = self._adb("exec-out", "screencap", "-p", binary=True, timeout=20)
        if not png.startswith(b"\x89PNG"):
            raise PhoneError("Couldn't capture the phone screen (is it on?).")
        img = Image.open(io.BytesIO(png)).convert("RGB")
        w, h = img.size
        self.scale = max(1.0, max(w, h) / max_side)
        if self.scale > 1:
            img = img.resize((round(w / self.scale), round(h / self.scale)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        note = (f"Phone screen ({img.size[0]}x{img.size[1]} image). To tap something, prefer phone_tap with its text; "
                f"x/y for phone_tap are in this image's pixels.")
        if self.is_locked():
            note += " The phone is LOCKED - ask the user to unlock it; never try to enter a PIN or password."
        return base64.b64encode(buf.getvalue()).decode(), note

    def ui_elements(self) -> list[dict]:
        """Everything on screen with text or a description, from uiautomator."""
        out = self.shell("uiautomator dump /sdcard/jarvis_ui.xml >/dev/null 2>&1; cat /sdcard/jarvis_ui.xml; rm /sdcard/jarvis_ui.xml", timeout=25)
        start = out.find("<?xml")
        if start < 0:
            raise PhoneError("Couldn't read the phone's screen layout (it may be locked or showing a protected app).")
        root = ET.fromstring(out[start:out.rfind(">") + 1])
        items = []
        for n in root.iter("node"):
            text, desc = n.get("text", "").strip(), n.get("content-desc", "").strip()
            rid = n.get("resource-id", "").rsplit("/", 1)[-1]
            m = re.findall(r"\d+", n.get("bounds", ""))
            if len(m) != 4 or not (text or desc or n.get("clickable") == "true" and rid):
                continue
            x1, y1, x2, y2 = map(int, m)
            if x2 <= x1 or y2 <= y1:
                continue
            items.append({"text": text, "desc": desc, "id": rid, "cls": n.get("class", "").rsplit(".", 1)[-1],
                          "clickable": n.get("clickable") == "true", "focused": n.get("focused") == "true",
                          "password": n.get("password") == "true", "editable": "EditText" in n.get("class", ""),
                          "x": (x1 + x2) // 2, "y": (y1 + y2) // 2, "pkg": n.get("package", "")})
        return items

    def describe_screen(self) -> str:
        items = self.ui_elements()
        if not items:
            return "Nothing readable on screen."
        app = max({i["pkg"] for i in items}, key=lambda p: sum(i["pkg"] == p for i in items))
        lines = [f"Foreground app: {app}. On screen (x,y in screen pixels):"]
        for i in items[:120]:
            label = i["text"] or i["desc"] or i["id"]
            kind = "field" if i["editable"] else "button" if i["clickable"] else "text"
            lines.append(f"- {kind} “{label[:80]}” at {i['x']},{i['y']}" + (" (password)" if i["password"] else ""))
        return "\n".join(lines)

    def notifications(self) -> str:
        out = self.shell("dumpsys notification --noredact", timeout=25)
        seen, rows = set(), []
        for block in out.split("NotificationRecord(")[1:]:
            pkg = re.search(r"pkg=(\S+)", block)
            title = re.search(r"android\.title=\w+ \((.*?)\)\n", block)
            text = re.search(r"android\.(?:bigText|text)=\w+ \((.*?)\)\n", block, re.S)
            if not pkg or not (title or text):
                continue
            app = pkg.group(1).rsplit(".", 1)[-1]
            item = (app, title.group(1) if title else "", (text.group(1) if text else "")[:200])
            if item in seen or app in ("android", "systemui") or item[1] in ("", "null") and item[2] in ("", "null"):
                continue
            seen.add(item)
            rows.append(f"- {item[0]}: {item[1]}" + (f" — {item[2]}" if item[2] and item[2] != "null" else ""))
        return "Notifications on the phone:\n" + "\n".join(rows[:40]) if rows else "No notifications on the phone."

    def contacts(self, query: str = "") -> list[tuple[str, str]]:
        out = self.shell("content query --uri content://com.android.contacts/data/phones --projection display_name:data1", timeout=25)
        rows = re.findall(r"display_name=(.*?), data1=(.*)", out)
        rows = sorted({(n.strip(), re.sub(r"[^\d+]", "", p)) for n, p in rows})
        if query:
            q = query.lower()
            exact = [r for r in rows if q in r[0].lower()]
            if exact:
                return exact
            names = difflib.get_close_matches(q, [r[0].lower() for r in rows], n=5, cutoff=0.6)
            return [r for r in rows if r[0].lower() in names]
        return rows

    def number_for(self, who: str) -> tuple[str, str]:
        if re.fullmatch(r"[\d+\-\s()]{3,}", who.strip()):
            return who.strip(), re.sub(r"[^\d+]", "", who)
        matches = self.contacts(who)
        if not matches:
            raise PhoneError(f"No contact called “{who}” on the phone.")
        names = {n for n, _ in matches}
        if len(names) > 1:
            raise PhoneError("Several contacts match: " + ", ".join(sorted(names)[:6]) + ". Which one?")
        return matches[0]

    def sms_inbox(self, count: int = 10) -> str:
        out = self.shell(f"content query --uri content://sms/inbox --projection address:body:date --sort 'date DESC' | head -n {int(count)}")
        rows = re.findall(r"address=(.*?), body=(.*), date=(\d+)", out)
        if not rows:
            return "Couldn't read SMS on this phone (Android may block it); use phone_notifications or look at the Messages app." \
                if "Error" in out or "Exception" in out else "No text messages."
        names = {p: n for n, p in self.contacts()}
        return "Latest texts:\n" + "\n".join(
            f"- {time.strftime('%d %b %H:%M', time.localtime(int(d) / 1000))} {names.get(re.sub(r'[^\d+]', '', a), a)}: {b[:200]}"
            for a, b, d in rows)

    def call_state(self) -> dict:
        out = self.shell("dumpsys telephony.registry | grep -E 'mCallState|mCallIncomingNumber' | head -4")
        m = re.search(r"mCallState=(\d)", out)
        state = {"0": "idle", "1": "ringing", "2": "in call"}.get(m.group(1) if m else "0", "idle")
        num = re.search(r"mCallIncomingNumber=([+\d]+)", out)
        who = num.group(1) if num else ""
        if state != "idle":
            if who:
                names = {p[-10:]: n for n, p in self.contacts()}
                who = names.get(re.sub(r"\D", "", who)[-10:], who)
            else:  # newer Android hides the number from adb; the dialer's notification has the name
                notes = self.shell("dumpsys notification --noredact | grep -E 'pkg=|android.title='")
                cur = ""
                for l in notes.splitlines():
                    if "pkg=" in l:
                        cur = l
                    elif "android.title=" in l and any(d in cur for d in DIALERS):
                        t = re.search(r"android\.title=\w+ \((.*?)\)", l)
                        if t and t.group(1) not in ("null", ""):
                            who = t.group(1)
                            break
        return {"state": state, "who": who}

    # ---------------------------------------------------------- acting

    def tap(self, x=None, y=None, text: str = "") -> str:
        if text:
            items = self.ui_elements()
            t = text.lower().strip()
            hits = [i for i in items if t == (i["text"] or i["desc"]).lower()] or \
                   [i for i in items if t in (i["text"] + " " + i["desc"] + " " + i["id"]).lower()]
            if not hits:
                return f"Nothing called “{text}” on the phone screen. Use phone_screen to see what's there."
            hit = sorted(hits, key=lambda i: not i["clickable"])[0]
            self.shell(f"input tap {hit['x']} {hit['y']}")
            return f"Tapped “{hit['text'] or hit['desc'] or hit['id']}”."
        if x is None or y is None:
            return "Give text to tap, or x and y."
        sx, sy = round(float(x) * self.scale), round(float(y) * self.scale)
        self.shell(f"input tap {sx} {sy}")
        return f"Tapped at {sx},{sy}."

    def swipe(self, direction: str) -> str:
        size = re.search(r"(\d+)x(\d+)", self.shell("wm size"))
        w, h = (int(size.group(1)), int(size.group(2))) if size else (1080, 2400)
        cx, cy = w // 2, h // 2
        d = {"up": (cx, h * 3 // 4, cx, h // 4), "down": (cx, h // 4, cx, h * 3 // 4),
             "left": (w * 4 // 5, cy, w // 5, cy), "right": (w // 5, cy, w * 4 // 5, cy)}.get(direction)
        if direction == "notifications":
            self.shell("cmd statusbar expand-notifications")
            return "Opened the notification shade."
        if not d:
            return "direction must be up, down, left, right or notifications."
        self.shell("input swipe {} {} {} {} 300".format(*d))
        return f"Swiped {direction} (up = scroll down the page)."

    def type_text(self, text: str, submit: bool = False) -> str:
        focused = [i for i in self.ui_elements() if i["focused"]]
        if any(i["password"] for i in focused):
            return "Refused: the selected field is a password field. The user must type passwords themselves."
        if not text.isascii():
            return "The phone keyboard link can only type plain English characters (no emoji or other scripts)."
        for part in re.split(r"(\n)", text):
            if part == "\n":
                self.shell("input keyevent 66")
            elif part:
                self.shell("input text " + sh_quote(part.replace("%", "\\%").replace(" ", "%s")))
        if submit:
            self.shell("input keyevent 66")
        return "Typed it." + (" And pressed enter." if submit else "")

    def key(self, name: str) -> str:
        n = name.lower().strip().replace(" ", "_")
        if n not in KEYS:
            return "Unknown key. Options: " + ", ".join(KEYS)
        self.shell(f"input keyevent {KEYS[n]}")
        return f"Pressed {name}."

    def open(self, target: str) -> str:
        t = target.strip()
        if re.match(r"(https?://|www\.)|^[\w-]+\.(com|in|org|net|io|dev|co)(/|$)", t):
            url = t if t.startswith("http") else "https://" + t
            self.shell(f"am start -a android.intent.action.VIEW -d {sh_quote(url)}")
            return f"Opened {url} on the phone."
        key = t.lower()
        if key in INTENTS:
            self.shell(f"am start {INTENTS[key]}")
            return f"Opened {t} on the phone."
        pkgs = self.shell("pm list packages").replace("package:", "").split()
        pkg = APPS.get(key)
        if pkg not in pkgs:
            words = re.sub(r"[^a-z0-9]", "", key)
            cands = [p for p in pkgs if words and words in p.replace(".", "").replace("_", "").lower()]
            cands.sort(key=lambda p: (not p.endswith(words), len(p)))
            pkg = cands[0] if cands else None
        if not pkg:
            return f"Couldn't find an app called “{t}” on the phone."
        out = self.shell(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
        if "No activities found" in out:
            return f"{pkg} can't be opened directly."
        return f"Opened {t} on the phone."

    def call(self, who: str) -> str:
        name, number = self.number_for(who)
        self.shell(f"am start -a android.intent.action.CALL -d tel:{sh_quote(number)}")
        return f"Calling {name}" + (f" ({number})" if name != number else "") + " from the phone."

    def speaker_on(self) -> bool:
        """During a call, press the dialler's Speaker button (so JARVIS-answered calls are heard at the desk)."""
        for _ in range(3):
            time.sleep(1.0)
            try:
                hits = [i for i in self.ui_elements() if re.search(r"speaker", f"{i['text']} {i['desc']} {i['id']}", re.I)]
            except PhoneError:
                continue
            if hits:
                h = sorted(hits, key=lambda i: not i["clickable"])[0]
                self.shell(f"input tap {h['x']} {h['y']}")
                return True
        return False

    def notify(self, title: str, text: str) -> str:
        """Post a notification on the phone (shows up like any app's message)."""
        self.require()
        tag = f"jarvis{int(time.time()) % 100000}"
        out = self.shell(f"cmd notification post -S bigtext -t {sh_quote(title[:60])} {tag} {sh_quote(text[:900])}")
        if re.search(r"error|exception|unknown", out, re.I):
            raise PhoneError(f"The phone didn't accept the notification: {out[:120]}")
        return "Sent to your phone."

    def call_control(self, action: str) -> str:
        st = self.call_state()
        if action == "answer":
            if st["state"] != "ringing":
                return "The phone isn't ringing."
            self.shell("input keyevent 5")  # KEYCODE_CALL answers a ringing call
            time.sleep(1.2)
            if self.call_state()["state"] == "ringing":
                self.shell("input keyevent 79")  # headset button, for phones that ignore CALL
            return "Answered" + (f" the call from {st['who']}" if st["who"] else "") + ". Talk on the phone."
        if action in ("decline", "end"):
            if st["state"] == "idle":
                return "There's no call to end."
            self.shell("input keyevent 6")  # KEYCODE_ENDCALL
            return "Declined the call." if st["state"] == "ringing" else "Hung up."
        if action == "silence":
            self.shell("input keyevent 164")
            return "Silenced the ringer."
        return "action must be answer, decline, end or silence."

    def send_message(self, app: str, who: str, text: str) -> str:
        name, number = self.number_for(who)
        if app == "whatsapp":
            digits = re.sub(r"\D", "", number)
            if len(digits) == 10:
                digits = "91" + digits  # Indian number without country code
            from urllib.parse import quote
            self.shell(f"am start -a android.intent.action.VIEW -d {sh_quote(f'https://wa.me/{digits}?text={quote(text)}')}")
        else:
            self.shell(f"am start -a android.intent.action.SENDTO -d {sh_quote('smsto:' + number)} --es sms_body {sh_quote(text)}")
        for _ in range(8):  # wait for the chat to open, then press its Send button
            time.sleep(1)
            try:
                items = self.ui_elements()
            except PhoneError:
                continue
            send = [i for i in items if i["clickable"] or i["desc"]]
            send = [i for i in send if (i["desc"] or i["text"]).lower() in SEND_WORDS or i["id"] in ("send", "send_message_button_icon", "send_button")]
            if send:
                self.shell(f"input tap {send[0]['x']} {send[0]['y']}")
                return f"Sent to {name} on {'WhatsApp' if app == 'whatsapp' else 'SMS'}: “{text}”"
        return (f"Opened the {'WhatsApp' if app == 'whatsapp' else 'SMS'} chat with {name} with the message typed, "
                "but couldn't find the Send button - check the phone.")
