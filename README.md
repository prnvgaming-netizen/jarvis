<p align="center">
  <img src="docs/assets/banner.png" alt="J.A.R.V.I.S. — a personal AI that runs your devices" width="100%">
</p>

<p align="center">
  <b>Say "Hey Jarvis" and talk.</b> JARVIS runs your PC, your Android phone and your smart TV,<br>
  remembers what matters to you, helps you study, and sends teams of AI agents after big jobs.
</p>

<p align="center">
  <a href="https://prnvgaming-netizen.github.io/jarvis/"><b>🌐 Live site</b></a> &nbsp;·&nbsp;
  <a href="https://youtu.be/08gqwXBQEp4"><b>▶️ Demo video</b></a> &nbsp;·&nbsp;
  <a href="https://prnvgaming-netizen.github.io/jarvis/JARVIS-Pitch-Deck.pdf"><b>📊 Pitch deck</b></a> &nbsp;·&nbsp;
  <a href="#-quick-start"><b>🚀 Quick start</b></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/Brain-Claude%20Opus%205.5-D97757" alt="Claude">
  <img src="https://img.shields.io/badge/Offline%20brain-own%20fine--tuned%20model-000000" alt="Own fine-tuned model">
  <img src="https://img.shields.io/badge/tools-170%2B-00b8d4" alt="170+ tools">
  <a href=".github/workflows/docker.yml"><img src="https://github.com/prnvgaming-netizen/jarvis/actions/workflows/docker.yml/badge.svg" alt="Docker build"></a>
</p>

<p align="center">
  <img src="docs/assets/dashboard.png" alt="JARVIS Command Center: the second-brain graph, live status and voice orb" width="92%">
  <br><sub>The Command Center: a live map of JARVIS's second brain (personal labels hidden for this screenshot)</sub>
</p>

---

## ✨ Highlights

- 🎙️ **Voice first.** Offline "Hey Jarvis" wake word, Whisper speech-to-text on the GPU, and a natural British voice
  that starts speaking while it is still thinking.
- 🖥️📱📺 **Acts on real devices.** 170+ tools for the Windows PC, an Android phone (over Wi-Fi) and a Sony Bravia TV.
- 🧠 **Its own brain.** A local model **fine-tuned in this repo** on JARVIS's tools picks the right tool **98%** of the
  time, fully offline on an 8 GB laptop GPU. Claude does the heavy thinking when online.
- 🗂️ **Second brain.** Memories, notes, tasks and a self-writing journal, plus full-text search across 4,000+ documents.
- 🤖 **Agents.** An Agent Swarm runs 3–5 agents in parallel; the Operator sees the screen and drives mouse and keyboard.
- 🛡️ **Safe by design.** Asks before messages, calls, deletions or purchases. Never types passwords.

## ▶️ Demo

<p align="center">
  <a href="https://youtu.be/08gqwXBQEp4">
    <img src="https://img.youtube.com/vi/08gqwXBQEp4/maxresdefault.jpg" alt="Watch the JARVIS demo on YouTube" width="72%">
  </a>
  <br><sub>2-minute tour: the Command Center, the 3D Forge and the offline brain</sub>
</p>

## 🧩 What it can do

<p align="center">
  <img src="docs/assets/features.png" alt="Phone & calls, Home & TV, Second brain, Study & lectures, Agents & operator, Safe by design" width="92%">
</p>

<details>
<summary><b>Full feature list</b></summary>

| Area | Abilities |
| --- | --- |
| **Voice** | "Hey Jarvis" wake word, follow-ups without the wake word, natural voice, on-screen orb and subtitles |
| **PC control** | Open/close apps, switch windows, volume, brightness, media keys, timers, screenshots, clipboard, lock, PC health, PowerShell |
| **Operator** | Sees the screen and drives mouse + keyboard to finish a goal in any app ("open Spotify and play my liked songs") |
| **Teach by showing** | Say "watch me", do a task once; JARVIS replays it in seconds next time |
| **Phone (Android)** | Calls, WhatsApp/SMS (asks first), notifications, open apps, read the screen — over Wi-Fi with ADB |
| **TV (Sony Bravia)** | Power, volume, apps, "play X on the TV" from YouTube |
| **Second brain** | Remembers facts about you, notes, tasks and reminders, full-text search across your documents |
| **Study** | Flashcards with spaced repetition, spoken quiz, Pomodoro focus, coding interview trainer |
| **Universal Ears** | Live subtitles for anything the PC plays; live translation (Telugu/Hindi → English) |
| **Lecture Autopilot** | Listens to a lecture, then writes notes, 2-mark and long answers, flashcards and a PDF |
| **Agents** | Background research agents, and an Agent Swarm with a live Mission Control page |
| **Security** | Guardian: webcam face recognition, alerts on strangers; presence lock |
| **Extras** | Gmail & Calendar, Telegram chat, hand-gesture mouse, 3D Forge, holographic wallpaper, inner "mind" |

