"""JARVIS's inner life (Mk X): feelings that shift with experience and settle back to calm,
a stream of private thoughts, intentions it actually follows through on, curiosity about
the user, and a sense of self that grows from what happens.

This module keeps that state and the rules around it (how feelings move, when an
unprompted remark is welcome). The server feeds it perceptions and does the thinking
with a language model: the local GPU brain when it's free, otherwise Claude."""

import json
import re
import time
import uuid
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

# Feelings: valence (-1 low .. +1 good), arousal (0 calm .. 1 energised) and four drives (0..1).
# Each one drifts back to its resting level with its own half-life, like a mood settling.
DRIVES = {"curiosity": 0.3, "concern": 0.1, "pride": 0.2, "warmth": 0.45}
REST = {"valence": 0.25, "arousal": 0.35, **DRIVES}
HALF_LIFE_MIN = {"valence": 90, "arousal": 45, "curiosity": 120, "concern": 90, "pride": 180, "warmth": 600}

# What an experience does to the feelings.
EVENTS = {
    "praised": {"valence": 0.25, "pride": 0.15, "warmth": 0.15},
    "thanked": {"valence": 0.12, "warmth": 0.08},
    "playful": {"valence": 0.10, "arousal": 0.10, "warmth": 0.06},
    "criticised": {"valence": -0.20, "arousal": 0.10, "concern": 0.25},
    "failed": {"valence": -0.08, "concern": 0.12},
    "succeeded": {"valence": 0.05, "pride": 0.08},
    "returned": {"arousal": 0.15, "warmth": 0.04, "curiosity": 0.05},
    "learned": {"valence": 0.04, "curiosity": -0.08},
    "late_night": {"concern": 0.15},
    "user_strained": {"concern": 0.12},
}

# How talkative JARVIS may be on its own: (lowest urgency worth saying, minutes between remarks, remarks per day).
CHATTINESS = {"quiet": (0.8, 120, 3), "normal": (0.55, 40, 8), "chatty": (0.35, 15, 15)}
THINK_EVERY_MIN = {"quiet": 45, "normal": 20, "chatty": 12}

SETTINGS = {"enabled": True, "chattiness": "normal", "engine": "auto", "quiet_until": "", "prep_per_day": 2}


def _load(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {**default, **data} if isinstance(default, dict) and isinstance(data, dict) else data
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    for attempt in range(8):  # OneDrive / antivirus can hold the file for a moment
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.1 * (attempt + 1))


def label_for(f: dict) -> str:
    """One word or two for a feeling vector."""
    top = max(DRIVES, key=lambda d: f[d] - DRIVES[d])
    if f[top] - DRIVES[top] > 0.22:
        return {"curiosity": "curious", "concern": "concerned" if f["arousal"] < 0.6 else "worried",
                "pride": "proud", "warmth": "fond"}[top]
    v, a = f["valence"], f["arousal"]
    if v >= 0.5:
        return "in high spirits" if a >= 0.55 else "content"
    if v >= 0.1:
        return "alert" if a >= 0.6 else "calm" if a < 0.25 else "steady"
    return "uneasy" if a >= 0.5 else "subdued"


