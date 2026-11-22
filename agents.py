"""Background agents: longer jobs JARVIS runs in separate Claude sessions
("research X and write me a report") while you keep talking to it.

Each agent gets its own ClaudeSDKClient with the same tools as JARVIS, works
until done, saves its result as a note in the second brain, and reports back.
"""

import asyncio
import json
import time
import uuid
from datetime import datetime
from pathlib import Path

from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock, ToolUseBlock

DATA = Path(__file__).parent / "data"
MAX_RUNNING = 3


class AgentManager:
    def __init__(self, make_options, describe, on_update, on_done, save_note):
        self.make_options = make_options  # (system_prompt) -> ClaudeAgentOptions
        self.describe = describe          # ToolUseBlock -> (kind, text)
        self.on_update = on_update        # () -> None, something changed
        self.on_done = on_done            # (agent dict) -> None
        self.save_note = save_note        # (title, content) -> Path
        self.tasks: dict[str, asyncio.Task] = {}
        try:
            self.agents = json.loads((DATA / "agents.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.agents = []
        for a in self.agents:  # anything "running" when JARVIS last stopped was cut short
            if a["status"] == "running":
                a["status"], a["last"] = "stopped", "Interrupted when JARVIS restarted"

    def _save(self):
        (DATA / "agents.json").write_text(json.dumps(self.agents[-50:], indent=2, ensure_ascii=False), encoding="utf-8")

    def get(self, agent_id: str) -> dict | None:
        return next((a for a in self.agents if a["id"] == agent_id), None)

    def running(self) -> list[dict]:
        return [a for a in self.agents if a["status"] == "running"]

    def start(self, title: str, task: str) -> dict | str:
        if len(self.running()) >= MAX_RUNNING:
            return f"{MAX_RUNNING} agents are already running; wait for one to finish or stop one."
        a = {"id": uuid.uuid4().hex[:6], "title": title.strip()[:80], "task": task, "status": "running",
             "steps": 0, "last": "Starting up", "started": datetime.now().isoformat(timespec="seconds"),
             "finished": None, "result": "", "note": None}
        self.agents.append(a)
        self._save()
        self.tasks[a["id"]] = asyncio.create_task(self._run(a))
        self.on_update()
        return a

    def stop(self, agent_id: str) -> bool:
        t = self.tasks.get(agent_id)
        if t and not t.done():
            t.cancel()
            return True
        return False

    async def _run(self, a: dict):
        prompt = (f"You are a background agent working for J.A.R.V.I.S. on this job:\n\n{a['task']}\n\n"
                  "Work through it thoroughly and on your own, using whatever tools help (web search, "
                  "the user's files and second brain, Gmail/Calendar, commands). Nobody can answer "
                  "questions while you work, so make sensible assumptions and note them. Finish with a "
                  "complete, well-structured markdown result (headings and bullet points are fine here). "
                  "Begin that final answer with a one-sentence summary.")
        started = time.time()
        out: list[str] = []
        saved_own_note = False
        try:
            async with ClaudeSDKClient(options=self.make_options(prompt)) as client:
                await client.query(a["task"])
                async for msg in client.receive_response():
                    if isinstance(msg, AssistantMessage):
                        for block in msg.content:
                            if isinstance(block, ToolUseBlock):
                                a["steps"] += 1
                                if block.name.endswith("__save_note"):
                                    saved_own_note = True
                                    a["note"] = (block.input or {}).get("title")
                                a["last"] = self.describe(block)[1]
                                self.on_update()
                            elif isinstance(block, TextBlock):
                                out.append(block.text)
                    elif isinstance(msg, ResultMessage) and msg.is_error:
                        raise RuntimeError(msg.result or "the agent stopped with an error")
            a["result"] = (out[-1] if out else "").strip() or "(no result text)"
            if not saved_own_note:  # make sure every result lands in the second brain
                note = self.save_note(f"Report - {a['title']}", a["result"] + f"\n\n---\nTask: {a['task']}")
                a["note"] = note.name
            a["status"] = "done"
            a["last"] = f"Finished in {int((time.time() - started) / 60) or 1} min, {a['steps']} steps"
        except asyncio.CancelledError:
            a["status"], a["last"] = "stopped", "Stopped by you"
        except Exception as exc:
            a["status"], a["last"] = "failed", f"Failed: {exc}"[:200]
        finally:
            a["finished"] = datetime.now().isoformat(timespec="seconds")
            self.tasks.pop(a["id"], None)
            self._save()
            self.on_update()
            if a["status"] in ("done", "failed"):
                self.on_done(a)