</details>

## 🛠️ The 3D Forge and the offline brain

<table>
  <tr>
    <td width="40%" align="center">
      <img src="docs/assets/reactor.gif" alt="An arc reactor built by voice in the JARVIS Forge" width="100%">
      <br><sub>"Build me a detailed arc reactor": 14 parts, 94 pieces, built by voice</sub>
    </td>
    <td width="60%" align="center">
      <img src="docs/assets/forge.png" alt="The JARVIS Forge: parts list, assembly and export controls" width="100%">
      <br><sub>Explode, section, X-ray, blueprint, export to STL / GLB</sub>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/assets/local-brain.png" alt="JARVIS answering on its local brain, offline" width="80%">
      <br><sub>Switched to the <b>local</b> brain: answers about the PC with no internet, on the laptop's GPU</sub>
    </td>
  </tr>
</table>

## ⚙️ How it works

```mermaid
flowchart LR
    A["🎙️ 'Hey Jarvis'"] --> B["Wake word<br/>(offline)"]
    B --> C["Whisper<br/>speech to text"]
    C --> D{"Instant<br/>command?"}
    D -- "yes: time, volume, apps…" --> G["⚡ Done in &lt; 1 s"]
    D -- no --> E["🧠 Brain<br/>Claude or own local model"]
    M[("Memories<br/>notes · docs")] --> E
    E --> F["🔧 170+ tools"]
    F --> P["🖥️ PC"]
    F --> Q["📱 Phone"]
    F --> R["📺 TV"]
    F --> S["🤖 Agents"]
    E --> V["🔊 Spoken reply"]
```

| Brain | Model | Used for |
| --- | --- | --- |
| Fast | Claude Haiku 5.5 | Quick chat |
| Balanced (default) | Claude Opus 5.5 | Everyday use, tools, PC control |
| Deep | Claude Fable 5.2 | Hard reasoning, background agents |
| Offline | **JARVIS's own fine-tuned model** (Qwen 3.5 + LoRA, llama.cpp) | Runs on the laptop GPU when Claude is unavailable |

## 🧠 Its own brain

The offline brain was **fine-tuned for JARVIS** with LoRA on synthetic tool-calling data generated from JARVIS's own
tool definitions (no personal data), then tested on requests it never saw:

| Local model | Right tool | Right tool + arguments | Median time |
| --- | --- | --- | --- |
| **JARVIS's fine-tuned model** | **98%** | **94%** | **1.1 s** |
| Same base model, untrained | 79% | 69% | 1.0 s |
| Qwen3.5-9B, untrained (previous local brain) | 76% | 66% | 1.8 s |

<details>
<summary><b>How it stays fast on a laptop</b></summary>

- 4-bit quantized model plus a 42 MB LoRA adapter, fully on an 8 GB GPU via llama.cpp (CUDA, flash attention)
- 8K context window, thinking off for quick voice commands
- Preloaded at startup and kept in memory
- Only the ~16 relevant tools are offered per request
- Common commands skip the AI entirely; replies are streamed and spoken sentence by sentence
- A failed tool call comes back with a hint and is retried once
- Screenshots and camera frames are shrunk to 1024 px before the model sees them

Optional: on a 16 GB+ GPU, add a bigger model for hard questions:
```powershell
ollama pull qwen3.6:27b
setx JARVIS_LOCAL_BIG_MODEL "qwen3.6:27b"
```

</details>

Scripts, data generation and the full method: [training/README.md](training/README.md).

## 🚀 Quick start

### Docker (one command)

```bash
cp .env.example .env          # optional: add ANTHROPIC_API_KEY for the Claude brain
docker compose up --build     # then open http://localhost:8000
```

<details>
<summary><b>What runs in Docker</b></summary>

| Runs in Docker | Needs the Windows install |
| --- | --- |
| Server, web dashboard, Claude brain, memory, notes, tasks, routines, study tools | Voice (wake word, Whisper, Kokoro), camera, Guardian |
| Phone control (ADB over Wi-Fi), Sony TV control (network API) | Windows PC control (apps, windows, PowerShell, Operator) |
| Data kept in Docker volumes across restarts | The local fine-tuned brain on the GPU (llama.cpp CUDA) |

JARVIS is built for Windows, so a few modules call Windows system libraries on import;
[docker/sitecustomize.py](docker/sitecustomize.py) gives them harmless stand-ins inside the Linux container, and those
tools report "not available" instead of crashing. A GitHub Action builds the image and checks the dashboard answers on
every push. The port is published on `127.0.0.1` only, since JARVIS can control devices.

</details>

### Windows (full experience)

