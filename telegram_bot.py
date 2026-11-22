"""Talk to JARVIS from your phone through a Telegram bot.

Setup (one time):
  1. In Telegram, message @BotFather, send /newbot, and copy the token it gives you.
  2. Put it in jarvis-py/data/telegram.json as  {"token": "123456:ABC..."}
     (or set the JARVIS_TELEGRAM_TOKEN environment variable). JARVIS picks it up within seconds.
  3. Send your bot:  /pair <code>   using the pairing code shown on the dashboard
     (Settings). From then on the bot only answers that one chat - everyone else is ignored.

You can send text and photos ("what is this?"). JARVIS replies in text, and alerts
and finished background agents are sent to you here too.
"""

import asyncio
import base64
import json
import os
import random
import uuid
from pathlib import Path

import aiohttp

from claude_agent_sdk import AssistantMessage, ClaudeSDKClient, ResultMessage, TextBlock, ToolUseBlock

CFG = Path(__file__).parent / "data" / "telegram.json"


class TelegramBot:
    def __init__(self, make_options, describe, on_activity, log_exchange):
        self.make_options = make_options    # (gate) -> ClaudeAgentOptions for the Telegram session
        self.describe = describe
        self.on_activity = on_activity      # (kind, text)
        self.log_exchange = log_exchange    # (user, reply, tools)
        self.cfg = self._load()
        self.bot_name = None
        self.error = None
        self.client: ClaudeSDKClient | None = None
        self.pending: dict[str, asyncio.Future] = {}
        self.queue: asyncio.Queue = asyncio.Queue()
        self.http: aiohttp.ClientSession | None = None

    # ------------------------------------------------------------ config

    def _load(self) -> dict:
        try:
            cfg = json.loads(CFG.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            cfg = {}
        if os.environ.get("JARVIS_TELEGRAM_TOKEN"):
            cfg["token"] = os.environ["JARVIS_TELEGRAM_TOKEN"]
        if not cfg.get("owner") and not cfg.get("pair_code"):
            cfg["pair_code"] = f"{random.randint(0, 999999):06d}"
            self._save(cfg)
        return cfg

    @staticmethod
    def _save(cfg: dict):
        CFG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    def status(self) -> dict:
        return {"configured": bool(self.cfg.get("token")), "paired": bool(self.cfg.get("owner")),
                "pair_code": None if self.cfg.get("owner") else self.cfg.get("pair_code"),
                "bot": self.bot_name, "error": self.error}

    def unpair(self):
        self.cfg.pop("owner", None)
        self.cfg["pair_code"] = f"{random.randint(0, 999999):06d}"
        self._save(self.cfg)

    # ------------------------------------------------------------ telegram API

    async def api(self, method: str, **params):
        url = f"https://api.telegram.org/bot{self.cfg['token']}/{method}"
        async with self.http.post(url, json=params, timeout=aiohttp.ClientTimeout(total=40)) as r:
            data = await r.json()
        if not data.get("ok"):
            raise RuntimeError(data.get("description", "Telegram error"))
        return data["result"]

    async def send(self, text: str, chat_id=None, **extra):
        chat_id = chat_id or self.cfg.get("owner")
        if not chat_id or not self.cfg.get("token") or not self.http:
            return
        for i in range(0, max(len(text), 1), 3900):  # Telegram's limit is 4096 characters
            await self.api("sendMessage", chat_id=chat_id, text=text[i:i + 3900] or "(empty)", **extra)

    async def send_photo(self, path, caption: str = "", chat_id=None):
        chat_id = chat_id or self.cfg.get("owner")
        if not chat_id or not self.cfg.get("token") or not self.http:
            return
        form = aiohttp.FormData()
        form.add_field("chat_id", str(chat_id))
        form.add_field("caption", caption[:1000])
        form.add_field("photo", open(path, "rb").read(), filename="snapshot.jpg", content_type="image/jpeg")
        url = f"https://api.telegram.org/bot{self.cfg['token']}/sendPhoto"
        async with self.http.post(url, data=form, timeout=aiohttp.ClientTimeout(total=60)) as r:
            await r.read()

    async def photo_b64(self, file_id: str) -> str:
        f = await self.api("getFile", file_id=file_id)
        url = f"https://api.telegram.org/file/bot{self.cfg['token']}/{f['file_path']}"
        async with self.http.get(url) as r:
            return base64.b64encode(await r.read()).decode()

    # ------------------------------------------------------------ main loop

    async def run(self):
        self.http = aiohttp.ClientSession()
        asyncio.create_task(self._worker())
        offset = 0
        while True:
            if not self.cfg.get("token"):
                await asyncio.sleep(5)
                self.cfg = self._load()  # pick up a token added while running
                continue
            try:
                if not self.bot_name:
                    me = await self.api("getMe")
                    self.bot_name, self.error = "@" + me["username"], None
                updates = await self.api("getUpdates", offset=offset, timeout=25,
                                         allowed_updates=["message", "callback_query"])
                for u in updates:
                    offset = u["update_id"] + 1
                    await self._handle(u)
            except Exception as exc:
                self.error = str(exc)[:200]
                await asyncio.sleep(10)

    async def _handle(self, u: dict):
        if "callback_query" in u:  # Approve / Deny buttons
            q = u["callback_query"]
            if q["message"]["chat"]["id"] != self.cfg.get("owner"):
                return
            _, req, ok = q.get("data", "x:x:0").split(":")
            fut = self.pending.get(req)
            if fut and not fut.done():
                fut.set_result(ok == "1")
            await self.api("answerCallbackQuery", callback_query_id=q["id"], text="Approved" if ok == "1" else "Denied")
            return
        m = u.get("message") or {}
        chat = m.get("chat", {}).get("id")
        text = (m.get("text") or m.get("caption") or "").strip()
        if not chat:
            return
        if chat != self.cfg.get("owner"):
            code = self.cfg.get("pair_code")
            if code and text.startswith("/pair") and text.split()[-1] == code:
                self.cfg["owner"] = chat
                self.cfg.pop("pair_code", None)
                self._save(self.cfg)
                self.on_activity("tool", "Telegram paired with your phone")
                await self.send("Paired, sir. This chat is now connected to JARVIS. Talk to me any time.", chat)
            else:
                await self.send("This is a private assistant.", chat)
            return
        if text in ("/start", "/help"):
            await self.send("JARVIS here. Send me anything: questions, tasks, or a photo to look at.")
            return
        photo = m["photo"][-1]["file_id"] if m.get("photo") else None
        await self.queue.put((text or "What do you see in this photo?", photo))

    # ------------------------------------------------------------ JARVIS session

    async def gate_approval(self, title: str, detail: str) -> bool:
        req = uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self.pending[req] = fut
        await self.send(f"Approval needed: {title}\n\n{detail[:1500]}", reply_markup={"inline_keyboard": [[
            {"text": "Approve", "callback_data": f"ap:{req}:1"}, {"text": "Deny", "callback_data": f"ap:{req}:0"}]]})
        try:
            return await asyncio.wait_for(fut, 300)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending.pop(req, None)

    async def _worker(self):
        while True:
            text, photo = await self.queue.get()
            try:
                await self._turn(text, photo)
            except Exception as exc:
                self.client = None  # start a fresh session next time
                await self.send(f"Something went wrong: {exc}"[:500])

    async def _turn(self, text: str, photo: str | None):
        if self.client is None:
            self.client = ClaudeSDKClient(options=self.make_options(self))
            await self.client.connect()
        typing = asyncio.create_task(self._keep_typing())
        reply, tools = [], []
        try:
            if photo:
                data = await self.photo_b64(photo)

                async def message():
                    yield {"type": "user", "parent_tool_use_id": None, "session_id": "default",
                           "message": {"role": "user", "content": [
                               {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}},
                               {"type": "text", "text": text}]}}
                await self.client.query(message())
            else:
                await self.client.query(text)
            async for msg in self.client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock):
                            reply.append(b.text)
                        elif isinstance(b, ToolUseBlock):
                            tools.append(b.name)
                            kind, what = self.describe(b)
                            self.on_activity(kind, f"(phone) {what}")
                elif isinstance(msg, ResultMessage) and msg.is_error and not reply:
                    reply.append(msg.result or "Something went wrong.")
        finally:
            typing.cancel()
        answer = "\n\n".join(r.strip() for r in reply if r.strip()) or "(no reply)"
        self.log_exchange(f"(phone) {text}", answer, tools)
        await self.send(answer)

    async def _keep_typing(self):
        while True:
            try:
                await self.api("sendChatAction", chat_id=self.cfg["owner"], action="typing")
            except Exception:
                pass
            await asyncio.sleep(4)
