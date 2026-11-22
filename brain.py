"""JARVIS second brain: document index, notes, tasks and conversation history.

Everything lives in jarvis-py/data (index, tasks, history) and jarvis-py/brain/notes
(markdown notes you can open in any editor). Search uses SQLite full-text search,
so it works offline and needs no extra services.
"""

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
NOTES = HERE / "brain" / "notes"
DATA.mkdir(exist_ok=True)
NOTES.mkdir(parents=True, exist_ok=True)

TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".json", ".py", ".java", ".js", ".ts", ".tsx", ".jsx",
            ".html", ".css", ".c", ".cpp", ".h", ".cs", ".go", ".rb", ".php", ".sql", ".xml", ".yml",
            ".yaml", ".ini", ".log", ".rtf", ".tex"}
DOC_EXT = {".pdf", ".docx"}
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".idea", ".vscode", "AppData",
             ".cache", "dist", "build", ".next", "target", "site-packages", "$RECYCLE.BIN"}
STOPWORDS = set("""
about above after again against all also although always among another answer any anyone anything are
around because been before being below between both but cannot could did does doing done down during each
either else enough even ever every example few find first following from further given good great had has
have having here hers herself himself however include including into itself just know last least less like
made make many might more most much must myself near need never next none note nothing often once only other
others ought ours ourselves over page pages part please same section shall should show since some such than
that their theirs them themselves then there these they thing things this those though through thus together
under until upon used uses using very want well were what when where whether which while whom whose will with
within without would year years your yours yourself yourselves click copy file files link links name number
true false null return value values type types text data list form line lines time date today also http https
www html com org pdf doc docs version figure table chapter unit total level step steps point points case
cases result results different important based within said says three four five second third
expected output input main not solution solutions status code system string week weeks course courses
demonstration transcripts transcript the and for are you can see now then lets okay yes
""".split())
CALENDAR_WORDS = set("""january february march april may june july august september october november december
monday tuesday wednesday thursday friday saturday sunday""".split())
MAX_FILE_MB = 15
MAX_CHARS = 200_000
CHUNK, OVERLAP = 1200, 200


def now_iso() -> str:
    return datetime.now().isoformat(timespec="minutes")


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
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


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        out = []
        for page in PdfReader(str(path)).pages:
            out.append(page.extract_text() or "")
            if sum(map(len, out)) > MAX_CHARS:
                break
        return "\n".join(out)
    if ext == ".docx":
        import docx
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    return path.read_text(encoding="utf-8", errors="ignore")


def fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 query: any of the words, best matches first."""
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 1][:12]
    return " OR ".join(f'"{w}"' for w in words)


class Brain:
    def __init__(self, default_folders: list[str], on_event=None):
        self.on_event = on_event or (lambda kind, text: None)
        self.db_path = DATA / "brain.db"
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.db_path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS docs (path TEXT PRIMARY KEY, folder TEXT, mtime REAL, chunks INT);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(path UNINDEXED, name, text);
            CREATE VIRTUAL TABLE IF NOT EXISTS history USING fts5(time UNINDEXED, role UNINDEXED, text);
        """)
        self.settings = _load(DATA / "brain.json", None)
        if self.settings is None:
            self.settings = {"folders": [f for f in default_folders if Path(f).is_dir()]}
            _save(DATA / "brain.json", self.settings)
        self.tasks = _load(DATA / "tasks.json", [])
        self.indexing: dict[str, dict] = {}   # folder -> progress

    # ------------------------------------------------------------ documents

    def folders(self) -> list[str]:
        return [str(NOTES)] + self.settings["folders"]

    def add_folder(self, folder: str) -> str:
        p = Path(folder).expanduser()
        if not p.is_dir():
            return f"{folder} is not a folder."
        if str(p) not in self.settings["folders"]:
            self.settings["folders"].append(str(p))
            _save(DATA / "brain.json", self.settings)
        self.index_async(str(p))
        return f"Indexing {p} in the background."

    def remove_folder(self, folder: str):
        self.settings["folders"] = [f for f in self.settings["folders"] if f != folder]
        _save(DATA / "brain.json", self.settings)
        with self.lock:
            rows = self.db.execute("SELECT path FROM docs WHERE folder = ?", (folder,)).fetchall()
            for (path,) in rows:
                self.db.execute("DELETE FROM chunks WHERE path = ?", (path,))
            self.db.execute("DELETE FROM docs WHERE folder = ?", (folder,))
            self.db.commit()

    def index_async(self, folder: str):
        if folder in self.indexing and self.indexing[folder].get("running"):
            return
        threading.Thread(target=self._index_folder, args=(folder,), daemon=True).start()

    def index_all(self):
        for f in self.folders():
            self.index_async(f)

    def _index_folder(self, folder: str):
        prog = self.indexing[folder] = {"running": True, "done": 0, "added": 0, "started": time.time()}
        seen = set()
        try:
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
                for name in files:
                    path = Path(root) / name
                    ext = path.suffix.lower()
                    if ext not in TEXT_EXT and ext not in DOC_EXT:
                        continue
                    seen.add(str(path))
                    prog["done"] += 1
                    try:
                        st = path.stat()
                        if st.st_size > MAX_FILE_MB * 2**20:
                            continue
                        if self.index_file(path, folder, st.st_mtime):
                            prog["added"] += 1
                    except Exception:
                        continue  # unreadable / locked / broken file: skip it
            with self.lock:  # forget files that were deleted since the last scan
                known = self.db.execute("SELECT path FROM docs WHERE folder = ?", (folder,)).fetchall()
                for (path,) in known:
                    if path not in seen:
                        self.db.execute("DELETE FROM chunks WHERE path = ?", (path,))
                        self.db.execute("DELETE FROM docs WHERE path = ?", (path,))
                self.db.commit()
        finally:
            prog["running"] = False
            if folder != str(NOTES) and prog["added"]:
                self.on_event("brain", f"Indexed {prog['added']} new or changed files in {Path(folder).name}")

    def index_file(self, path: Path, folder: str, mtime: float | None = None) -> bool:
        mtime = mtime or path.stat().st_mtime
        with self.lock:
            row = self.db.execute("SELECT mtime FROM docs WHERE path = ?", (str(path),)).fetchone()
        if row and abs(row[0] - mtime) < 1:
            return False  # unchanged since last index
        text = extract_text(path)[:MAX_CHARS]
        pieces = [text[i:i + CHUNK] for i in range(0, max(len(text), 1), CHUNK - OVERLAP)] if text.strip() else []
        with self.lock:
            self.db.execute("DELETE FROM chunks WHERE path = ?", (str(path),))
            self.db.executemany("INSERT INTO chunks (path, name, text) VALUES (?, ?, ?)",
                                [(str(path), path.name, p) for p in pieces])
            self.db.execute("INSERT OR REPLACE INTO docs VALUES (?, ?, ?, ?)", (str(path), folder, mtime, len(pieces)))
            self.db.commit()
        return True

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        with self.lock:
            rows = self.db.execute(
                "SELECT path, snippet(chunks, 2, '[', ']', ' ... ', 40) FROM chunks WHERE chunks MATCH ? "
                "ORDER BY bm25(chunks, 0, 4, 1) LIMIT ?", (q, limit * 3)).fetchall()
        out, per_file = [], {}
        for path, snip in rows:  # at most two hits per file, so results stay varied
            if per_file.get(path, 0) >= 2:
                continue
            per_file[path] = per_file.get(path, 0) + 1
            out.append({"path": path, "snippet": snip})
            if len(out) >= limit:
                break
        return out

    def doc_count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM docs WHERE folder != ?", (str(NOTES),)).fetchone()[0]

    def folder_stats(self) -> list[dict]:
        with self.lock:
            counts = dict(self.db.execute("SELECT folder, COUNT(*) FROM docs GROUP BY folder").fetchall())
        def label(f):  # "OneDrive\Documents" rather than two folders both called "Documents"
            try:
                return str(Path(f).relative_to(Path.home()))
            except ValueError:
                return f
        return [{"path": f, "name": label(f), "files": counts.get(f, 0),
                 "indexing": self.indexing.get(f, {}).get("running", False),
                 "scanned": self.indexing.get(f, {}).get("done", 0)}
                for f in self.settings["folders"]]

    # ------------------------------------------------------------ notes

    @staticmethod
    def _slug(title: str) -> str:
        return re.sub(r"[^\w\- ]", "", title).strip().replace(" ", "-")[:80] or "note"

    def save_note(self, title: str, content: str, tags: list[str] | None = None, append: bool = False) -> Path:
        path = NOTES / f"{self._slug(title)}.md"
        if append and path.exists():
            body = path.read_text(encoding="utf-8").rstrip() + f"\n\n## {now_iso()}\n{content.strip()}\n"
        else:
            tag_line = f"tags: {', '.join(tags)}\n" if tags else ""
            body = f"---\ntitle: {title}\n{tag_line}created: {now_iso()}\n---\n\n{content.strip()}\n"
        path.write_text(body, encoding="utf-8")
        self.index_file(path, str(NOTES))
        return path

    def list_notes(self) -> list[dict]:
        notes = []
        for p in sorted(NOTES.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            text = p.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^title:\s*(.+)$", text, re.M)
            body = re.sub(r"^---.*?---\s*", "", text, flags=re.S)
            notes.append({"name": p.name, "title": m.group(1).strip() if m else p.stem,
                          "preview": body[:160].strip(), "updated": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")})
        return notes

    def read_note(self, name: str) -> str | None:
        p = (NOTES / Path(name).name)
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def delete_note(self, name: str) -> bool:
        p = NOTES / Path(name).name
        if not p.is_file():
            return False
        p.unlink()
        with self.lock:
            self.db.execute("DELETE FROM chunks WHERE path = ?", (str(p),))
            self.db.execute("DELETE FROM docs WHERE path = ?", (str(p),))
            self.db.commit()
        return True

    # ------------------------------------------------------------ tasks

    def add_task(self, title: str, due: str | None = None) -> dict:
        task = {"id": uuid.uuid4().hex[:8], "title": title.strip(), "due": due or None,
                "done": False, "created": now_iso(), "notified": False}
        self.tasks.append(task)
        _save(DATA / "tasks.json", self.tasks)
        return task

    def update_task(self, task_id: str, **changes) -> dict | None:
        for t in self.tasks:
            if t["id"] == task_id:
                t.update(changes)
                _save(DATA / "tasks.json", self.tasks)
                return t
        return None

    def delete_task(self, task_id: str):
        self.tasks = [t for t in self.tasks if t["id"] != task_id]
        _save(DATA / "tasks.json", self.tasks)

    def open_tasks(self) -> list[dict]:
        return sorted([t for t in self.tasks if not t["done"]], key=lambda t: (t["due"] is None, t["due"] or ""))

    # ------------------------------------------------------------ knowledge graph

    def graph(self, extra_nodes: list[dict], extra_links: list[tuple], max_files: int = 420) -> dict:
        """Nodes + links for the dashboard's brain graph.

        Hubs are project folders, "skills" are the languages/tools your files use, and
        "topics" are subjects that recur across your prose documents (PDF, Markdown,
        text, Word). Files are a sample: documents first, then the most recent code.
        extra_nodes / extra_links add JARVIS's own things (memories, tasks, accounts...).
        """
        with self.lock:
            docs = self.db.execute("SELECT path, folder, mtime FROM docs").fetchall()
        nodes: dict[str, dict] = {}
        links: set[tuple[str, str]] = set()

        def node(nid, kind, label, **kw):
            if nid not in nodes:
                nodes[nid] = {"id": nid, "type": kind, "label": label, **kw}
            return nid

        node("core", "core", "JARVIS")
        roots = {f: node(f"d:{f}", "folder", self._label(f), path=f) for f in self.settings["folders"]}
        for r in roots.values():
            links.add(("core", r))

        # group files into projects: the first folder under each indexed root
        projects: dict[str, list] = {}
        for path, folder, mtime in docs:
            if folder == str(NOTES) or folder not in roots:
                continue
            rel = Path(path).relative_to(folder).parts if path.startswith(folder) else (Path(path).name,)
            key = str(Path(folder) / rel[0]) if len(rel) > 1 else folder
            projects.setdefault(key, []).append((path, folder, mtime))
        big = sorted((k for k in projects if k not in roots), key=lambda k: -len(projects[k]))[:45]
        for k in big:
            node(f"d:{k}", "project", Path(k).name, path=k, files=len(projects[k]))
            links.add((roots[projects[k][0][1]], f"d:{k}"))

        # skills from file types, linked to the projects that use them
        SKILLS = {".java": "Java", ".py": "Python", ".js": "JavaScript", ".jsx": "React", ".tsx": "React",
                  ".ts": "TypeScript", ".html": "HTML / CSS", ".css": "HTML / CSS", ".sql": "SQL",
                  ".c": "C / C++", ".cpp": "C / C++", ".cs": "C#", ".php": "PHP", ".go": "Go", ".ipynb": "Python"}
        for k in [*big, *roots]:
            counts: dict[str, int] = {}
            for path, _, _ in projects.get(k, []):
                s = SKILLS.get(Path(path).suffix.lower())
                if s:
                    counts[s] = counts.get(s, 0) + 1
            hub = f"d:{k}"
            for s, n in counts.items():
                if n >= 3:
                    links.add((node(f"s:{s}", "skill", s), hub))

        # topics: words that recur across several prose documents
        prose = [p for p, f, _ in docs if Path(p).suffix.lower() in (".pdf", ".md", ".txt", ".docx") and f in roots]
        topic_files: dict[str, list[str]] = {}
        if prose:
            # one pass over the index (looking files up one by one is a full scan each time)
            wanted, seen_chunks = set(prose), {}
            df: dict[str, set] = {}
            with self.lock:
                rows = self.db.execute("SELECT path, text FROM chunks").fetchall()
            for p, text in rows:
                if p not in wanted or seen_chunks.get(p, 0) >= 6:
                    continue
                seen_chunks[p] = seen_chunks.get(p, 0) + 1
                # proper nouns and acronyms mid-sentence ("... using Python and DBMS ...") name real subjects
                for w in set(re.findall(r"(?<=[a-z,;:] )([A-Z][a-z]{3,15}|[A-Z]{2,8}s?)\b", text)):
                    k = w.lower()
                    if k not in STOPWORDS and k not in CALENDAR_WORDS:
                        df.setdefault(w if w.isupper() else w.capitalize(), set()).add(p)
            limit = max(3, int(len(prose) * 0.2))
            ranked = sorted((w for w, s in df.items() if 3 <= len(s) <= limit), key=lambda w: -len(df[w]))[:40]
            for w in ranked:
                topic_files[w] = sorted(df[w])[:6]

        # sample files: documents that carry topics first, then the newest of each project
        chosen: dict[str, tuple] = {}
        by_path = {p: (p, f, m) for p, f, m in docs}
        for files in topic_files.values():
            for p in files:
                if len(chosen) < max_files // 2:
                    chosen[p] = by_path[p]
        groups = [sorted(projects[k], key=lambda d: -d[2]) for k in [*big, *roots] if k in projects]
        i = 0
        while len(chosen) < max_files and any(i < len(g) for g in groups):
            for g in groups:
                if i < len(g) and len(chosen) < max_files:
                    chosen.setdefault(g[i][0], g[i])
            i += 1
        for path, folder, mtime in chosen.values():
            rel = Path(path).relative_to(folder).parts if path.startswith(folder) else ()
            key = str(Path(folder) / rel[0]) if len(rel) > 1 else folder
            hub = f"d:{key}" if f"d:{key}" in nodes else roots.get(folder)
            fid = node(f"f:{path}", "file", Path(path).name, path=path, mtime=mtime, ext=Path(path).suffix.lower())
            if hub:
                links.add((hub, fid))
        for w, files in topic_files.items():
            tid = node(f"c:{w}", "topic", w)
            for p in files:
                if f"f:{p}" in nodes:
                    links.add((tid, f"f:{p}"))

        # notes, linked to the topics they mention
        for n in self.list_notes():
            nid = node(f"n:{n['name']}", "note", n["title"], path=str(NOTES / n["name"]), mtime=n["updated"])
            links.add(("core", nid))
            text = (self.read_note(n["name"]) or "").lower()
            for w in topic_files:
                if re.search(rf"\b{re.escape(w.lower())}\b", text):
                    links.add((f"c:{w}", nid))

        for n in extra_nodes:
            node(n["id"], n["type"], n["label"], **{k: v for k, v in n.items() if k not in ("id", "type", "label")})
        links |= {l for l in extra_links if l[0] in nodes and l[1] in nodes}

        degree: dict[str, int] = {}
        for a, b in links:
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        for n in nodes.values():
            n["degree"] = degree.get(n["id"], 0)
        return {"nodes": list(nodes.values()), "links": [{"source": a, "target": b} for a, b in links],
                "built": now_iso(), "total_docs": len(docs)}

    @staticmethod
    def _label(folder: str) -> str:
        try:
            return str(Path(folder).relative_to(Path.home()))
        except ValueError:
            return folder

    def preview(self, path: str, chars: int = 900) -> str:
        """First part of an indexed file or note, for the graph inspector."""
        with self.lock:
            rows = self.db.execute("SELECT text FROM chunks WHERE path = ? LIMIT 2", (path,)).fetchall()
        return ("\n".join(t for (t,) in rows))[:chars]

    def is_known_path(self, path: str) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM docs WHERE path = ?", (path,)).fetchone() is not None

    # ------------------------------------------------------------ history

    def log_exchange(self, user: str, reply: str, tools: list[str]):
        item = {"time": now_iso(), "user": user, "jarvis": reply, "tools": tools}
        with open(DATA / "conversations.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        with self.lock:
            self.db.executemany("INSERT INTO history (time, role, text) VALUES (?, ?, ?)",
                                [(item["time"], "user", user), (item["time"], "jarvis", reply)])
            self.db.commit()

    def recent_history(self, n: int = 40) -> list[dict]:
        try:
            lines = (DATA / "conversations.jsonl").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        out = []
        for line in lines[-n:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out

    def search_history(self, query: str, limit: int = 10) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        with self.lock:
            rows = self.db.execute(
                "SELECT time, role, snippet(history, 2, '[', ']', ' ... ', 30) FROM history WHERE history MATCH ? "
                "ORDER BY bm25(history) LIMIT ?", (q, limit)).fetchall()
        return [{"time": t, "role": r, "text": s} for t, r, s in rows]

    def history_count(self) -> int:
        try:
            with open(DATA / "conversations.jsonl", encoding="utf-8") as f:
                return sum(1 for _ in f)
        except FileNotFoundError:
            return 0
