"""Local brain: an LLM running on this PC's GPU, used when Claude is unavailable (usage limit reached, offline)
or when the user picks it.

Two backends:
  * llama.cpp  - JARVIS's own fine-tuned Qwen3.5-4B (base GGUF + the JARVIS LoRA trained on 3,780 JARVIS tool-calling
                 examples; 98% right tool on held-out requests vs 76% for Qwen 9B). Used when its files exist.
  * Ollama     - any Ollama model (default qwen3.5:9b), the fallback.

It talks to Ollama's /api/chat with tool calling and runs JARVIS's own in-process
tools (the same @tool functions the Claude sessions use), through the same
permission gate, so policy is identical whichever brain answers."""

import asyncio
import base64
import io
import json
import os
import re
import shutil
import time
import subprocess
from pathlib import Path

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("JARVIS_LOCAL_MODEL", "qwen3.5:9b")

# ---- llama.cpp backend: the fine-tuned JARVIS model (training/llm, see training/README)
LLM_DIR = Path(__file__).parent / "training" / "llm"
LC_EXE = LLM_DIR / "llamacpp-cuda" / "llama-server.exe"
LC_BASE = LLM_DIR / "base" / "Qwen3.5-4B-Q4_K_M.gguf"
LC_LORA = LLM_DIR / "jarvis-qwen-4b-lora-r2-f16.gguf"  # round 2 (new skills 57% -> 79% tool+args); round 1 kept as backup
LC_PORT = int(os.environ.get("JARVIS_LLAMACPP_PORT", "8091"))
LC_URL = f"http://127.0.0.1:{LC_PORT}"
BACKEND = os.environ.get("JARVIS_LOCAL_BACKEND") or (
    "llamacpp" if LC_EXE.exists() and LC_BASE.exists() and LC_LORA.exists() else "ollama")
LOCAL_MODEL = "jarvis-qwen-4b (fine-tuned)" if BACKEND == "llamacpp" else OLLAMA_MODEL
_lc = {"proc": None}
NUM_CTX = 8192             # keeps the whole model on the 8 GB RTX 5050 (16K spills onto the CPU)
MAX_ROUNDS = 8             # tool-call rounds per question
HISTORY_TOKENS = 3200      # what's left of the 8K window after the persona and the tool list (rough: 1 token ~ 3 chars)
# Optional bigger model for hard questions, e.g. "qwen3.6:27b" (ollama pull it first). Slow on an 8 GB GPU; meant for
# PCs with 16 GB+ of VRAM. Empty = always use LOCAL_MODEL.
BIG_MODEL = os.environ.get("JARVIS_LOCAL_BIG_MODEL", "")
HARD = re.compile(r"\b(why|how (?:do|does|can|would|should)|explain|compare|difference|plan|analy[sz]e|summari[sz]e|write|"
                  r"draft|calculate|solve|debug|fix|decide|should i|pros and cons|step by step|if (?:yes|not|it)|and then|"
                  r"after that)\b", re.I)
_caps: dict = {}           # model -> capabilities (vision, thinking, tools)
_installed: dict = {"at": 0.0, "names": set()}
_HTTP: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    """One reusable client (Ollama is plain http on this PC, so no certificates to load each time)."""
    global _HTTP
    if _HTTP is None or _HTTP.is_closed:
        _HTTP = httpx.AsyncClient(verify=False, timeout=httpx.Timeout(300, connect=5))
    return _HTTP


TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


def find_ollama() -> str | None:
    exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(exe) if exe.exists() else shutil.which("ollama")


def json_schema(schema) -> dict:
    """SDK tools take either {"name": type} or a full JSON schema; Ollama wants the latter."""
    if isinstance(schema, dict) and schema.get("type") == "object":
        return schema
    props = {k: {"type": TYPES.get(v, "string")} for k, v in (schema or {}).items()}
    return {"type": "object", "properties": props, "required": list(props)}


async def _lc_alive() -> bool:
    try:
        return (await _http().get(LC_URL + "/health", timeout=2)).status_code == 200
    except httpx.HTTPError:
        return False


