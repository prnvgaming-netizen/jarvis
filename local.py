"""Local brain: an LLM running on this PC's GPU through Ollama, used when Claude is
unavailable (usage limit reached, offline) or when the user picks it.

It talks to Ollama's /api/chat with tool calling and runs JARVIS's own in-process
tools (the same @tool functions the Claude sessions use), through the same
permission gate, so policy is identical whichever brain answers."""

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
LOCAL_MODEL = os.environ.get("JARVIS_LOCAL_MODEL", "qwen3.5:9b")
NUM_CTX = 8192             # keeps the whole model on the 8 GB RTX 5050 (16K spills onto the CPU)
MAX_ROUNDS = 8             # tool-call rounds per question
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


async def ensure_running() -> bool:
    """Is Ollama answering? If it's installed but not running, start it."""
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
    out = {"installed": bool(find_ollama()), "running": False, "model": LOCAL_MODEL, "ready": False}
    try:
        tags = (await _http().get(OLLAMA_URL + "/api/tags", timeout=2)).json().get("models", [])
        out["running"] = True
        out["ready"] = any(m.get("name") == LOCAL_MODEL for m in tags)
    except (httpx.HTTPError, ValueError):
        pass
    return out


async def warm_up():
    """Load the model into GPU memory so the first local answer isn't slow."""
    if not await ensure_running():
        return
    try:
        # same num_ctx as real questions, or Ollama loads the model all over again for the first one
        await _http().post(OLLAMA_URL + "/api/chat", json={"model": LOCAL_MODEL, "messages": [], "keep_alive": "30m",
                                                           "options": {"num_ctx": NUM_CTX}}, timeout=120)
    except httpx.HTTPError:
        pass


async def unload():
    """Free the model's RAM / VRAM now (it's loaded again automatically the next time it's needed)."""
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
        raise RuntimeError("Ollama isn't available.")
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
        self.specs = self._specs(list(tools))

    def _specs(self, names) -> list[dict]:
        return [{"type": "function", "function": {"name": n, "description": self.tools[n].description[:320],
                                                  "parameters": json_schema(self.tools[n].input_schema)}}
                for n in names if n in self.tools]

    def stop(self):
        self.stopped = True

    async def ask(self, text: str, on_text, on_tool):
        """Answer one question. on_text(str) streams the reply; on_tool(name, input, result_text) after each tool."""
        self.stopped = False
        if self.select:
            self.specs = self._specs(self.select(text))
        if not await ensure_running():
            raise RuntimeError("The local brain isn't available: Ollama isn't installed or won't start.")
        self.history.append({"role": "user", "content": text})
        self.history = self.history[-30:]
        while self.history and self.history[0]["role"] != "user":  # never start mid tool exchange
            self.history.pop(0)
        http = _http()
        for _ in range(MAX_ROUNDS):
            msg = {"role": "assistant", "content": ""}
            calls = []
            body = {"model": LOCAL_MODEL, "stream": True, "think": False, "keep_alive": "30m",
                    "options": {"num_ctx": NUM_CTX, "temperature": 0.6},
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
            if calls:
                msg["tool_calls"] = calls
            self.history.append(msg)
            if self.stopped or not calls:
                return
            for c in calls:
                fn = c.get("function", {})
                name, args = fn.get("name", ""), fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                result = await self.run_tool(name, args)
                await on_tool(name, args, result)
                self.history.append({"role": "tool", "tool_name": name, "content": result[:6000]})

    async def run_tool(self, name: str, args: dict) -> str:
        t = self.tools.get(name)
        if not t:
            return f"There is no tool called {name}."
        verdict = await self.gate(name, args, None)
        if getattr(verdict, "behavior", "allow") == "deny":
            return "Not allowed: " + (getattr(verdict, "message", "") or "denied")
        try:
            res = await t.handler(args)
        except Exception as exc:
            return f"Tool failed: {exc}"
        parts = [p.get("text", "") for p in (res or {}).get("content", []) if p.get("type") == "text"]
        if any(p.get("type") == "image" for p in (res or {}).get("content", [])):
            parts.append("(An image was captured, but the local brain can't see images.)")
        return "\n".join(parts) or "Done."