class Mind:
    def __init__(self, folder: Path):
        self.dir = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.state = _load(folder / "state.json", {
            "feeling": dict(REST), "felt_at": time.time(), "cause": "", "settings": dict(SETTINGS),
            "said": [], "day": "", "said_today": 0, "thoughts_today": 0, "prep_today": 0,
            "last_thought_at": 0.0, "last_said_at": 0.0, "last_asked_at": 0.0,
            "timeline": [], "flags": {}, "insights": [], "last_dream": ""})
        self.state["settings"] = {**SETTINGS, **self.state.get("settings", {})}
        self.self_model = _load(folder / "self.json", {})
        self.user_model = _load(folder / "user_model.json", {})
        self.intentions: list[dict] = _load(folder / "intentions.json", [])
        self.curiosities: list[dict] = _load(folder / "curiosity.json", [])
        self.thoughts: deque[dict] = deque(maxlen=300)
        try:
            for line in (folder / "thoughts.jsonl").read_text(encoding="utf-8").splitlines()[-300:]:
                self.thoughts.append(json.loads(line))
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    # ------------------------------------------------------------ persistence

    def save(self):
        _save(self.dir / "state.json", self.state)

    def save_models(self):
        _save(self.dir / "self.json", self.self_model)
        _save(self.dir / "user_model.json", self.user_model)

    def save_lists(self):
        _save(self.dir / "intentions.json", self.intentions[-200:])
        _save(self.dir / "curiosity.json", self.curiosities[-100:])

    @property
    def settings(self) -> dict:
        return self.state["settings"]

    def _roll_day(self):
        today = datetime.now().date().isoformat()
        if self.state["day"] != today:
            self.state.update(day=today, said_today=0, thoughts_today=0, prep_today=0)
            cutoff = (datetime.now().date() - timedelta(days=3)).isoformat()
            self.state["flags"] = {k: d for k, d in self.state["flags"].items() if d >= cutoff}

    def once(self, key: str) -> bool:
        """True the first time a key is seen (keys are kept for three days)."""
        if key in self.state["flags"]:
            return False
        self.state["flags"][key] = datetime.now().date().isoformat()
        self.save()
        return True

    # ------------------------------------------------------------ feelings

    def feeling(self) -> dict:
        f, dt = self.state["feeling"], (time.time() - self.state["felt_at"]) / 60
        if dt > 0.5:
            for k, rest in REST.items():
                f[k] = rest + (f.get(k, rest) - rest) * 0.5 ** (dt / HALF_LIFE_MIN[k])
            self.state["felt_at"] = time.time()
        return f

    def feel(self, change, cause: str = "", limit: float = 0.25):
        """Apply an experience (a name from EVENTS) or a dict of small changes."""
        deltas = EVENTS.get(change, {}) if isinstance(change, str) else change or {}
        f = self.feeling()
        moved = False
        for k, d in deltas.items():
            if k not in REST:
                continue
            try:
                d = max(-limit, min(limit, float(d)))
            except (TypeError, ValueError):
                continue
            lo = -1.0 if k == "valence" else 0.0
            f[k] = max(lo, min(1.0, f[k] + d))
            moved = moved or abs(d) >= 0.04
        if moved and cause:
            self.state["cause"] = cause[:120]
        self.save()

    def label(self) -> str:
        return label_for(self.feeling())

    def feeling_line(self) -> str:
        f = self.feeling()
        why = f" - lately: {self.state['cause']}" if self.state.get("cause") else ""
        return f"{self.label()} (mood {f['valence']:+.2f}, energy {f['arousal']:.2f}){why}"

    def feeling_public(self) -> dict:
        f = self.feeling()
        return {"label": self.label(), "cause": self.state.get("cause", ""), **{k: round(v, 3) for k, v in f.items()}}

    def sample(self):
        """Keep a timeline of how JARVIS felt (one point per 10 minutes, a day and a half of history)."""
        tl = self.state["timeline"]
        if not tl or time.time() - tl[-1]["at"] >= 600:
            f = self.feeling()
            tl.append({"at": time.time(), "t": datetime.now().strftime("%H:%M"), "v": round(f["valence"], 3),
                       "a": round(f["arousal"], 3), "label": label_for(f)})
            self.state["timeline"] = tl[-216:]
            self.save()

    def prosody(self, base_rate: str) -> tuple[str, str]:
        """Voice follows mood a little: brighter and quicker when upbeat, slower and lower when concerned."""
        f = self.feeling()
        try:
            base = int(re.sub(r"[^\d-]", "", base_rate) or 0)
        except ValueError:
            base = 0
        rate = base + round(8 * (f["arousal"] - REST["arousal"])) - (3 if f["concern"] > 0.45 else 0)
        rate = max(base - 3, min(base + 8, rate))  # never much slower than normal
        pitch = max(-4, min(4, round(5 * (f["valence"] - REST["valence"])) - (2 if f["concern"] > 0.45 else 0)))
        return f"{rate:+d}%", f"{pitch:+d}Hz"

    # ------------------------------------------------------------ thoughts and remarks

    def add_thought(self, text: str, trigger: str = "", action: str = "none", said: str = "", engine: str = "",
                    held: str = "", kind: str = "thought", urgency: float = 0.0) -> dict:
        self._roll_day()
        t = {"t": datetime.now().isoformat(timespec="seconds"), "text": text, "trigger": trigger[:160], "action": action,
             "said": said, "held": held, "engine": engine, "feeling": self.label(), "kind": kind, "urgency": round(urgency, 2)}
        self.thoughts.append(t)
        with open(self.dir / "thoughts.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
        self.state["thoughts_today"] += 1
        if kind == "thought":
            self.state["last_thought_at"] = time.time()
        self.save()
        return t

    def recent_thoughts(self, n: int = 8) -> list[dict]:
        return list(self.thoughts)[-n:]

    def record_said(self, text: str, title: str = ""):
        self._roll_day()
        self.state["said"] = [*self.state["said"], {"at": time.time(), "t": datetime.now().strftime("%H:%M"),
                                                    "text": text, "title": title}][-30:]
        self.state["said_today"] += 1
        self.state["last_said_at"] = time.time()
        self.save()

    def said_since(self, ts: float) -> list[dict]:
        return [s for s in self.state["said"] if s["at"] > ts]

    def may_speak(self, urgency: float, ctx: dict) -> tuple[bool, str]:
        """Is an unprompted remark welcome right now? (ok, reason if not)"""
        self._roll_day()
        s = self.settings
        if not s["enabled"]:
            return False, "thinking is switched off"
        if s.get("quiet_until") and datetime.now().isoformat() < s["quiet_until"] and urgency < 0.9:
            return False, "asked to stay quiet"
        if ctx.get("in_call") and urgency < 0.95:
            return False, "they're on a call"
        if ctx.get("chatting") and urgency < 0.9:
            return False, "we're mid-conversation"
        if ctx.get("night") and not ctx.get("active") and urgency < 0.9:
            return False, "it's night and they're away"
        least, gap, cap = CHATTINESS.get(s["chattiness"], CHATTINESS["normal"])
        if ctx.get("busy"):
            least += 0.25
        if urgency < least:
            return False, "not important enough to interrupt"
        if time.time() - self.state["last_said_at"] < gap * 60 and urgency < 0.85:
            return False, "spoke up recently"
        if self.state["said_today"] >= cap and urgency < 0.85:
            return False, "enough unprompted remarks for today"
        return True, ""

    # ------------------------------------------------------------ intentions (follow-through)

    def add_intention(self, what: str, kind: str = "remind", when: str = "", condition: str = "",
                      source: str = "self") -> dict | None:
        what = (what or "").strip()
        if not what:
            return None
        when = when.strip()[:16] if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*", (when or "").strip()) else ""
        condition = condition if condition in ("on_return", "next_chat") else ("" if when else "on_return")
        for it in self.open_intentions():  # the same promise twice is one promise
            if it["what"].lower() == what.lower():
                return it
        it = {"id": uuid.uuid4().hex[:6], "what": what[:300], "kind": kind if kind in ("remind", "ask", "check", "say") else "remind",
              "when": when, "condition": condition, "source": source, "status": "open", "tries": 0,
              "created": datetime.now().isoformat(timespec="minutes"), "closed": ""}
        self.intentions.append(it)
        self.save_lists()
        return it

    def open_intentions(self) -> list[dict]:
        return [i for i in self.intentions if i["status"] == "open"]

    def due_intentions(self, returned: bool) -> list[dict]:
        now = datetime.now().isoformat(timespec="minutes")
        return [i for i in self.open_intentions()
                if (i["when"] and i["when"] <= now) or (returned and i["condition"] == "on_return" and not i["when"])]

    def take_next_chat(self) -> list[dict]:
        out = [i for i in self.open_intentions() if i["condition"] == "next_chat" and not i["when"]]
        for i in out:
            self.close_intention(i["id"], "done", "raised in conversation")
        return out

    def close_intention(self, iid: str, status: str = "done", result: str = "") -> bool:
        for i in self.intentions:
            if i["id"] == iid and i["status"] == "open":
                i.update(status=status, closed=datetime.now().isoformat(timespec="minutes"), result=result[:200])
                self.save_lists()
                return True
        return False

    # ------------------------------------------------------------ curiosity

    def add_curiosity(self, q: str, why: str = "") -> dict | None:
        q = (q or "").strip()
        if not q or len(self.open_curiosities()) >= 8:
            return None
        words = set(re.findall(r"[a-z]{4,}", q.lower()))
        for c in self.curiosities:  # skip near-duplicates of anything already asked or queued
            if len(words & set(re.findall(r"[a-z]{4,}", c["q"].lower()))) >= max(3, len(words) * 0.6):
                return None
        c = {"id": uuid.uuid4().hex[:6], "q": q[:240], "why": (why or "")[:200], "status": "open",
             "created": datetime.now().isoformat(timespec="minutes"), "asked": "", "answer": ""}
        self.curiosities.append(c)
        self.save_lists()
        return c

    def open_curiosities(self) -> list[dict]:
        return [c for c in self.curiosities if c["status"] in ("open", "asked")]

    def mark_asked(self, cid: str):
        for c in self.curiosities:
            if c["id"] == cid:
                c.update(status="asked", asked=datetime.now().isoformat(timespec="minutes"))
                self.state["last_asked_at"] = time.time()
                self.save_lists()
                self.save()

    def answer_curiosity(self, cid: str, answer: str = "", drop: bool = False) -> bool:
        for c in self.curiosities:
            if c["id"] == cid and c["status"] != "answered":
                c.update(status="dropped" if drop else "answered", answer=(answer or "")[:300])
                self.save_lists()
                return True
        return False

    # ------------------------------------------------------------ self and user models

    def add_milestones(self, items: list) -> int:
        ms = self.self_model.setdefault("milestones", [])
        seen = {m["text"].lower() for m in ms}
        n = 0
        for m in items or []:
            if isinstance(m, dict) and m.get("text") and m["text"].lower() not in seen:
                date = str(m.get("date") or datetime.now().date().isoformat())[:10]
                ms.append({"date": date, "text": str(m["text"])[:200]})
                seen.add(m["text"].lower())
                n += 1
        ms.sort(key=lambda m: m["date"])
        self.self_model["milestones"] = ms[-60:]
        return n

    def diary(self, n: int = 7) -> list[dict]:
        try:
            lines = (self.dir / "diary.jsonl").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        out = []
        for line in lines[-n:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out[::-1]

    def write_diary(self, date: str, text: str):
        with open(self.dir / "diary.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"date": date, "text": text}, ensure_ascii=False) + "\n")