async def _lc_start() -> bool:
    """Start llama-server with the JARVIS LoRA on the GPU (frees Ollama's VRAM first)."""
    if await _lc_alive():
        return True
    await _ollama_unload()
    log = open(Path(__file__).parent / "data" / "llama-server.log", "a", encoding="utf-8")
    _lc["proc"] = subprocess.Popen(
        [str(LC_EXE), "-m", str(LC_BASE), "--lora", str(LC_LORA), "--jinja", "-ngl", "99", "-c", str(NUM_CTX),
         "-fa", "on", "--cache-reuse", "256",
         "-np", "1", "--port", str(LC_PORT), "--host", "127.0.0.1"],
        cwd=str(LC_EXE.parent), stdout=log, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(120):
        await asyncio.sleep(0.5)
        if await _lc_alive():
            return True
        if _lc["proc"].poll() is not None:
            return False
    return False


async def ensure_running() -> bool:
    """Is the local model server answering? If it's installed but not running, start it."""
    if BACKEND == "llamacpp":
        return await _lc_start()
    http = _http()
    try:
        await http.get(OLLAMA_URL + "/api/version", timeout=3)
        return True
    except httpx.HTTPError:
        pass
    exe = find_ollama()
    if not exe:
        return False
    subprocess.Popen([exe, "serve"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        await asyncio.sleep(0.5)
        try:
            await http.get(OLLAMA_URL + "/api/version", timeout=3)
            return True
        except httpx.HTTPError:
            pass
    return False


async def status() -> dict:
    """{installed, running, model, ready} for the dashboard."""
    if BACKEND == "llamacpp":
        up = await _lc_alive()
        return {"installed": True, "running": up, "model": LOCAL_MODEL, "ready": up, "backend": "llama.cpp"}
    out = {"installed": bool(find_ollama()), "running": False, "model": LOCAL_MODEL, "ready": False}
    try:
        tags = (await _http().get(OLLAMA_URL + "/api/tags", timeout=2)).json().get("models", [])
        out["running"] = True
        out["ready"] = any(m.get("name") == LOCAL_MODEL for m in tags)
    except (httpx.HTTPError, ValueError):
        pass
    return out


def is_hard(text: str) -> bool:
    """A question worth thinking about (slower, smarter) rather than a quick command."""
    return len(text.split()) > 22 or bool(HARD.search(text))


async def capabilities(model: str) -> set:
    if BACKEND == "llamacpp" and model == LOCAL_MODEL:
        return {"completion", "tools", "thinking"}  # no vision projector loaded: text only
    if model not in _caps:
        try:
            r = await _http().post(OLLAMA_URL + "/api/show", json={"model": model}, timeout=10)
            _caps[model] = set(r.json().get("capabilities") or [])
        except (httpx.HTTPError, ValueError):
            return set()
    return _caps[model]


async def installed(model: str) -> bool:
    if time.time() - _installed["at"] > 120:
        try:
            tags = (await _http().get(OLLAMA_URL + "/api/tags", timeout=5)).json().get("models", [])
            _installed.update(at=time.time(), names={m.get("name") for m in tags})
        except (httpx.HTTPError, ValueError):
            return False
    return model in _installed["names"] or f"{model}:latest" in _installed["names"]


def small_image(b64: str, side: int = 1024) -> str:
    """Screenshots are huge; the model only needs ~1024 px (fewer tokens, faster, fits the 8K window)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        im.thumbnail((side, side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return b64


def _tokens(m: dict) -> int:
    return len(json.dumps(m, ensure_ascii=False)) // 3 + 700 * len(m.get("images") or [])


async def warm_up():
    """Load the model into GPU memory so the first local answer isn't slow."""
    if not await ensure_running():
        return
    if BACKEND == "llamacpp":
        return
    try:
        # same num_ctx as real questions, or Ollama loads the model all over again for the first one
        await _http().post(OLLAMA_URL + "/api/chat", json={"model": LOCAL_MODEL, "messages": [], "keep_alive": "30m",
                                                           "options": {"num_ctx": NUM_CTX}}, timeout=120)
    except httpx.HTTPError:
        pass


async def unload():
    """Free the model's RAM / VRAM now (it's loaded again automatically the next time it's needed)."""
    if BACKEND == "llamacpp":
        for proc in [_lc["proc"]]:
            if proc and proc.poll() is None:
                proc.terminate()
        _lc["proc"] = None
        try:  # a server started by an earlier JARVIS run
            subprocess.run(["taskkill", "/IM", "llama-server.exe", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            pass
    await _ollama_unload()


async def _ollama_unload():
    try:
        ps = (await _http().get(OLLAMA_URL + "/api/ps", timeout=2)).json().get("models", [])
        for m in ps:
            await _http().post(OLLAMA_URL + "/api/generate", json={"model": m.get("name"), "keep_alive": 0}, timeout=10)
    except (httpx.HTTPError, ValueError):
        pass


async def complete(system: str, prompt: str, json_mode: bool = True, keep_alive: str = "4m",
                   max_tokens: int = 600, temperature: float = 0.7) -> str:
    """One prompt -> one answer, no tools (background thinking). JSON mode makes the model reply with valid JSON."""
    if not await ensure_running():
        raise RuntimeError("The local model isn't available.")
    if BACKEND == "llamacpp":
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": temperature, "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False}}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = await _http().post(LC_URL + "/v1/chat/completions", json=body, timeout=httpx.Timeout(240, connect=5))
        if r.status_code != 200:
            raise RuntimeError(f"Local brain error: {r.text[:200]}")
        return (r.json()["choices"][0]["message"].get("content") or "")
    body = {"model": LOCAL_MODEL, "stream": False, "think": False, "keep_alive": keep_alive,
            "options": {"num_ctx": NUM_CTX, "temperature": temperature, "num_predict": max_tokens},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if json_mode:
        body["format"] = "json"
    r = await _http().post(OLLAMA_URL + "/api/chat", json=body, timeout=httpx.Timeout(240, connect=5))
    if r.status_code != 200:
        raise RuntimeError(f"Local brain error: {r.text[:200]}")
    return (r.json().get("message") or {}).get("content", "")


class LocalBrain:
    """One conversation with the local model. tools: {"mcp__server__name": SdkMcpTool}."""

    def __init__(self, tools: dict, gate, system_prompt, select=None):
        self.tools = tools                   # everything it may use
        self.gate = gate
        self.system_prompt = system_prompt   # callable -> str, re-read every question (memories, tasks, time)
        self.select = select                 # question -> the few tool names that matter (a small model drowns in 90)
        self.history: list[dict] = []
        self.stopped = False
        self.vision = False
        self.specs = self._specs(list(tools))

    def _specs(self, names) -> list[dict]:
        short = BACKEND == "llamacpp"
        return [{"type": "function", "function": {"name": n.split("__")[-1] if short else n,
                                                  "description": self.tools[n].description[:320],
                                                  "parameters": json_schema(self.tools[n].input_schema)}}
                for n in names if n in self.tools]

    def _full(self, name: str) -> str:
        """Short tool name the fine-tuned model uses -> JARVIS's full tool name."""
        if name in self.tools:
            return name
        hits = [n for n in self.tools if n.split("__")[-1] == name]
        return hits[0] if hits else name

    def _oa_messages(self) -> list[dict]:
        """History (Ollama-style) -> OpenAI chat format for llama-server, with matching tool-call ids."""
        out, pending, k = [{"role": "system", "content": self.system_prompt()}], [], 0
        for m in self.history:
            if m["role"] == "assistant":
                msg = {"role": "assistant", "content": m.get("content") or ""}
                if m.get("tool_calls"):
                    msg["tool_calls"] = []
                    for c in m["tool_calls"]:
                        k += 1
                        cid = f"call_{k}"
                        pending.append(cid)
                        fn = c.get("function", {})
                        args = fn.get("arguments") or {}
                        msg["tool_calls"].append({"id": cid, "type": "function", "function": {
                            "name": fn.get("name", "").split("__")[-1],
                            "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}})
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": pending.pop(0) if pending else f"call_{k}",
                            "content": m.get("content", "")})
            else:
                out.append({"role": m["role"], "content": m.get("content", "")})
        return out

    async def _round_llamacpp(self, think: bool, on_text) -> tuple[dict, list]:
        """One streamed reply from llama-server; tool calls are rebuilt from the streamed pieces."""
        msg = {"role": "assistant", "content": ""}
        parts: dict[int, dict] = {}
        body = {"messages": self._oa_messages(), "tools": self.specs, "stream": True, "max_tokens": 700 if think else 320,
                "temperature": 0.4 if think else 0.6, "chat_template_kwargs": {"enable_thinking": think}}
        async with _http().stream("POST", LC_URL + "/v1/chat/completions", json=body) as r:
            if r.status_code != 200:
                raise RuntimeError("Local brain error: " + (await r.aread()).decode("utf-8", "replace")[:300])
            async for line in r.aiter_lines():
                if self.stopped:
                    break
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0].get("delta") or {}
                except (ValueError, KeyError, IndexError):
                    continue
                if delta.get("content"):
                    msg["content"] += delta["content"]
                    await on_text(delta["content"])
                for tc in delta.get("tool_calls") or []:
                    slot = parts.setdefault(tc.get("index", 0), {"name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
        calls = []
        for i in sorted(parts):
            try:
                args = json.loads(parts[i]["arguments"] or "{}")
            except ValueError:
                args = {}
            calls.append({"function": {"name": self._full(parts[i]["name"]), "arguments": args}})
        return msg, calls

    def stop(self):
        self.stopped = True

    def _trim(self):
        """Keep the newest messages that fit the window; old pictures go first (each costs ~700 tokens)."""
        for m in self.history[:-3]:
            m.pop("images", None)
        keep, used = [], 0
        for m in reversed(self.history):
            used += _tokens(m)
            if used > HISTORY_TOKENS and keep:
                break
            keep.append(m)
        self.history = list(reversed(keep))
        while len(self.history) > 1 and self.history[0]["role"] != "user":  # never start mid tool exchange
            self.history.pop(0)

    async def ask(self, text: str, on_text, on_tool):
        """Answer one question. on_text(str) streams the reply; on_tool(name, input, result_text) after each tool."""
        self.stopped = False
        if self.select:
            self.specs = self._specs(self.select(text))
        if not await ensure_running():
            raise RuntimeError("The local brain isn't available: its model server won't start.")
        hard = is_hard(text)
        model = (BIG_MODEL if BACKEND == "ollama" and hard and BIG_MODEL and await installed(BIG_MODEL)
                 else LOCAL_MODEL)
        caps = await capabilities(model)
        think = hard and "thinking" in caps        # quick commands stay instant; real questions get thought through
        self.vision = "vision" in caps
        self.history.append({"role": "user", "content": text})
        self._trim()
        http = _http()
        nudged = False
        self._last_result = ""
        seen: dict = {}
        for _ in range(MAX_ROUNDS):
            if BACKEND == "llamacpp":
                msg, calls = await self._round_llamacpp(think, on_text)
            else:
                msg, calls = await self._round_ollama(model, think, http, on_text)
            if calls:
                msg["tool_calls"] = calls
            if not calls and not msg["content"].strip() and not nudged and not self.stopped:
                nudged = True  # it said nothing at all: ask once more, plainly
                self.history.append({"role": "user", "content": "(You gave no answer. Either call the right tool or "
                                                                 "reply to the user in one short sentence.)"})
                continue
            self.history.append(msg)
            if self.stopped or not calls:
                if not self.stopped and not msg["content"].strip() and self._last_result:
                    first = self._last_result.strip().splitlines()[0][:160]
                    await on_text(first if len(first) < 140 else "Done, sir.")
                return
            for c in calls:
                fn = c.get("function", {})
                name, args = self._full(fn.get("name", "")), fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                key = name + json.dumps(args, sort_keys=True, ensure_ascii=False)
                seen[key] = seen.get(key, 0) + 1
                if seen[key] > 1:  # the same action again: don't loop, answer from what it already has
                    result, images = ("You already ran exactly this. Don't repeat it: answer the user now from the "
                                      "earlier result, or say briefly that you couldn't find it."), []
                else:
                    result, images = await self.run_tool(name, args)
                self._last_result = result
                await on_tool(name, args, result)
                if result.startswith(("Tool failed", "There is no tool", "Missing ")):
                    result += ("\n(That didn't work. Fix the arguments or use a different tool and try again; only "
                               "give up and tell the user after a second failure.)")
                self.history.append({"role": "tool", "tool_name": name, "content": result[:6000]})
                if images and self.vision:  # it can actually look at screenshots / camera frames
                    self.history.append({"role": "user", "content": f"[The picture {name} returned]",
                                         "images": [small_image(images[0])]})

        if not self.stopped:  # ran out of rounds without a final answer
            await on_text("Sorry, I couldn't finish that one. Try asking a bit differently, or switch to the main brain.")

    async def _round_ollama(self, model, think, http, on_text) -> tuple[dict, list]:
            msg = {"role": "assistant", "content": ""}
            calls = []
            body = {"model": model, "stream": True, "think": think, "keep_alive": "30m",
                    "options": {"num_ctx": NUM_CTX, "temperature": 0.4 if think else 0.6},
                    "messages": [{"role": "system", "content": self.system_prompt()}] + self.history,
                    "tools": self.specs}
            async with http.stream("POST", OLLAMA_URL + "/api/chat", json=body) as r:
                if r.status_code != 200:
                    err = (await r.aread()).decode("utf-8", "replace")[:300]
                    if "not found" in err:
                        raise RuntimeError(f"The local model {LOCAL_MODEL} isn't downloaded yet.")
                    raise RuntimeError(f"Local brain error: {err}")
                async for line in r.aiter_lines():
                    if self.stopped:
                        break
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    m = chunk.get("message") or {}
                    if m.get("content"):
                        msg["content"] += m["content"]
                        await on_text(m["content"])
                    calls += m.get("tool_calls") or []
            return msg, calls

    async def run_tool(self, name: str, args: dict) -> tuple[str, list]:
        """-> (text result, images as base64)."""
        t = self.tools.get(name)
        if not t:
            close = [n for n in self.tools if name.split("__")[-1] in n]
            return f"There is no tool called {name}." + (f" Did you mean {close[0]}?" if close else ""), []
        props = json_schema(t.input_schema).get("properties", {})
        for k, v in list(args.items()):
            typ = (props.get(k) or {}).get("type")
            if isinstance(v, str):
                if typ == "boolean" and v.strip().lower() in ("true", "false"):
                    args[k] = v.strip().lower() == "true"
                elif typ == "integer" and v.strip().lstrip("-").isdigit():
                    args[k] = int(v)
                elif typ == "number":
                    try:
                        args[k] = float(v)
                    except ValueError:
                        pass
        if isinstance(t.input_schema, dict) and t.input_schema.get("type") == "object":  # explicit schema: check it
            missing = [k for k in t.input_schema.get("required") or [] if args.get(k) in (None, "")]
            if missing:
                return f"Missing {', '.join(missing)} for {name}.", []
        verdict = await self.gate(name, args, None)
        if getattr(verdict, "behavior", "allow") == "deny":
            return "Not allowed: " + (getattr(verdict, "message", "") or "denied"), []
        try:
            res = await t.handler(args)
        except Exception as exc:
            return f"Tool failed: {exc}", []
        content = (res or {}).get("content", [])
        parts = [p.get("text", "") for p in content if p.get("type") == "text"]
        images = [p.get("data", "") for p in content if p.get("type") == "image" and p.get("data")]
        if images and not getattr(self, "vision", False):
            parts.append("(An image was captured, but this local model can't see images.)")
        return "\n".join(parts) or "Done.", images
