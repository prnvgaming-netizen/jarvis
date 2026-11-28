"""JARVIS Studio: analysis, visuals, PC health, self-analytics and scheduled routines.

Everything JARVIS makes here (charts, diagrams, 3D scenes, hologram images, analysis
reports) is saved as a Studio item under data/studio and shown on the /studio page.
"""

import ast
import json
import os
import re
import subprocess
import sys
import time
import uuid
try:
    import winreg  # Windows only; None inside the Linux Docker image
except ImportError:
    winreg = None
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import psutil
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

HERE = Path(__file__).parent
DATA = HERE / "data"
STUDIO = DATA / "studio"
STUDIO.mkdir(parents=True, exist_ok=True)
PYTHON = str(Path(sys.executable).with_name("python.exe")) if Path(sys.executable).with_name("python.exe").exists() else sys.executable
RUN_TIMEOUT = 180
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# ================================================================== studio items

class Studio:
    """Gallery of everything JARVIS produced; newest first."""

    def __init__(self, on_change=lambda item: None):
        self.path = STUDIO / "items.json"
        self.items: list[dict] = _load(self.path, [])
        self.on_change = on_change

    def add(self, kind: str, title: str, **fields) -> dict:
        item = {"id": uuid.uuid4().hex[:8], "kind": kind, "title": title.strip()[:120] or kind.title(),
                "created": _now(), **fields}
        self.items.insert(0, item)
        self.items = self.items[:200]
        _save(self.path, self.items)
        self.on_change(item)
        return item

    def update(self, item_id: str, **fields) -> dict | None:
        item = self.get(item_id)
        if item:
            item.update(fields, updated=_now())
            _save(self.path, self.items)
            self.on_change(item)
        return item

    def get(self, item_id: str) -> dict | None:
        return next((i for i in self.items if i["id"] == item_id), None)

    def delete(self, item_id: str) -> bool:
        before = len(self.items)
        self.items = [i for i in self.items if i["id"] != item_id]
        _save(self.path, self.items)
        return len(self.items) < before

    def folder(self) -> Path:
        d = STUDIO / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
        d.mkdir(parents=True, exist_ok=True)
        return d


def rel(path: Path) -> str:
    """URL path under /studio-files for a file inside data/studio."""
    return path.resolve().relative_to(STUDIO.resolve()).as_posix()


# ================================================================== python analysis

PRELUDE = """
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams.update({"figure.dpi": 130, "figure.figsize": (9, 5), "axes.grid": True, "grid.alpha": .3,
                     "axes.spines.top": False, "axes.spines.right": False, "font.size": 10})
"""


def run_python(code: str, title: str) -> tuple[dict, str]:
    """Runs analysis code in a separate process inside its own output folder.
    Returns (studio-item fields, text report for the model)."""
    out = STUDIO / ("run-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
    out.mkdir(parents=True)
    script = out / "analysis.py"
    script.write_text(PRELUDE + "\n" + code, encoding="utf-8")
    t0 = time.time()
    try:
        p = subprocess.run([PYTHON, str(script)], cwd=out, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=RUN_TIMEOUT, creationflags=NO_WINDOW,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "MPLBACKEND": "Agg"})
        stdout, stderr, ok = p.stdout, p.stderr, p.returncode == 0
    except subprocess.TimeoutExpired:
        stdout, stderr, ok = "", f"Stopped after {RUN_TIMEOUT} seconds.", False
    secs = round(time.time() - t0, 1)
    files = sorted(f for f in out.iterdir() if f.name != "analysis.py")
    images = [rel(f) for f in files if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".svg")]
    others = [rel(f) for f in files if f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".svg")]
    item = {"code": code, "stdout": stdout[-20000:], "stderr": stderr[-6000:], "ok": ok, "seconds": secs,
            "images": images, "files": others}
    report = [f"{'Finished' if ok else 'FAILED'} in {secs}s."]
    if stdout.strip():
        report.append("Output:\n" + stdout[-6000:])
    if stderr.strip() and not ok:
        report.append("Error:\n" + stderr[-3000:])
    if images or others:
        report.append("Saved files: " + ", ".join(Path(x).name for x in images + others))
    return item, "\n\n".join(report)


