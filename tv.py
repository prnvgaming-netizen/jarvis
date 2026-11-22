"""JARVIS TV link: control a Sony Bravia over the home network (Sony's IP Control REST API).

Plain functions (no Claude code here); server.py wraps them as tools.
Setup on the TV: Settings > Network & Internet > Home network > IP control >
Authentication "Normal and Pre-Shared Key", set a Pre-Shared Key, and turn on
Remote start (so it can be switched on from standby). Then enter the key in
JARVIS Settings > TV.
"""

import difflib
import json
import re
import socket
import time
import urllib.parse
import urllib.request
from pathlib import Path

from phone import Phone, PhoneError, sh_quote

SSDP_TARGET = "urn:schemas-sony-com:service:ScalarWebAPI:1"
DIAL_TARGET = "urn:dial-multiscreen-org:service:dial:1"
YOUTUBE_TV = "com.google.android.youtube.tv"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/130.0 Safari/537.36")
IRCC_BODY = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
             's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
             '<u:X_SendIRCC xmlns:u="urn:schemas-sony-com:service:IRCC:1"><IRCCCode>{}</IRCCCode>'
             '</u:X_SendIRCC></s:Body></s:Envelope>')
# Friendly names -> Sony remote button names (from getRemoteControllerInfo).
KEY_ALIASES = {"ok": "Confirm", "select": "Confirm", "enter": "Confirm", "back": "Return", "menu": "Options",
               "power": "TvPower", "off": "PowerOff", "info": "Display", "guide": "GGuide", "source": "Input",
               "rewind": "Rewind", "fast_forward": "Forward", "previous": "Prev", "subtitles": "SubTitle",
               "channel_up": "ChannelUp", "channel_down": "ChannelDown", "volume_up": "VolumeUp",
               "volume_down": "VolumeDown", "settings": "ActionMenu", "assistant": "GooglePlay"}


class TVError(Exception):
    pass


