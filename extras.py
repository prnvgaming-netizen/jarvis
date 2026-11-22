"""JARVIS extras: study mode (flashcards + spaced repetition), smart files, remote devices, HUD data.

Plain functions and small stores (no Claude code here); server.py wraps them as tools and routes.
"""

import difflib
import hashlib
import json
import os
import re
import shutil
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
HOME = Path.home()


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


# ================================================================ study mode

GRADES = {"again": 1, "hard": 3, "good": 4, "easy": 5}


class Study:
    """Flashcard decks with SM-2 spaced repetition, plus focus-session stats."""

    def __init__(self, path: Path = DATA / "study.json"):
        self.path = path
        self.data = _load(path, {"decks": {}, "focus": []})
        self.data.setdefault("decks", {})
        self.data.setdefault("focus", [])

    def save(self):
        _save(self.path, self.data)

    def _deck(self, name: str, fuzzy: bool = True) -> tuple[str, dict]:
        name = name.strip()
        for k in self.data["decks"]:
            if k.lower() == name.lower():
                return k, self.data["decks"][k]
        if fuzzy:  # "java unit 3" -> "Java Unit 3 (2 marks)": every spoken word must be in the deck name
            words = [w for w in re.findall(r"[a-z0-9]+", name.lower())
                     if w not in ("deck", "the", "my", "on", "quiz", "cards", "flashcards", "me", "of", "for")]
            hits = [k for k in self.data["decks"] if words and all(w in re.findall(r"[a-z0-9]+", k.lower()) for w in words)]
            if len(hits) == 1:
                return hits[0], self.data["decks"][hits[0]]
            if len(hits) > 1:
                raise KeyError(f"'{name}' matches several decks: {', '.join(hits)}. Which one?")
        raise KeyError(f"No deck called '{name}'. Decks: {', '.join(self.data['decks']) or 'none yet'}.")

    def add_cards(self, deck: str, cards: list[dict]) -> int:
        deck = deck.strip() or "General"
        try:
            deck, d = self._deck(deck, fuzzy=False)  # adding: exact names only, never into a look-alike deck
        except KeyError:
            d = self.data["decks"][deck] = {"created": date.today().isoformat(), "cards": []}
        seen = {c["q"].strip().lower() for c in d["cards"]}
        added = 0
        for c in cards:
            q, a = str(c.get("q") or c.get("question") or "").strip(), str(c.get("a") or c.get("answer") or "").strip()
            if not q or not a or q.lower() in seen:
                continue
            seen.add(q.lower())
            d["cards"].append({"id": uuid.uuid4().hex[:8], "q": q, "a": a, "ease": 2.5, "interval": 0, "reps": 0,
                               "due": date.today().isoformat(), "lapses": 0, "seen": 0})
            added += 1
        self.save()
        return added

    def delete_deck(self, deck: str) -> str:
        name, _ = self._deck(deck)
        del self.data["decks"][name]
        self.save()
        return name

    def due(self, deck: str = "", limit: int = 20) -> list[dict]:
        today = date.today().isoformat()
        names = [self._deck(deck)[0]] if deck else list(self.data["decks"])
        out = []
        for n in names:
            for c in self.data["decks"][n]["cards"]:
                if c["due"] <= today:
                    out.append({**c, "deck": n})
        out.sort(key=lambda c: (c["due"], c["reps"]))
        return out[:limit]

    def find_card(self, card_id: str) -> tuple[str, dict]:
        for n, d in self.data["decks"].items():
            for c in d["cards"]:
                if c["id"] == card_id:
                    return n, c
        raise KeyError(f"No card with id {card_id}.")

    def grade(self, card_id: str, grade: str) -> dict:
        """SM-2: again / hard / good / easy."""
        q = GRADES.get(str(grade).lower())
        if q is None:
            raise ValueError("grade must be again, hard, good or easy")
        _, c = self.find_card(card_id)
        c["seen"] = c.get("seen", 0) + 1
        if q < 3:
            c["reps"], c["interval"] = 0, 1
            c["lapses"] = c.get("lapses", 0) + 1
            due = date.today()  # comes back this session
        else:
            c["reps"] += 1
            c["interval"] = 1 if c["reps"] == 1 else 3 if c["reps"] == 2 else round(c["interval"] * c["ease"])
            if q == 3:
                c["interval"] = max(1, round(c["interval"] * 0.8))
            due = date.today() + timedelta(days=c["interval"])
        c["ease"] = max(1.3, c["ease"] + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
        c["due"] = due.isoformat()
        self._log_review()
        self.save()
        return c

    def _log_review(self):
        log = self.data.setdefault("reviews", {})
        k = date.today().isoformat()
        log[k] = log.get(k, 0) + 1

    def log_focus(self, minutes: float, task: str):
        self.data["focus"].append({"at": datetime.now().isoformat(timespec="minutes"), "minutes": round(minutes, 1),
                                   "task": task})
        self.data["focus"] = self.data["focus"][-500:]
        self.save()

    def summary(self) -> dict:
        today = date.today().isoformat()
        decks = []
        for n, d in self.data["decks"].items():
            cards = d["cards"]
            decks.append({"name": n, "cards": len(cards), "due": sum(c["due"] <= today for c in cards),
                          "mastered": sum(c["interval"] >= 21 for c in cards),
                          "learning": sum(0 < c["reps"] and c["interval"] < 21 for c in cards),
                          "new": sum(c["reps"] == 0 and c.get("seen", 0) == 0 for c in cards)})
        week = [(date.today() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        focus_by_day = {d: 0.0 for d in week}
        for f in self.data["focus"]:
            if f["at"][:10] in focus_by_day:
                focus_by_day[f["at"][:10]] += f["minutes"]
        reviews = self.data.get("reviews", {})
        d0 = date.today() if reviews.get(today) else date.today() - timedelta(days=1)  # today not done yet is fine
        streak = 0
        while reviews.get((d0 - timedelta(days=streak)).isoformat()):
            streak += 1
        return {"decks": decks, "week": [{"day": d, "focus": round(focus_by_day[d]), "reviews": reviews.get(d, 0)}
                                         for d in week], "streak": streak,
                "focus_today": round(focus_by_day[today]), "reviews_today": reviews.get(today, 0)}

    def text(self) -> str:
        s = self.summary()
        if not s["decks"]:
            return "No flashcard decks yet. Give me notes, a PDF or a topic and I'll make some."
        lines = [f"- {d['name']}: {d['cards']} cards, {d['due']} due now, {d['mastered']} mastered" for d in s["decks"]]
        return ("Decks:\n" + "\n".join(lines) + f"\nToday: {s['reviews_today']} reviews, {s['focus_today']} focus "
                f"minutes. Review streak: {s['streak']} day(s).")


# ================================================================ smart files

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "AppData", "$Recycle.Bin", ".gradle", ".m2",
             ".idea", ".vscode", "site-packages", ".cache", "Windows", "Program Files", "Program Files (x86)",
             "ProgramData", ".npm", ".nuget", "build", "dist", "target", ".android"}

CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".ico", ".tiff"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv", ".m4v"},
    "Music": {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".epub"},
    "Slides": {".ppt", ".pptx", ".key", ".odp"},
    "Spreadsheets": {".xls", ".xlsx", ".csv", ".ods"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Installers": {".exe", ".msi", ".apk", ".msix", ".appx", ".dmg", ".iso"},
    "Code": {".py", ".java", ".js", ".ts", ".html", ".css", ".c", ".cpp", ".h", ".json", ".xml", ".sql", ".ipynb",
             ".jar", ".class", ".kt", ".go", ".rs", ".sh", ".bat", ".ps1"},
    "Torrents": {".torrent"},
}

DEFAULT_ROOTS = [HOME / "Desktop", HOME / "OneDrive" / "Desktop", HOME / "Documents", HOME / "OneDrive" / "Documents",
                 HOME / "Downloads", HOME / "Pictures", HOME / "Videos", HOME / "Music"]


def resolve_folder(folder: str) -> Path:
    f = (folder or "").strip().strip('"')
    aliases = {"downloads": HOME / "Downloads", "desktop": HOME / "OneDrive" / "Desktop"
               if (HOME / "OneDrive" / "Desktop").exists() else HOME / "Desktop",
               "documents": HOME / "Documents", "pictures": HOME / "Pictures", "videos": HOME / "Videos",
               "music": HOME / "Music", "home": HOME, "": HOME / "Downloads"}
    p = aliases.get(f.lower(), Path(os.path.expandvars(f)).expanduser())
    if not p.is_dir():
        raise FileNotFoundError(f"No folder at {p}")
    return p


def walk_files(root: Path, limit: int = 60000, deadline: float = 25.0):
    t0, n = time.time(), 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            n += 1
            if n > limit or time.time() - t0 > deadline:
                return
            yield Path(dirpath) / f


def large_files(folder: str, top: int = 20) -> list[dict]:
    root = resolve_folder(folder)
    out = []
    for p in walk_files(root):
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({"path": str(p), "size": st.st_size, "modified": datetime.fromtimestamp(st.st_mtime).strftime("%d %b %Y")})
    out.sort(key=lambda x: -x["size"])
    return out[:top]


def _hash(p: Path, full: bool) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(p, "rb") as f:
        if full:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        else:
            h.update(f.read(64 * 1024))
    return h.hexdigest()


def duplicates(folder: str, min_kb: int = 10) -> list[dict]:
    """Groups of identical files (same size, same content)."""
    root = resolve_folder(folder)
    by_size: dict[int, list[Path]] = {}
    for p in walk_files(root):
        try:
            s = p.stat().st_size
        except OSError:
            continue
        if s >= min_kb * 1024:
            by_size.setdefault(s, []).append(p)
    groups = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        quick: dict[str, list[Path]] = {}
        for p in paths:
            try:
                quick.setdefault(_hash(p, False), []).append(p)
            except OSError:
                pass
        for cand in quick.values():
            if len(cand) < 2:
                continue
            full: dict[str, list[Path]] = {}
            for p in cand:
                try:
                    full.setdefault(_hash(p, size > 64 * 1024), []).append(p)
                except OSError:
                    pass
            for same in full.values():
                if len(same) > 1:
                    same.sort(key=lambda p: (len(str(p)), str(p)))
                    groups.append({"size": size, "files": [str(p) for p in same], "wasted": size * (len(same) - 1)})
    groups.sort(key=lambda g: -g["wasted"])
    return groups


def organize_plan(folder: str) -> list[tuple[str, str]]:
    """Top-level files of a folder -> Category subfolder. Returns (src, dest) pairs."""
    root = resolve_folder(folder)
    plan = []
    for p in root.iterdir():
        if not p.is_file() or p.name.startswith(".") or p.suffix.lower() in (".ini", ".lnk", ".tmp", ".crdownload", ".part"):
            continue
        cat = next((c for c, exts in CATEGORIES.items() if p.suffix.lower() in exts), "Other")
        dest = root / cat / p.name
        i = 1
        while dest.exists():
            dest = root / cat / f"{p.stem} ({i}){p.suffix}"
            i += 1
        plan.append((str(p), str(dest)))
    return plan


ORGANIZE_LOG = DATA / "organize_log.json"


def organize_apply(folder: str) -> str:
    plan = organize_plan(folder)
    moved = []
    for src, dest in plan:
        try:
            Path(dest).parent.mkdir(exist_ok=True)
            shutil.move(src, dest)
            moved.append([src, dest])
        except OSError:
            pass
    log = _load(ORGANIZE_LOG, [])
    log.append({"at": datetime.now().isoformat(timespec="seconds"), "folder": folder, "moves": moved})
    _save(ORGANIZE_LOG, log[-20:])
    counts: dict[str, int] = {}
    for _, d in moved:
        counts[Path(d).parent.name] = counts.get(Path(d).parent.name, 0) + 1
    return (f"Moved {len(moved)} files into folders: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
            + ". Say 'undo organize' to put them back.") if moved else "Nothing to organize there."


def organize_undo() -> str:
    log = _load(ORGANIZE_LOG, [])
    if not log:
        return "There's no organize to undo."
    last = log.pop()
    back = 0
    for src, dest in reversed(last["moves"]):
        if Path(dest).exists() and not Path(src).exists():
            shutil.move(dest, src)
            back += 1
    for _, dest in last["moves"]:
        try:
            Path(dest).parent.rmdir()  # only removes folders left empty
        except OSError:
            pass
    _save(ORGANIZE_LOG, log)
    return f"Put {back} files back where they were in {last['folder']}."


STOP = {"the", "a", "an", "my", "of", "file", "files", "find", "for", "and", "in", "to", "that", "with", "on"}


def find_files(query: str, folder: str = "", top: int = 15) -> list[dict]:
    """Fuzzy search file and folder names (with path context) across the user's folders."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in STOP] or re.findall(r"[a-z0-9]+", query.lower())
    if not words:
        return []
    exts = set()
    for c, e in CATEGORIES.items():
        if c.lower().rstrip("s") in words or c.lower() in words:
            exts |= e
            words = [w for w in words if w not in (c.lower(), c.lower().rstrip("s"))] or words
    type_words = {"pdf", "docx", "doc", "xlsx", "xls", "csv", "ppt", "pptx", "mp3", "mp4", "zip", "rar", "apk", "exe",
                  "png", "jpg", "jpeg", "txt", "ipynb"}
    for w in list(words):
        if w in type_words and len(words) > 1:
            exts.add("." + w)  # "resume pdf": pdf is the type, not part of the name
            words.remove(w)
    roots = [resolve_folder(folder)] if folder else [r for r in DEFAULT_ROOTS if r.is_dir()]
    seen, scored, t0 = set(), [], time.time()
    need = max(2.5, len(words) * 1.8)
    for root in roots:
        left = 9 - (time.time() - t0)
        if left <= 0:
            break
        for p in walk_files(root, limit=80000, deadline=left):
            key = str(p).lower()
            if key in seen:
                continue
            seen.add(key)
            name = p.stem.lower()
            rel = key[len(str(root)) + 1:]
            score = 0.0
            for w in words:
                if w in name:
                    score += 3
                elif w in rel:
                    score += 1.5
                elif len(w) > 3:
                    for t in re.findall(r"[a-z0-9]+", name):
                        if abs(len(t) - len(w)) <= 2 and difflib.SequenceMatcher(None, w, t).ratio() > 0.8:
                            score += 1.2
                            break
            if exts and p.suffix.lower() in exts:
                score += 1
            elif exts:
                continue
            if score >= need:
                try:
                    st = p.stat()
                except OSError:
                    continue
                score += min(1.0, 30 / max(1, (time.time() - st.st_mtime) / 86400))  # recent files win ties
                scored.append({"path": str(p), "score": round(score, 2), "size": st.st_size,
                               "modified": datetime.fromtimestamp(st.st_mtime).strftime("%d %b %Y")})
    scored.sort(key=lambda x: -x["score"])
    return scored[:top]


# ================================================================ remote devices (node.py on other laptops)

class Devices:
    """Other computers running node.py on the same Wi-Fi."""

    def __init__(self, path: Path = DATA / "devices.json"):
        self.path = path
        self.data = _load(path, {})

    def save(self):
        _save(self.path, self.data)

    def add(self, name: str, url: str, token: str) -> str:
        name, url, token = name.strip(), url.strip().rstrip("/"), token.strip()
        if not name or not token:
            raise ValueError("name and token are required")
        if not re.match(r"https?://", url):
            url = "http://" + url
        if not re.search(r":\d+$", url):
            url += ":8765"
        self.data[name] = {"url": url, "token": token, "added": date.today().isoformat()}
        self.save()
        return name

    def remove(self, name: str) -> str:
        n, _ = self.get(name)
        del self.data[n]
        self.save()
        return n

    def get(self, name: str) -> tuple[str, dict]:
        if not self.data:
            raise KeyError("No other devices linked yet. Run node.py on the other laptop and add it on the Insights page.")
        if not name and len(self.data) == 1:
            return next(iter(self.data.items()))
        for k, v in self.data.items():
            if k.lower() == name.strip().lower():
                return k, v
        m = difflib.get_close_matches(name.lower(), [k.lower() for k in self.data], 1, 0.5)
        if m:
            k = next(k for k in self.data if k.lower() == m[0])
            return k, self.data[k]
        raise KeyError(f"No device called '{name}'. Linked: {', '.join(self.data)}.")

    def call(self, name: str, path: str, payload: dict | None = None, timeout: float = 20):
        n, d = self.get(name)
        req = urllib.request.Request(d["url"] + path, data=json.dumps(payload or {}).encode() if payload is not None else None,
                                     headers={"X-Token": d["token"], "Content-Type": "application/json"},
                                     method="POST" if payload is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return n, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{n} refused: {e.code} {e.read().decode(errors='ignore')[:200]}")
        except OSError as e:
            raise RuntimeError(f"Can't reach {n} at {d['url']} ({e}). Is node.py running there and on the same Wi-Fi?")

    def status(self) -> list[dict]:
        out = []
        for n, d in self.data.items():
            try:
                _, info = self.call(n, "/info", timeout=3)
                out.append({"name": n, "url": d["url"], "online": True, **info})
            except Exception as e:
                out.append({"name": n, "url": d["url"], "online": False, "error": str(e)[:120]})
        return out


# ================================================================ HUD data

_news_cache: dict = {"at": 0, "items": []}


def headlines(n: int = 8) -> list[str]:
    if time.time() - _news_cache["at"] < 900 and _news_cache["items"]:
        return _news_cache["items"][:n]
    try:
        req = urllib.request.Request("https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en",
                                     headers={"User-Agent": "Mozilla/5.0 JARVIS-HUD"})
        with urllib.request.urlopen(req, timeout=6) as r:
            root = ET.fromstring(r.read())
        items = [re.sub(r"\s+-\s+[^-]+$", "", i.findtext("title") or "") for i in root.iter("item")]
        _news_cache.update(at=time.time(), items=[i for i in items if i][:20])
    except Exception:
        pass
    return _news_cache["items"][:n]


_net = {"t": 0.0, "sent": 0, "recv": 0}


def live_stats() -> dict:
    import psutil
    now = time.time()
    io = psutil.net_io_counters()
    dt = now - _net["t"] if _net["t"] else 0
    up = (io.bytes_sent - _net["sent"]) / dt if dt else 0
    down = (io.bytes_recv - _net["recv"]) / dt if dt else 0
    _net.update(t=now, sent=io.bytes_sent, recv=io.bytes_recv)
    vm = psutil.virtual_memory()
    bat = psutil.sensors_battery()
    disk = psutil.disk_usage(str(HOME.anchor))
    return {"cpu": psutil.cpu_percent(interval=None), "ram": vm.percent, "ram_used": round(vm.used / 2**30, 1),
            "ram_total": round(vm.total / 2**30, 1), "disk": disk.percent,
            "battery": round(bat.percent) if bat else None, "plugged": bool(bat.power_plugged) if bat else None,
            "up_kbs": round(up / 1024), "down_kbs": round(down / 1024),
            "procs": len(psutil.pids()), "uptime_h": round((now - psutil.boot_time()) / 3600)}


# ================================================================ Forge: 3D model specs

SHAPES = {"box", "sphere", "hemisphere", "cylinder", "cone", "torus", "capsule", "ring", "tube", "lathe", "extrude",
          "gear", "helix", "icosahedron", "octahedron", "dodecahedron", "tetrahedron", "torusknot", "plane", "wedge"}
MATERIALS = {"metal", "chrome", "paint", "plastic", "glass", "glow", "rubber", "wood", "carbon", "gold", "holo", "ceramic"}


def validate_model(spec) -> tuple[dict, list[str]]:
    """Check a Forge model spec; returns (clean spec, warnings). Raises ValueError if unusable."""
    if isinstance(spec, str):
        spec = json.loads(spec)
    if not isinstance(spec, dict) or not isinstance(spec.get("parts"), list) or not spec["parts"]:
        raise ValueError("spec must be an object with a non-empty 'parts' list")
    warn, ids, total = [], set(), 0
    for i, part in enumerate(spec["parts"]):
        if not isinstance(part, dict):
            raise ValueError(f"part {i} is not an object")
        part.setdefault("id", f"p{i}")
        part["id"] = str(part["id"])
        if part["id"] in ids:
            part["id"] = f"{part['id']}_{i}"
        ids.add(part["id"])
        shape = str(part.get("shape", "box")).lower()
        if shape not in SHAPES:
            warn.append(f"part {part['id']}: unknown shape '{shape}', drawn as a box")
            shape = "box"
        part["shape"] = shape
        mat = str(part.get("material", "metal")).lower()
        if mat not in MATERIALS:
            warn.append(f"part {part['id']}: unknown material '{mat}', using metal")
            mat = "metal"
        part["material"] = mat
        for k in ("pos", "rot", "scale"):
            v = part.get(k)
            if v is not None and not (isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) for x in v)):
                warn.append(f"part {part['id']}: {k} must be [x,y,z]; ignored")
                part.pop(k)
        rep = part.get("repeat")
        n = 1
        if isinstance(rep, dict):
            n = max(1, min(int(rep.get("count") or 1), 360))
            rep["count"] = n
        total += n
    for part in spec["parts"]:
        if part.get("parent") and part["parent"] not in ids:
            warn.append(f"part {part['id']}: parent '{part['parent']}' not found; attached to the root")
            part.pop("parent")
    if total > 4000:
        raise ValueError(f"model has {total} pieces after repeats; keep it under 4000")
    spec.setdefault("style", "hologram")
    spec.setdefault("units", "cm")
    spec["_pieces"] = total
    return spec, warn


# ---------------------------------------------------------------- money tracker (bank / UPI SMS)

MONEY_FILE = DATA / "money.json"
_AMT = re.compile(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d{1,2})?)", re.I)
_DEBIT = re.compile(r"\b(debited|spent|paid|sent|withdrawn|purchased?|dr\.?|debit(?:ed)? by|txn of)(?!\w)", re.I)
_CREDIT = re.compile(r"\b(credited|received|deposited|refund(?:ed)?|cr\.?)(?!\w)", re.I)
_NOT_TXN = re.compile(r"\botp\b|one.time.password|will be debited|is due|due (?:date|on)|request(?:ed)? (?:money|rs|inr)|"
                      r"collect request|min(?:imum)? amount|statement|offer|cashback (?:of )?up ?to|\bwin\b|loan (?:approved|offer)|"
                      r"pre-approved|recharge now|failed|declined|reversed|auto.?pay (?:set|mandate)", re.I)
_STOP = r"(?=\s+(?:on|via|ref\w*|upi|avl|bal|using|from|for|a/c|ac)\b|[.,;(]|$)"
_MERCH_DEBIT = [
    re.compile(r"\b(?:to|paid to|sent to|trf to|transfer to)\s+(?:vpa\s+)?([\w.\-]+@[\w]+)", re.I),
    re.compile(r"\b(?:to|paid to|sent to|trf to|towards|at)\s+([A-Za-z][A-Za-z0-9 &'.\-]{2,34}?)" + _STOP, re.I),
    re.compile(r"info[:\s]+([A-Za-z0-9 *&/.\-]{3,30})", re.I),
]
_AMT2 = re.compile(r"\b(?:debited|credited|withdrawn)\s+(?:by|for|with)\s+([\d,]+(?:\.\d{1,2})?)\b", re.I)
_MERCH_DEBIT.append(re.compile(r"\bon\s+([A-Z][A-Z0-9 &*'.\-]{2,30}?)(?=\.\s|\.$|\s+avl|\s+ref|$)"))  # card: "spent ... on AMAZON PAY IN."
_MERCH_CREDIT = [
    re.compile(r"\b(?:from|by)\s+(?:vpa\s+)?([\w.\-]+@[\w]+)", re.I),
    re.compile(r"\b(?:from|by)\s+([A-Za-z][A-Za-z0-9 &'.\-]{2,30}?)" + _STOP, re.I),
]
CATEGORIES_MONEY = {
    "Food": "swiggy zomato domino pizza kfc mcdonald burger starbucks cafe restaurant eatsure zepto blinkit instamart "
            "bigbasket dunzo bakery biryani food",
    "Transport": "uber ola rapido irctc redbus metro petrol fuel hpcl bpcl iocl shell fastag parking makemytrip goibibo indigo",
    "Shopping": "amazon flipkart myntra ajio meesho nykaa croma reliance dmart decathlon lenskart snapdeal",
    "Bills": "airtel jio vodafone bsnl electricity tsspdcl bescom water gas broadband fibernet recharge bill",
    "Subscriptions": "netflix spotify prime hotstar youtube google play apple icloud openai chatgpt claude anthropic adobe microsoft",
    "Education": "college university fees coursera udemy unacademy byju exam",
    "Health": "pharmacy apollo medplus 1mg pharmeasy hospital clinic netmeds",
    "Cash": "atm cash withdrawal withdrawn",
}


def _txn_category(merchant: str, body: str) -> str:
    text = f"{merchant} {body}".lower()
    for cat, words in CATEGORIES_MONEY.items():
        if any(re.search(r"\b" + re.escape(w), text) for w in words.split()):
            return cat
    if "upi" in text or "@" in merchant:
        return "Transfers"
    return "Other"


def parse_txn(address: str, body: str, ts_ms: int) -> dict | None:
    if _NOT_TXN.search(body):
        return None
    m = _AMT.search(body) or _AMT2.search(body)
    if not m:
        return None
    d, c = _DEBIT.search(body), _CREDIT.search(body)
    if not d and not c:
        return None
    kind = "debit" if d and (not c or d.start() < c.start()) else "credit"
    try:
        amount = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    if amount <= 0 or amount > 10_000_000:
        return None
    merchant = ""
    for rx in (_MERCH_CREDIT if kind == "credit" else _MERCH_DEBIT):
        mm = rx.search(body)
        if mm:
            merchant = mm.group(1).strip(" .-")
            break
    raw_merchant = merchant
    if "@" in merchant:
        merchant = merchant.split("@")[0]
    merchant = re.sub(r"\s+", " ", merchant)[:40] or "Unknown"
    bank = re.sub(r"^[A-Z]{2}-", "", address or "").split("-")[0][:12]
    return {"id": hashlib.sha1(f"{address}|{ts_ms}|{body}".encode()).hexdigest()[:12],
            "date": datetime.fromtimestamp(ts_ms / 1000).isoformat(timespec="minutes"), "amount": round(amount, 2),
            "kind": kind, "merchant": merchant.title() if merchant.islower() else merchant,
            "category": "Income" if kind == "credit" else _txn_category(raw_merchant, body), "bank": bank,
            "body": body[:300]}


def parse_sms_dump(out: str) -> list[tuple[str, str, int]]:
    rows = []
    for chunk in re.split(r"(?:^|\n)Row: \d+ ", out):
        m = re.match(r"address=(.*?), body=(.*), date=(\d+)\s*$", chunk.strip(), re.S)
        if m:
            rows.append((m.group(1), m.group(2), int(m.group(3))))
    return rows


class Money:
    def __init__(self, path: Path = MONEY_FILE):
        self.path = path
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.data = {"txns": [], "budget": 0, "synced": None, "alerted": ""}

    def save(self):
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")

    def ingest(self, rows) -> int:
        have = {t["id"] for t in self.data["txns"]}
        added = 0
        for address, body, ts in rows:
            t = parse_txn(address, body, ts)
            if t and t["id"] not in have:
                self.data["txns"].append(t)
                have.add(t["id"])
                added += 1
        self.data["txns"].sort(key=lambda t: t["date"], reverse=True)
        self.data["txns"] = self.data["txns"][:3000]
        self.data["synced"] = datetime.now().isoformat(timespec="minutes")
        self.save()
        return added

    def month_spent(self) -> float:
        m0 = datetime.now().strftime("%Y-%m-01")
        return round(sum(t["amount"] for t in self.data["txns"] if t["kind"] == "debit" and t["date"] >= m0), 2)

    def summary(self, period: str = "month") -> dict:
        now = datetime.now()
        start = {"today": now.strftime("%Y-%m-%d"), "week": (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d"),
                 "month": now.strftime("%Y-%m-01"), "all": "0000"}.get(period, now.strftime("%Y-%m-01"))
        rows = [t for t in self.data["txns"] if t["date"] >= start]
        spent = [t for t in rows if t["kind"] == "debit"]
        cats, merch, days = {}, {}, {}
        for t in spent:
            cats[t["category"]] = cats.get(t["category"], 0) + t["amount"]
            merch[t["merchant"]] = merch.get(t["merchant"], 0) + t["amount"]
        d30 = (now - timedelta(days=29)).strftime("%Y-%m-%d")
        for t in self.data["txns"]:
            if t["kind"] == "debit" and t["date"] >= d30:
                days[t["date"][:10]] = days.get(t["date"][:10], 0) + t["amount"]
        budget = self.data.get("budget") or 0
        ms = self.month_spent()
        day_keys = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(29, -1, -1)]
        return {"period": period, "spent": round(sum(t["amount"] for t in spent), 2),
                "received": round(sum(t["amount"] for t in rows if t["kind"] == "credit"), 2), "count": len(spent),
                "categories": sorted(([k, round(v, 2)] for k, v in cats.items()), key=lambda x: -x[1]),
                "merchants": sorted(([k, round(v, 2)] for k, v in merch.items()), key=lambda x: -x[1])[:8],
                "daily": [[d, round(days.get(d, 0), 2)] for d in day_keys],
                "budget": budget, "month_spent": ms, "budget_pct": round(ms / budget * 100) if budget else None,
                "recent": [{k: v for k, v in t.items() if k != "body"} for t in self.data["txns"][:30]],
                "synced": self.data.get("synced")}

    def text(self, period: str = "month") -> str:
        if not self.data["txns"]:
            return "No transactions yet. Connect the phone and use money_sync to read bank and UPI texts."
        s = self.summary(period)
        out = (f"{period.title()}: spent Rs {s['spent']:,.0f} in {s['count']} payments, received Rs {s['received']:,.0f}.\n"
               "By category: " + (", ".join(f"{k} Rs {v:,.0f}" for k, v in s["categories"]) or "none") + "\n"
               "Top: " + (", ".join(f"{k} Rs {v:,.0f}" for k, v in s["merchants"][:5]) or "none"))
        if s["budget"]:
            out += f"\nMonthly budget Rs {s['budget']:,.0f}: {s['budget_pct']}% used (Rs {s['month_spent']:,.0f})."
        return out + f"\nLast synced {s['synced']}."