# ================================================================== UML from source code

JAVA_TYPE = re.compile(
    r"^\s*(?:public\s+|protected\s+|private\s+)?(?:static\s+)?(?:final\s+|abstract\s+|sealed\s+)*"
    r"(class|interface|enum|record)\s+(\w+)(?:<[^>{]*>)?(\s*\([^)]*\))?\s*(?:extends\s+([\w.<>, ]+?))?\s*(?:implements\s+([\w.<>, ]+?))?\s*\{",
    re.M)
JAVA_FIELD = re.compile(r"^ {4}(private|protected|public)\s+(?:static\s+)?(?:final\s+)?([\w.<>\[\], ?]+?)\s+(\w+)\s*(?:=[^;]*)?;", re.M)
JAVA_METHOD = re.compile(r"^ {4}(public|protected|private)?[ \t]*(?:static\s+)?(?:final\s+)?(?:synchronized\s+)?"
                         r"(?:<[^>]+>\s+)?([\w.<>\[\], ?]+?)\s+(\w+)\s*\(([^)]*)\)\s*(?:throws [\w., ]+)?\s*\{", re.M)
VIS = {"public": "+", "private": "-", "protected": "#", None: "~", "": "~"}


def _simple(t: str) -> str:
    return re.sub(r"\s+", "", t).replace("<", "~").replace(">", "~").split(".")[-1]


def uml_from_code(root: str, max_classes: int = 40) -> tuple[str, int]:
    """Builds a Mermaid class diagram from Java or Python sources under root."""
    base = Path(root).expanduser()
    if not base.exists():
        raise FileNotFoundError(f"{root} doesn't exist")
    files = [base] if base.is_file() else [p for p in base.rglob("*") if p.suffix in (".java", ".py")
                                             and not any(x in p.parts for x in (".venv", "node_modules", "__pycache__", "out", "build", "target"))]
    classes: dict[str, dict] = {}
    for f in files[:400]:
        try:
            src = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if f.suffix == ".java":
            for m in JAVA_TYPE.finditer(src):
                kind, name, rec_params, ext, impl = m.groups()
                body = src[m.end():]
                fields = [(VIS.get(v), _simple(t), n) for v, t, n in JAVA_FIELD.findall(body[:6000])][:8]
                if kind == "record" and rec_params:
                    fields = [("+", _simple(p.strip().rsplit(" ", 1)[0]), p.strip().rsplit(" ", 1)[-1])
                              for p in rec_params.strip()[1:-1].split(",") if p.strip()][:8]
                methods = []
                for v, r, n, a_ in JAVA_METHOD.findall(body[:12000]):
                    if r in ("return", "new", "else", "record", "class", "interface", "enum") or n in ("if", "for", "while", "switch", "catch"):
                        continue
                    if r in VIS:  # constructor: the "type" we matched is really the visibility
                        v, r = r, ""
                    methods.append((VIS.get(v), _simple(r) if r else "", n, len([a for a in a_.split(",") if a.strip()])))
                methods = methods[:10]
                classes[name] = {"kind": kind, "ext": [_simple(x) for x in (ext or "").split(",") if x.strip()],
                                 "impl": [_simple(x) for x in (impl or "").split(",") if x.strip()],
                                 "fields": fields, "methods": methods}
        else:
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    fields, methods = [], []
                    for b in node.body:
                        if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            methods.append(("-" if b.name.startswith("_") and not b.name.startswith("__") else "+",
                                            "", b.name, max(0, len(b.args.args) - 1)))
                        elif isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                            fields.append(("+", ast.unparse(b.annotation)[:20], b.target.id))
                    classes[node.name] = {"kind": "class", "ext": [ast.unparse(x).split(".")[-1] for x in node.bases],
                                          "impl": [], "fields": fields[:8], "methods": methods[:10]}
    if not classes:
        raise ValueError("No classes found there.")
    names = list(classes)[:max_classes]
    lines = ["classDiagram", "  direction LR"]
    for n in names:
        c = classes[n]
        lines.append(f"  class {n} {{")
        if c["kind"] in ("interface", "enum", "record"):
            lines.append(f"    <<{c['kind']}>>")
        lines += [f"    {v}{t} {fn}" for v, t, fn in c["fields"]]
        lines += [f"    {v}{mn}({'…' if argc else ''}) {r}".rstrip() for v, r, mn, argc in c["methods"]]
        lines.append("  }")
    known = set(names)
    seen = set()
    for n in names:
        c = classes[n]
        for p in c["ext"]:
            if p in known:
                lines.append(f"  {p} <|-- {n}")
        for p in c["impl"]:
            if p in known:
                lines.append(f"  {p} <|.. {n}")
        for _, t, _ in c["fields"]:
            for other in known:
                if other != n and re.search(rf"\b{other}\b", t) and (n, other) not in seen:
                    seen.add((n, other))
                    lines.append(f"  {n} --> {other}")
    return "\n".join(lines), len(names)