def ssdp(target: str, timeout=3.0) -> list[tuple[str, str]]:
    """(ip, LOCATION header) of every device on the network answering for this service type."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
           f"MX: 2\r\nST: {target}\r\n\r\n").encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.settimeout(0.5)
    found, end = [], time.time() + timeout
    try:
        for _ in range(2):
            s.sendto(msg, ("239.255.255.250", 1900))
        while time.time() < end:
            try:
                data, (ip, _) = s.recvfrom(2048)
                loc = re.search(rb"(?im)^location:\s*(\S+)", data)
                item = (ip, loc.group(1).decode() if loc else "")
                if item not in found:
                    found.append(item)
            except socket.timeout:
                pass
    finally:
        s.close()
    return found


def discover(timeout=3.0) -> list[str]:
    """Find Bravia TVs on the network; returns IP addresses."""
    return list(dict.fromkeys(ip for ip, _ in ssdp(SSDP_TARGET, timeout)))


def youtube_search(query: str, n: int = 6) -> list[dict]:
    """Top YouTube results for a query, read from the public search page (no API key)."""
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            html = r.read().decode("utf-8", "replace")
    except OSError:
        raise TVError("Couldn't reach YouTube from the PC.")
    m = re.search(r"ytInitialData\s*=\s*(\{.+?\});\s*</script>", html, re.S)
    if not m:
        raise TVError("YouTube's search page changed; couldn't read results.")
    out: list[dict] = []

    def text(o) -> str:
        if not isinstance(o, dict):
            return ""
        return o.get("simpleText") or "".join(r.get("text", "") for r in o.get("runs", []))

    def walk(o):
        if len(out) >= n:
            return
        if isinstance(o, dict):
            v = o.get("videoRenderer")
            if isinstance(v, dict) and v.get("videoId"):
                out.append({"id": v["videoId"], "title": text(v.get("title")), "channel": text(v.get("ownerText")),
                            "length": text(v.get("lengthText")) or "live", "views": text(v.get("shortViewCountText"))})
                return
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    walk(json.loads(m.group(1)))
    return out


class BraviaTV:
    def __init__(self, data_dir: Path):
        self.file = data_dir / "tv.json"
        try:
            self.state = json.loads(self.file.read_text(encoding="utf-8"))
        except Exception:
            self.state = {}
        self.error = ""
        self.online = False
        # Second adb link just for the TV (USB debugging on, port 5555): search, play, screenshots.
        self.adb = Phone(data_dir, name="tv_adb", only_own=True, missing=(
            "Search and play need USB debugging on the TV: Settings > Device Preferences > About > tap Build 7 "
            "times, then Settings > Device Preferences > Developer options > USB debugging ON, and press Allow "
            "on the TV when it asks."))
        self.adb_state = "off"

    def save(self):
        self.file.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    @property
    def configured(self) -> bool:
        return bool(self.state.get("ip") and self.state.get("psk"))

    # ---------------------------------------------------------- plumbing

    def _post(self, path: str, body: bytes, headers: dict, timeout=6) -> bytes:
        if not self.configured:
            raise TVError("The TV isn't set up yet: JARVIS Settings > TV.")
        req = urllib.request.Request(f"http://{self.state['ip']}/sony/{path}", data=body, method="POST",
                                     headers={"X-Auth-PSK": self.state["psk"], **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self.online, self.error = True, ""
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                self.error = "The TV refused the Pre-Shared Key."
                raise TVError("The TV refused the key - check the Pre-Shared Key in the TV's IP control settings.")
            return exc.read()  # IRCC reports some errors as HTTP 500 with a body
        except OSError:
            self.online = False
            raise TVError("Can't reach the TV. Is it plugged in and on the same Wi-Fi?")

    def call(self, service: str, method: str, params=None, version="1.0"):
        body = json.dumps({"method": method, "id": 1, "params": [params] if params is not None else [],
                           "version": version}).encode()
        res = json.loads(self._post(service, body, {"Content-Type": "application/json"}) or b"{}")
        if "error" in res:
            code, msg = (res["error"] + [""])[:2]
            if code == 40005:
                raise TVError("The TV is in standby.")
            raise TVError(f"The TV said: {msg or code}")
        return res.get("result", [])

    def setup(self, ip: str, psk: str) -> str:
        ip = ip.strip()
        if not ip:
            found = discover()
            if not found:
                return "Couldn't find a Bravia on the network. Type its IP (TV: Settings > Network > Network status)."
            ip = found[0]
        if not re.fullmatch(r"[\w.\-]+", ip):
            return "That doesn't look like an IP address."
        self.state.update({"ip": ip, "psk": psk.strip()})
        try:
            info = (self.call("system", "getSystemInformation") or [{}])[0]
            self.state["model"] = info.get("model", "Bravia")
            self.state["mac"] = info.get("macAddr", "")
            keys = self.call("system", "getRemoteControllerInfo")
            self.state["keys"] = {k["name"]: k["value"] for k in (keys[1] if len(keys) > 1 else [])}
        except TVError as exc:
            if "standby" not in str(exc):
                self.save()
                return f"Saved, but: {exc}"
        self.save()
        return f"Connected to Sony {self.state.get('model', 'Bravia')} at {ip}."

    def forget(self) -> str:
        self.state, self.online = {}, False
        self.save()
        return "TV link removed."

    def status(self) -> dict:
        return {"configured": self.configured, "online": self.online, "ip": self.state.get("ip", ""),
                "model": self.state.get("model", ""), "error": self.error, "adb": self.adb_state}

    # ---------------------------------------------------------- search & play

    def adb_ready(self) -> bool:
        """Connect the TV's adb link if USB debugging is on; adb_state says what's missing."""
        if not self.configured or not self.adb.adb:
            return False
        addr = f"{self.state['ip']}:5555"
        if self.adb.state.get("address") != addr:
            self.adb.state["address"], self.adb.serial = addr, None
            self.adb.save()
        if self.adb.serial or self.adb.refresh():
            self.adb_state = "ready"
            return True
        try:
            st = dict(self.adb.devices()).get(addr)
        except PhoneError:
            st = None
        self.adb_state = "allow" if st == "unauthorized" else "off"
        return False

    def ensure_on(self):
        try:
            if not self.power_on():
                self.power("on")
                time.sleep(5)
        except TVError:
            pass

    def dial_youtube(self, video_id: str) -> bool:
        """Start a video through DIAL (how phones 'cast' YouTube); works without USB debugging on many TVs."""
        for ip, loc in ssdp(DIAL_TARGET, 2.5):
            if ip != self.state.get("ip") or not loc:
                continue
            try:
                with urllib.request.urlopen(loc, timeout=5) as r:
                    app_url = r.headers.get("Application-URL")
                if not app_url:
                    continue
                req = urllib.request.Request(app_url.rstrip("/") + "/YouTube", data=f"v={video_id}".encode(),
                                             method="POST", headers={"Content-Type": "text/plain; charset=utf-8"})
                with urllib.request.urlopen(req, timeout=8) as r:
                    return r.status in (200, 201)
            except OSError:
                continue
        return False

    def play_youtube(self, query: str = "", video_id: str = "") -> str:
        title = ""
        if not video_id:
            results = youtube_search(query, 3)
            if not results:
                return f"No YouTube results for \u201c{query}\u201d."
            video_id, title = results[0]["id"], f"{results[0]['title']} ({results[0]['channel']})"
        self.ensure_on()
        if self.adb_ready():
            url = f"https://www.youtube.com/watch?v={video_id}"
            self.adb.shell(f"am start -a android.intent.action.VIEW -d {sh_quote(url)} -p {YOUTUBE_TV}")
            return f"Playing on the TV: {title or video_id}."
        if self.dial_youtube(video_id):
            return f"Playing on the TV: {title or video_id}."
        fix = self.adb.missing if self.adb_state == "off" else "Press Allow on the TV to let Jarvis control it, then ask again."
        return f"Found {title or 'the video'} but couldn't start it on the TV. {fix}"

    def search_everywhere(self, query: str) -> str:
        """Google TV's own search (finds shows and films across Netflix, Prime, Hotstar, YouTube...)."""
        self.ensure_on()
        if not self.adb_ready():
            return self.adb.missing if self.adb_state == "off" else "Press Allow on the TV first, then ask again."
        out = self.adb.shell(f"am start -a android.search.action.GLOBAL_SEARCH --es query {sh_quote(query)}")
        if "Error" in out:
            self.adb.shell(f"am start -a android.intent.action.ASSIST --es query {sh_quote(query)}")
        return f"Searching the TV for \u201c{query}\u201d; results are on screen."

    def youtube_search_on_tv(self, query: str) -> str:
        """Show the YouTube results page on the TV itself."""
        self.ensure_on()
        if not self.adb_ready():
            return self.adb.missing if self.adb_state == "off" else "Press Allow on the TV first, then ask again."
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
        self.adb.shell(f"am start -a android.intent.action.VIEW -d {sh_quote(url)} -p {YOUTUBE_TV}")
        return f"Showing YouTube results for \u201c{query}\u201d on the TV."

    def screenshot_b64(self) -> tuple[str, str]:
        if not self.adb_ready():
            raise TVError(self.adb.missing if self.adb_state == "off" else "Press Allow on the TV first.")
        try:
            b64, _ = self.adb.screenshot_b64(max_side=1280)
        except PhoneError as exc:
            raise TVError(str(exc))
        return b64, "TV screen right now."

    # ---------------------------------------------------------- reading

    def power_on(self) -> bool:
        try:
            return (self.call("system", "getPowerStatus") or [{}])[0].get("status") == "active"
        except TVError as exc:
            if "standby" in str(exc):
                return False
            raise

    def info(self) -> str:
        if not self.power_on():
            return f"The {self.state.get('model', 'TV')} is in standby (off)."
        parts = [f"Sony {self.state.get('model', 'Bravia')} is on"]
        try:
            vol = next((v for v in self.call("audio", "getVolumeInformation")[0] if v.get("target") == "speaker"), None)
            if vol:
                parts.append(f"volume {vol['volume']}" + (" (muted)" if vol.get("mute") else ""))
        except (TVError, IndexError, KeyError):
            pass
        try:
            p = self.call("avContent", "getPlayingContentInfo")[0]
            parts.append("showing " + (p.get("title") or p.get("programTitle") or p.get("uri", "an input")))
        except (TVError, IndexError):
            parts.append("showing an app")  # apps don't report playing content
        return ", ".join(parts) + "."

    # ---------------------------------------------------------- acting

    def wake_on_lan(self):
        mac = re.sub(r"[^0-9a-fA-F]", "", self.state.get("mac", ""))
        if len(mac) != 12:
            return
        packet = b"\xff" * 6 + bytes.fromhex(mac) * 16
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for port in (9, 7):
                s.sendto(packet, ("255.255.255.255", port))

    def power(self, action: str) -> str:
        on = self.power_on() if action == "toggle" else None
        want = (not on) if action == "toggle" else action == "on"
        if want:
            self.wake_on_lan()
        try:
            self.call("system", "setPowerStatus", {"status": want})
        except TVError as exc:
            if want and "reach" in str(exc):
                return "Sent the wake signal, but the TV isn't answering. Turn on 'Remote start' in the TV's network settings."
            raise
        return "TV on." if want else "TV off."

    def volume(self, level=None, change=None, mute=None) -> str:
        if mute is not None:
            self.call("audio", "setAudioMute", {"status": bool(mute)})
            return "TV muted." if mute else "TV unmuted."
        if level is not None or change is not None:
            v = str(max(0, min(100, int(level)))) if level is not None else f"{int(change):+d}"
            self.call("audio", "setAudioVolume", {"target": "speaker", "volume": v})
        return self.info()

    def apps(self) -> list[dict]:
        res = self.call("appControl", "getApplicationList")
        return res[0] if res else []

    def open(self, target: str) -> str:
        t = target.lower().strip()
        m = re.fullmatch(r"(hdmi|av|component|composite)\s*(\d?)", t.replace("input", "").strip())
        if m:
            kind = {"av": "composite"}.get(m.group(1), m.group(1))
            self.call("avContent", "setPlayContent", {"uri": f"extInput:{kind}?port={m.group(2) or 1}"})
            return f"Switched the TV to {m.group(1).upper()} {m.group(2) or 1}."
        if t in ("tv", "live tv", "antenna", "channels"):
            self.press(["Tv"])
            return "Switched to live TV."
        if not self.power_on():
            self.power("on")
            time.sleep(4)
        apps = self.apps()
        titles = {a["title"].lower(): a for a in apps}
        hit = titles.get(t) or next((a for k, a in titles.items() if t in k), None)
        if not hit:
            close = difflib.get_close_matches(t, list(titles), n=1, cutoff=0.6)
            hit = titles[close[0]] if close else None
        if not hit:
            return f"No app called “{target}” on the TV. Installed: " + ", ".join(a["title"] for a in apps[:40])
        self.call("appControl", "setActiveApp", {"uri": hit["uri"]})
        return f"Opened {hit['title']} on the TV."

    def press(self, keys: list[str]) -> str:
        codes = self.state.get("keys") or {}
        if not codes:
            res = self.call("system", "getRemoteControllerInfo")
            codes = self.state["keys"] = {k["name"]: k["value"] for k in (res[1] if len(res) > 1 else [])}
            self.save()
        lower = {k.lower(): k for k in codes}
        pressed = []
        for raw in keys:
            name = KEY_ALIASES.get(raw.lower().replace(" ", "_"), raw)
            k = lower.get(name.lower().replace(" ", "").replace("_", "")) or lower.get(name.lower())
            if not k:
                return f"No TV button called “{raw}”. Buttons: " + ", ".join(sorted(codes))
            self._post("ircc", IRCC_BODY.format(codes[k]).encode(),
                       {"Content-Type": 'text/xml; charset=UTF-8', "SOAPACTION": '"urn:schemas-sony-com:service:IRCC:1#X_SendIRCC"'})
            pressed.append(k)
            time.sleep(0.35)
        return "Pressed " + ", ".join(pressed) + " on the TV remote."

    def type_text(self, text: str) -> str:
        try:
            self.call("appControl", "setTextForm", text)
        except TVError as exc:
            return f"Couldn't type - open a search box on the TV first ({exc})."
        return f"Typed “{text}” on the TV."