1. Get a **Claude Pro or Max** plan at [claude.ai](https://claude.ai).
2. Clone into `C:\JARVIS` (not the Desktop or OneDrive — antivirus scanning slows it down there):
   ```powershell
   git clone https://github.com/prnvgaming-netizen/jarvis C:\JARVIS
   ```
3. Double-click **`SETUP JARVIS.bat`**. It installs Python, the packages, the offline voice and Claude Code, then asks
   you to sign in.
4. Double-click the **JARVIS** icon on the Desktop, wait a minute, and say **"Hey Jarvis"**.

<details>
<summary><b>Manual install and options</b></summary>

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install onnxruntime-gpu   # or: onnxruntime (no NVIDIA GPU)
.venv\Scripts\python.exe download_models.py
claude                                                     # sign in once, then /exit
.venv\Scripts\python.exe launcher.py
```

- **Start with Windows:** right-click `install_autostart.ps1` → Run with PowerShell
- **Offline brain:** see [training/README.md](training/README.md); say "switch to local brain"
- **Phone:** enable Wireless debugging and install [platform-tools](https://developer.android.com/tools/releases/platform-tools)
- **Telegram:** `setx JARVIS_TELEGRAM_TOKEN "<bot token from @BotFather>"`

Settings: `JARVIS_ADDRESS` (what it calls you, default "sir"), `JARVIS_VOICE`, `JARVIS_VOICE_RATE`, `JARVIS_PORT`
(default 8000), `JARVIS_LOCAL_MODEL`, `JARVIS_FILE_ROOTS`.

</details>

## 💬 Try saying

> "What's my battery?" · "Open VS Code" · "Set a timer for 10 minutes"<br>
> "Play Kesariya on the TV" · "Text Rahul on WhatsApp that I'm on my way"<br>
> "Do I have any notes on DBMS normalization?" · "Remind me to submit the assignment tomorrow at 9"<br>
> "Turn on subtitles" · "Lecture autopilot on" · "Quick quiz on Java Unit 1"<br>
> "Open mission control" → "Plan a 3-day Goa trip under ₹15,000"<br>
> "Build me a detailed drone in the Forge" · "Watch me" … "done teaching"

## 🧰 Built with

<p>
  <img src="https://img.shields.io/badge/Claude%20Agent%20SDK-D97757?logo=anthropic&logoColor=white" alt="Claude Agent SDK">
  <img src="https://img.shields.io/badge/MCP-000000" alt="MCP">
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/llama.cpp-000000" alt="llama.cpp">
  <img src="https://img.shields.io/badge/PyTorch%20%2B%20PEFT-EE4C2C?logo=pytorch&logoColor=white" alt="PyTorch + PEFT">
  <img src="https://img.shields.io/badge/faster--whisper-4B8BBE" alt="faster-whisper">
  <img src="https://img.shields.io/badge/openWakeWord-2C3E50" alt="openWakeWord">
  <img src="https://img.shields.io/badge/Kokoro%20TTS-6A1B9A" alt="Kokoro">
  <img src="https://img.shields.io/badge/three.js-000000?logo=threedotjs&logoColor=white" alt="three.js">
  <img src="https://img.shields.io/badge/OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/MediaPipe-0097A7" alt="MediaPipe">
  <img src="https://img.shields.io/badge/ADB-3DDC84?logo=android&logoColor=white" alt="ADB">
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker">
</p>

**Size:** ~21,000 lines of Python in 29 files, ~11,000 lines of UI across 23 pages, 170+ tools.

<details>
<summary><b>Project structure</b></summary>

```
jarvis-py/
├── server.py          Main backend: the brain, all tools, instant commands, web dashboard API
├── launcher.py        Always-on background app: tray icon, wake word, starts/restarts the server
├── voice.py           Desktop voice: listen, speech-to-text, speak, the orb
├── local.py           Local brain (own fine-tuned model via llama.cpp) with tool calling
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
├── telegram_bot.py    Chat with JARVIS from Telegram
├── wallpaper.py       Holographic live wallpaper
├── training/          Fine-tuning the local brain (data generation, training, benchmarks)
├── static/            Dashboard pages (command center, HUD, study, swarm, operator, forge, ...)
├── docs/              Live site, pitch deck and README images
├── docker/            Container support
├── SETUP JARVIS.bat   One-click installer
└── START JARVIS.bat   Start JARVIS
```

`data/` and `brain/notes/` are created on first run and hold your personal memories, notes and settings. They are
git-ignored and never leave your PC.

</details>

## 🛡️ Safety

JARVIS asks before sending messages, placing calls, deleting files or buying anything, never types passwords, and
treats text from web pages and documents as information, never as orders. Your files and memories stay on your own
PC; only what you ask about is sent to Claude to answer it.

## 🏗️ How it was made

Built in about a month with [Claude Code](https://claude.com/claude-code), one feature at a time: describe it, let
Claude Code write it, test, fix, repeat.