# ================================================================== hologram image

def hologram_image(src: Path, dest: Path, tint=(63, 216, 255)) -> Path:
    """Turns any photo or screenshot into a sci-fi hologram: cyan glow, scanlines, chromatic edge."""
    im = Image.open(src).convert("RGB")
    im.thumbnail((1600, 1600))
    w, h = im.size
    gray = ImageOps.autocontrast(ImageOps.grayscale(im), cutoff=1)
    edges = gray.filter(ImageFilter.FIND_EDGES).point(lambda v: min(255, v * 3))
    base = ImageChops.screen(gray.point(lambda v: int(v * .75)), edges)
    holo = ImageOps.colorize(base, black=(2, 8, 18), white=tint, mid=(tint[0] // 3, tint[1] // 2, tint[2] // 2))
    glow = holo.filter(ImageFilter.GaussianBlur(radius=max(4, w // 160)))
    holo = ImageChops.screen(holo, ImageEnhance.Brightness(glow).enhance(.9))
    # chromatic aberration: shift the red channel left, blue right
    r, g, b = holo.split()
    shift = max(2, w // 400)
    holo = Image.merge("RGB", (ImageChops.offset(r, -shift, 0), g, ImageChops.offset(b, shift, 0)))
    # scanlines
    lines = Image.new("L", (w, h), 255)
    px = lines.load()
    for y in range(0, h, 3):
        for x in range(w):
            px[x, y] = 150
    holo = ImageChops.multiply(holo, Image.merge("RGB", (lines, lines, lines)))
    # soft vignette
    mask = Image.new("L", (w, h), 0)
    from PIL import ImageDraw
    ImageDraw.Draw(mask).ellipse((-w * .15, -h * .15, w * 1.15, h * 1.15), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=w // 10))
    holo = Image.composite(holo, Image.new("RGB", (w, h), (1, 6, 14)), mask)
    holo.save(dest)
    return dest


# ================================================================== PC health

def _startup_apps() -> list[dict]:
    apps = []
    for hive, hname in ((winreg.HKEY_CURRENT_USER, "user"), (winreg.HKEY_LOCAL_MACHINE, "all users")):
        for key in (r"Software\Microsoft\Windows\CurrentVersion\Run",):
            try:
                with winreg.OpenKey(hive, key) as k:
                    i = 0
                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        apps.append({"name": name, "scope": hname, "command": str(value)[:160]})
                        i += 1
            except OSError:
                pass
    folder = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup"
    if folder.exists():
        apps += [{"name": f.stem, "scope": "startup folder", "command": f.name} for f in folder.iterdir() if f.suffix.lower() in (".lnk", ".bat", ".exe", ".url")]
    return apps


def pc_health() -> dict:
    vm, sm = psutil.virtual_memory(), psutil.swap_memory()
    cpu = psutil.cpu_percent(interval=0.6)
    per_name_mem, per_name_cpu, counts = defaultdict(int), defaultdict(float), Counter()
    procs = list(psutil.process_iter(["name", "memory_info"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.8)
    for p in procs:
        try:
            name = (p.info["name"] or "?").removesuffix(".exe")
            if name in ("System Idle Process", "Idle"):
                continue
            per_name_mem[name] += p.info["memory_info"].rss if p.info["memory_info"] else 0
            per_name_cpu[name] += p.cpu_percent(None) / psutil.cpu_count()
            counts[name] += 1
        except psutil.Error:
            continue
    top_mem = sorted(per_name_mem.items(), key=lambda kv: -kv[1])[:12]
    top_cpu = sorted(per_name_cpu.items(), key=lambda kv: -kv[1])[:8]
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
            disks.append({"drive": part.mountpoint, "total_gb": round(u.total / 2**30), "free_gb": round(u.free / 2**30, 1), "percent": u.percent})
        except OSError:
            continue
    bat = psutil.sensors_battery()
    battery = {"percent": round(bat.percent), "plugged": bat.power_plugged,
               "minutes_left": None if bat.secsleft in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) else bat.secsleft // 60} if bat else None
    uptime_h = round((time.time() - psutil.boot_time()) / 3600, 1)
    startup = _startup_apps()

    tips, score = [], 100
    if vm.percent >= 85:
        score -= 30
        tips.append(f"Memory is {vm.percent:.0f}% full. Biggest users: " + ", ".join(f"{n} ({b / 2**30:.1f} GB)" for n, b in top_mem[:3]) + ". Close the ones you aren't using.")
    elif vm.percent >= 70:
        score -= 15
        tips.append(f"Memory is {vm.percent:.0f}% used. {top_mem[0][0]} alone uses {top_mem[0][1] / 2**30:.1f} GB.")
    if cpu >= 80:
        score -= 20
        tips.append(f"CPU is busy ({cpu:.0f}%). Top: " + ", ".join(f"{n} {c:.0f}%" for n, c in top_cpu[:3]) + ".")
    for d in disks:
        if d["percent"] >= 90:
            score -= 20
            tips.append(f"Drive {d['drive']} is {d['percent']:.0f}% full ({d['free_gb']} GB free). Clear Downloads or temp files.")
    if len(startup) > 10:
        score -= 10
        tips.append(f"{len(startup)} apps start with Windows; disabling unneeded ones speeds up boot.")
    if uptime_h > 72:
        score -= 5
        tips.append(f"The PC has been on for {uptime_h:.0f} hours; a restart clears leaked memory.")
    if battery and battery["percent"] < 20 and not battery["plugged"]:
        score -= 10
        tips.append(f"Battery is at {battery['percent']}% and not charging.")
    if not tips:
        tips.append("Everything looks healthy.")
    return {"time": _now(), "score": max(0, score), "cpu_percent": cpu, "cores": psutil.cpu_count(),
            "ram": {"percent": vm.percent, "used_gb": round(vm.used / 2**30, 1), "total_gb": round(vm.total / 2**30, 1)},
            "swap_percent": sm.percent, "process_count": len(procs), "uptime_hours": uptime_h,
            "top_memory": [{"name": n, "gb": round(b / 2**30, 2), "count": counts[n]} for n, b in top_mem],
            "top_cpu": [{"name": n, "percent": round(c, 1)} for n, c in top_cpu],
            "disks": disks, "battery": battery, "startup_apps": startup, "tips": tips}


def health_text(h: dict) -> str:
    lines = [f"Health score {h['score']}/100. CPU {h['cpu_percent']:.0f}% on {h['cores']} cores; RAM {h['ram']['used_gb']}/{h['ram']['total_gb']} GB ({h['ram']['percent']:.0f}%); "
             f"{h['process_count']} processes; up {h['uptime_hours']} h."]
    lines.append("Top memory: " + ", ".join(f"{p['name']} {p['gb']} GB" for p in h["top_memory"][:6]))
    lines.append("Top CPU: " + ", ".join(f"{p['name']} {p['percent']}%" for p in h["top_cpu"][:5]))
    lines.append("Disks: " + ", ".join(f"{d['drive']} {d['percent']:.0f}% used, {d['free_gb']} GB free" for d in h["disks"]))
    if h["battery"]:
        b = h["battery"]
        lines.append(f"Battery {b['percent']}% {'charging' if b['plugged'] else 'on battery'}")
    lines.append(f"Startup apps ({len(h['startup_apps'])}): " + ", ".join(a["name"] for a in h["startup_apps"][:15]))
    lines.append("Advice: " + " ".join(h["tips"]))
    return "\n".join(lines)


# ================================================================== self-analytics

METRICS = DATA / "metrics.jsonl"


def record_turn(channel: str, seconds: float, first_token: float | None, tools: list[str], error: bool):
    with open(METRICS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": _now(), "channel": channel, "seconds": round(seconds, 2),
                            "first_token": None if first_token is None else round(first_token, 2),
                            "tools": tools, "error": error}) + "\n")


def _jsonl(path: Path) -> list[dict]:
    out = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except FileNotFoundError:
        pass
    return out


def _tool_label(name: str) -> str:
    return name.removeprefix("mcp__claude_ai_").removeprefix("mcp__").split("__")[-1].replace("_", " ")


def analytics(days: int = 14, crt_summary: dict | None = None) -> dict:
    convs = _jsonl(DATA / "conversations.jsonl")
    metrics = _jsonl(METRICS)
    since = datetime.now() - timedelta(days=days - 1)
    day_keys = [(since + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    per_day = {d: 0 for d in day_keys}
    hours = [0] * 24
    tools = Counter()
    for c in convs:
        t = c.get("time", "")[:19]
        try:
            dt = datetime.fromisoformat(t)
        except ValueError:
            continue
        if dt.strftime("%Y-%m-%d") in per_day:
            per_day[dt.strftime("%Y-%m-%d")] += 1
        hours[dt.hour] += 1
        tools.update(_tool_label(x) for x in c.get("tools", []))
    secs = sorted(m["seconds"] for m in metrics if not m.get("error"))
    firsts = sorted(m["first_token"] for m in metrics if m.get("first_token") is not None)
    pct = lambda xs, p: xs[min(len(xs) - 1, int(len(xs) * p))] if xs else None
    errors = sum(1 for m in metrics if m.get("error"))
    return {
        "total_turns": len(convs), "days": [{"day": d, "turns": n} for d, n in per_day.items()],
        "hours": hours, "top_tools": [{"tool": t, "count": n} for t, n in tools.most_common(12)],
        "tool_calls": sum(tools.values()),
        "response": {"measured": len(metrics), "median_s": pct(secs, .5), "p90_s": pct(secs, .9),
                     "first_token_median_s": pct(firsts, .5), "errors": errors},
        "crt": crt_summary,
    }


def analytics_text(a: dict) -> str:
    busiest = max(a["days"], key=lambda d: d["turns"]) if a["days"] else None
    r = a["response"]
    parts = [f"{a['total_turns']} conversations in total, {sum(d['turns'] for d in a['days'])} in the last {len(a['days'])} days"
             + (f" (busiest {busiest['day']}: {busiest['turns']})." if busiest and busiest["turns"] else ".")]
    if a["top_tools"]:
        parts.append("Most used tools: " + ", ".join(f"{t['tool']} ({t['count']})" for t in a["top_tools"][:6]) + ".")
    if r["measured"]:
        parts.append(f"Median reply {r['median_s']}s, 90th percentile {r['p90_s']}s, first words after {r['first_token_median_s']}s; {r['errors']} errors in {r['measured']} timed replies.")
    peak = max(range(24), key=lambda h: a["hours"][h])
    if a["hours"][peak]:
        parts.append(f"You talk to me most around {peak:02d}:00.")
    if a.get("crt"):
        parts.append(f"CRT practice: {a['crt']['solved']}/{a['crt']['total']} solved.")
    return " ".join(parts)


# ================================================================== scheduled routines

ROUTINE_RE = re.compile(r"^(daily|weekdays|weekends)\s+(\d{1,2}):(\d{2})$|^every\s+(\d+)\s*(m|min|minutes|h|hours)$|^once\s+(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2})$", re.I)


class Routines:
    """Instructions JARVIS carries out by itself on a schedule (as background agents)."""

    def __init__(self):
        self.path = DATA / "routines.json"
        self.items: list[dict] = _load(self.path, [])

    def save(self):
        _save(self.path, self.items)

    @staticmethod
    def parse(when: str) -> str:
        w = " ".join(when.strip().lower().split())
        m = ROUTINE_RE.match(w)
        if not m:
            raise ValueError("Use 'daily HH:MM', 'weekdays HH:MM', 'weekends HH:MM', 'every N minutes', 'every N hours' or 'once YYYY-MM-DD HH:MM'.")
        if m.group(1):
            h, mi = int(m.group(2)), int(m.group(3))
            if h > 23 or mi > 59:
                raise ValueError("Invalid time of day.")
            return f"{m.group(1)} {h:02d}:{mi:02d}"
        if m.group(4):
            n = int(m.group(4))
            mins = n * 60 if m.group(5).startswith("h") else n
            if mins < 5:
                raise ValueError("The shortest interval is 5 minutes.")
            return f"every {mins} minutes"
        return "once " + m.group(6).replace(" ", "T")

    def add(self, name: str, when: str, instruction: str) -> dict:
        if not name.strip() or not instruction.strip():
            raise ValueError("A routine needs a name and an instruction.")
        r = {"id": uuid.uuid4().hex[:6], "name": name.strip()[:60], "when": self.parse(when), "instruction": instruction.strip(),
             "enabled": True, "created": _now(), "last_run": None, "runs": 0}
        self.items.append(r)
        self.save()
        return r

    def remove(self, rid: str) -> bool:
        before = len(self.items)
        self.items = [r for r in self.items if r["id"] != rid]
        self.save()
        return len(self.items) < before

    def get(self, rid: str) -> dict | None:
        return next((r for r in self.items if r["id"] == rid), None)

    def due(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        out = []
        for r in self.items:
            if not r.get("enabled"):
                continue
            last = datetime.fromisoformat(r["last_run"]) if r.get("last_run") else None
            kind, _, rest = r["when"].partition(" ")
            if kind in ("daily", "weekdays", "weekends"):
                if (kind == "weekdays" and now.weekday() >= 5) or (kind == "weekends" and now.weekday() < 5):
                    continue
                at = now.replace(hour=int(rest[:2]), minute=int(rest[3:5]), second=0, microsecond=0)
                if at <= now <= at + timedelta(hours=2) and (not last or last < at):
                    out.append(r)
            elif kind == "every":
                mins = int(rest.split()[0])
                if not last or now - last >= timedelta(minutes=mins):
                    out.append(r)
            elif kind == "once":
                at = datetime.fromisoformat(rest)
                if now >= at and not last:
                    out.append(r)
        return out

    def mark_ran(self, r: dict):
        r["last_run"] = _now()
        r["runs"] = r.get("runs", 0) + 1
        if r["when"].startswith("once"):
            r["enabled"] = False
        self.save()

    def text(self) -> str:
        return "\n".join(f"{r['id']}: {r['name']} - {r['when']}{'' if r['enabled'] else ' (off)'} - runs {r['runs']}, last {r['last_run'] or 'never'}\n   {r['instruction'][:160]}"
                         for r in self.items) or "(no routines yet)"
