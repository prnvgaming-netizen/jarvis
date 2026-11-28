# J.A.R.V.I.S. — a personal AI assistant for Windows

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white)
![Claude](https://img.shields.io/badge/Brain-Claude%20Opus%205.5-D97757)
![Local brain](https://img.shields.io/badge/Offline-own%20fine--tuned%20Qwen%204B-000000)
![Docker](https://img.shields.io/badge/Docker-one%20command-2496ED?logo=docker&logoColor=white)
![Tools](https://img.shields.io/badge/tools-170%2B-00b8d4)

Say **"Hey Jarvis"** and talk. JARVIS controls the PC, an Android phone and a smart TV, remembers things about you,
searches your files, helps you study, and can hand big jobs to teams of AI agents.

JARVIS is a Python app that gives AI models 170+ tools to act on the real world. Its main brain is Claude; its
offline brain is **its own model: Qwen3.5-4B fine-tuned on JARVIS's tools** (LoRA, trained in this repo, see
[training/](training/)). The fine-tuned 4B picks the right tool 98% of the time on held-out requests, against 76% for
the stock Qwen 9B it replaced, at ~1.1 s per decision on a laptop GPU.

**Quick start:** `docker compose up --build` and open http://localhost:8000 (see [Docker](#docker)), or the full
Windows install below.

```
"Hey Jarvis"  ->  wake word (offline)  ->  speech to text (Whisper, on the GPU)
              ->  instant command? (time, volume, open app...)  ->  done in < 1 s, no AI
              ->  otherwise: Claude (or local Qwen) + your memories + the right tools
              ->  tools run on the PC / phone / TV  ->  reply spoken in a British voice
```

---

## What it can do

| Area | Abilities |
| --- | --- |
| **Voice** | "Hey Jarvis" wake word, follow-up questions without the wake word, natural voice, on-screen orb and subtitles |
| **PC control** | Open/close apps, switch windows, volume, brightness, media keys, timers, screenshots, clipboard, lock, PC health, PowerShell |
| **Operator** | Sees the screen and drives mouse + keyboard to finish a goal in any app ("open Spotify and play my liked songs") |
| **Teach by showing** | Say "watch me", do a task once; JARVIS replays it in seconds next time |
| **Phone (Android)** | Calls, WhatsApp/SMS (asks first), notifications, texts, open apps, read the screen — over Wi-Fi with ADB |
| **TV (Sony Bravia)** | Power, volume, apps, "play X on the TV" from YouTube |
| **Second brain** | Remembers facts about you, notes, tasks and reminders, full-text search across your documents |
| **Study** | Flashcards with spaced repetition, spoken quiz, Pomodoro focus, CRT coding trainer |
| **Universal Ears** | Live subtitles for anything the PC plays; live translation (Telugu/Hindi -> English) |
| **Lecture Autopilot** | Listens to a lecture, then writes notes, 2-mark & long answers, flashcards and a PDF |
| **Agents** | Background research agents, and an Agent Swarm (3–5 agents in parallel) with a live Mission Control page |
| **Security** | Guardian: webcam face recognition, alerts on strangers; presence lock |
| **Extras** | Gmail & Calendar (via Claude connectors), Telegram chat, hand-gesture mouse, 3D Forge, holographic wallpaper, inner "mind" |
| **Offline brain** | JARVIS's own fine-tuned Qwen 4B (llama.cpp, on the laptop GPU) when Claude is unavailable |

---

## The AI models

| Brain | Model | Used for |
| --- | --- | --- |
| Fast | Claude Haiku 5.5 | Quick chat |
| Balanced (default) | Claude Opus 5.5 | Everyday use, tools, PC control |
| Deep | Claude Fable 5.2 | Hard reasoning, background agents |
| Local (offline) | **Qwen3.5-4B fine-tuned for JARVIS** (LoRA, llama.cpp) | Offline brain, runs on the laptop's GPU; stock Qwen 9B via Ollama as fallback |

The Claude models are used as-is. The local brain was **fine-tuned for JARVIS** in three rounds on synthetic
tool-calling data generated from JARVIS's own tool definitions (no personal data):

| Local model | Right tool | Right tool + arguments | Median time |
| --- | --- | --- | --- |
| **JARVIS Qwen 4B, fine-tuned (round 2)** | **98%** (new skills 95%) | **94%** (new skills 79%) | 1.1 s |
| Qwen3.5-4B, untrained | 79% | 69% | 1.0 s |
| Qwen3.5-9B, untrained (previous local brain) | 76% | 66% | 1.8 s |

Details, scripts and the full method: [training/README.md](training/README.md).

### How the local brain is kept fast
- 4B model, 4-bit quantized (2.7 GB) + a 42 MB LoRA, fully on an 8 GB GPU via llama.cpp (CUDA, flash attention)
- 8K context window (keeps it on the GPU), thinking off for voice
- Preloaded at startup and kept in memory (`keep_alive`)
- Only the ~16 relevant tools are offered per request (a small model gets confused by 170)
- Common commands skip the AI entirely; replies are streamed and spoken sentence by sentence
- Unloaded automatically when RAM gets tight

- **Sees pictures:** screenshots and camera frames from its tools are shrunk to 1024 px and shown to the model
- **Thinks only when it's worth it:** quick commands answer instantly; "why / explain / compare / if…" questions use
  Qwen's thinking mode
- **Retries:** a failed tool call comes back with a hint, and it tries once more before giving up
- **Smart memory:** the conversation is trimmed to fit the 8K window, newest first, old pictures dropped first
  (16K would fit but makes it ~30% slower: 40 → 28 tokens/s)

Benchmark on 40 real requests: right tool 38/40, ~1.2 s per answer.

### Optional: a bigger backup model for hard questions
On a PC with a 16 GB+ GPU, add a bigger model for the hard questions (quick commands stay on the fast 9B):
```powershell
ollama pull qwen3.6:27b
setx JARVIS_LOCAL_BIG_MODEL "qwen3.6:27b"
```
Restart JARVIS. On an 8 GB laptop GPU a 27B model runs mostly from RAM (roughly 20–60 s per answer), so it's off by
default. Model weights live in Ollama, not in this repo (GitHub's file limit is 100 MB).

---

## Built with

| Part | Library / service |
| --- | --- |
| Brain | [Claude](https://claude.ai) via [Claude Agent SDK (Python)](https://github.com/anthropics/claude-agent-sdk-python) |
| Tools protocol | [MCP — Model Context Protocol](https://modelcontextprotocol.io) |
| Local brain | [Ollama](https://ollama.com) + Qwen |
| Server | [FastAPI](https://fastapi.tiangolo.com), Python 3.13 |
| Wake word | [openWakeWord](https://github.com/dscripka/openWakeWord) |
| Speech to text | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) |
| Voice | [edge-tts](https://github.com/rany2/edge-tts) (online), [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) (offline) |
| Dashboard | HTML/CSS/JS, [three.js](https://threejs.org), [pywebview](https://pywebview.flowrl.com) |
| Phone | [ADB](https://developer.android.com/tools/adb) |
| Camera / hands | [OpenCV](https://opencv.org), [MediaPipe](https://ai.google.dev/edge/mediapipe) |
| PC sound capture | [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) |
| PDFs | [ReportLab](https://www.reportlab.com) |

**Size:** ~21,000 lines of Python in 29 files, ~11,000 lines of UI across 23 pages, 170+ tools.

---

## Project structure

```
jarvis-py/
├── server.py          Main backend: the brain, all tools, instant commands, web dashboard API
├── launcher.py        Always-on background app: tray icon, wake word, starts/restarts the server
├── voice.py           Desktop voice: listen, speech-to-text, speak, the orb
├── local.py           Local brain (Qwen via Ollama) with tool calling
├── brain.py           Second brain: document index (SQLite FTS), notes, tasks, history
├── powers.py          PC control: apps, windows, keys, screenshots, weather
├── fastshell.py       Always-open PowerShell (commands in ~0.1 s)
├── pilot.py           Operator: sees the screen (UI Automation) and drives mouse/keyboard
├── replay.py          Instant replay of skills taught by demonstration
├── phone.py           Android phone over ADB
├── tv.py              Sony Bravia TV over its IP control API
├── ears.py            Universal Ears: live subtitles/translation of PC audio
├── lecture_pdf.py     Lecture Autopilot PDF builder
├── agents.py          Background agents
├── sentinel.py        Guardian: webcam face recognition
├── gesture.py         Hand-gesture mouse control
├── extras.py          Study mode, flashcards, HUD data
├── studio.py          Analytics, PC health, scheduled routines
├── mind.py / mood.py  JARVIS's inner life and mood sensing
├── crt.py             CRT coding trainer
├── telegram_bot.py    Chat with JARVIS from Telegram
├── wallpaper.py       Holographic live wallpaper
├── static/            Dashboard pages (command center, HUD, study, swarm, operator, ...)
├── models/            Wake word, face and hand models (big voice/speech models download separately)
├── download_models.py Fetches the offline voice (Kokoro)
├── requirements.txt   Python packages
├── SETUP JARVIS.bat   One-click installer
└── START JARVIS.bat   Start JARVIS
```

`data/` and `brain/notes/` are created on first run and hold your personal memories, notes and settings —
never share them.

---

## Docker

One command starts the JARVIS server and web dashboard:

```bash
cp .env.example .env          # optional: add ANTHROPIC_API_KEY for the Claude brain
docker compose up --build     # then open http://localhost:8000
```

| Runs in Docker | Needs the Windows install |
| --- | --- |
| Server, web dashboard, Claude brain, memory, notes, tasks, routines, study tools | Voice (wake word, Whisper, Kokoro), camera, Guardian |
| Phone control (ADB over Wi-Fi), Sony TV control (network API) | Windows PC control (apps, windows, PowerShell, Operator) |
| Data kept in Docker volumes across restarts | The local fine-tuned brain on the GPU (llama.cpp CUDA) |

JARVIS is built for Windows, so a few modules call Windows system libraries on import;
[docker/sitecustomize.py](docker/sitecustomize.py) gives them harmless stand-ins inside the Linux container, and those
tools report "not available" instead of crashing. A GitHub Action ([.github/workflows/docker.yml](.github/workflows/docker.yml))
builds the image and checks the dashboard answers on every push.

The port is published on `127.0.0.1` only: JARVIS can control devices, so the dashboard is reachable from this
computer and nowhere else. Other devices still have to pair, exactly as in the native install.

## Setup (Windows)

1. Get a **Claude Pro or Max** plan at [claude.ai](https://claude.ai).
2. Get the code into `C:\JARVIS` (not on the Desktop or OneDrive — antivirus scanning makes it slow there):
   ```powershell
   git clone <this repo's URL> C:\JARVIS
   ```
   or download the ZIP from GitHub and extract it there.
3. Double-click **`SETUP JARVIS.bat`**. It installs Python, the packages, the offline voice and Claude Code, then asks you to sign in.
4. Double-click the **JARVIS** icon on the Desktop, wait a minute, and say **"Hey Jarvis"**.

The speech-recognition model (~460 MB) downloads itself the first time JARVIS listens. The offline voice can be
fetched again anytime with `.venv\Scripts\python.exe download_models.py`.

**Manual install** (if you prefer):
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install onnxruntime-gpu   # or: onnxruntime (no NVIDIA GPU)
.venv\Scripts\python.exe download_models.py
claude                                                     # sign in once, then /exit
.venv\Scripts\python.exe launcher.py
```

Optional:
- **Start with Windows:** right-click `install_autostart.ps1` → Run with PowerShell
- **Offline brain:** install [Ollama](https://ollama.com/download), run `ollama pull qwen3.5:9b`, say "switch to local brain"
- **Phone:** enable USB/Wireless debugging and install [platform-tools](https://developer.android.com/tools/releases/platform-tools)
- **Telegram:** `setx JARVIS_TELEGRAM_TOKEN "<bot token from @BotFather>"`

Settings via environment variables: `JARVIS_ADDRESS` (what it calls you, default "sir"), `JARVIS_VOICE`,
`JARVIS_VOICE_RATE`, `JARVIS_PORT` (default 8000), `JARVIS_LOCAL_MODEL`, `JARVIS_FILE_ROOTS`.

---

## Try saying

- "What's my battery?" · "Open VS Code" · "Set a timer for 10 minutes"
- "Play Kesariya on the TV" · "Text Rahul on WhatsApp that I'm on my way"
- "Do I have any notes on DBMS normalization?" · "Remind me to submit the assignment tomorrow at 9"
- "Turn on subtitles" · "Lecture autopilot on" · "Quick quiz on Java Unit 1"
- "Open mission control" → "Plan a 3-day Goa trip under ₹15,000"
- "Watch me" … "done teaching" · "Guardian on"

---

## Safety

JARVIS asks before sending messages, deleting files or buying anything, never types passwords, and keeps your
files and memories on your own PC. Only what you ask about is sent to Claude to answer it.

## How it was made

Built in about a month with [Claude Code](https://claude.com/claude-code), one feature at a time: describe it,
let Claude Code write it, test, fix, repeat.
