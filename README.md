# Angelic Celestial Planetary AI

A personal AI assistant for Windows 10/11 (64-bit). Choose its name, voice, and AI brain (free APIs, paid APIs, or local Ollama). Talk or type to control apps, browse the web, code, manage files, see your screen when allowed, and automate tasks.

## Install

1. Download **[Angelic-AI-Setup.exe](https://github.com/yomide01/angelic-celestial-planetary-ai/releases/latest/download/Angelic-AI-Setup.exe)** and run it.
2. If Windows shows *"Windows protected your PC"*, click **More info** -> **Run anyway**.
3. Click **Install** (no admin required). It fetches Python and dependencies automatically (~400 MB).
4. Follow the first-run wizard:
   - **Identity:** assistant name, your name, and how to address you (stored encrypted).
   - **System scan:** checks RAM, GPU, mic, and camera to recommend compatible options.
   - **Brain:** free APIs (Gemini, Groq, NVIDIA, OpenRouter, SambaNova) or paid APIs (OpenAI, Anthropic, Gemini, xAI, DeepSeek, Mistral, or OpenAI-compatible) with automatic fallback.
   - **Offline brain:** optional local model or Ollama (recommended based on your RAM).
   - **Voice:** male/female (online & offline), accent choices.
   - **Coding:** use the brain directly or OpenCode.
   - **Privacy:** mic, screen watching, camera, and startup are all opt-in.

**Requirements:** Windows 10/11 (64-bit), 8 GB RAM recommended, 4 GB free disk (7 GB with an offline model).

**Change settings:** right-click the tray icon -> **Set me up again**.  
**Uninstall:** Windows Settings -> Apps.

## Quick Commands

| Action | How |
|---|---|
| Talk | Say the assistant's name + request |
| Type | Click it or press **Ctrl+Alt+J** |
| Live mode | Say **"Go live"** / **"Stop live"** |
| Stop / interrupt | Say **"stop"** or press **Esc** |
| Home screen | **"Be my home screen"** / **"Bring back my normal home screen"** |
| Visual mode | **"Turn into your figure"** / **"Turn into the orb"** |
| Wipe memory | **"Delete everything you know about me"** |

## Key Features

- Desktop control, window tiling, files/Word/PDF/Excel/PowerPoint, built-in browser, and scheduled reminders.
- Coding projects with live preview (`</>`) and optional OpenCode agent.
- Voice (online & offline), vision, live screen guidance, songs, video editing, Blender, and science tools.
- System care, laptop guard mode, Google Workspace integration, and custom skills.

## Privacy & Security

- API keys, settings, and memory are encrypted for your Windows account (`data/`).
- Asks before destructive actions, sending/posting, spending money, or risky commands.
- Never enters passwords/cards, solves CAPTCHAs, or places trading orders (execution is off by default).
- Screen watching, live mode, and camera stay off until you explicitly enable them.

## Run From Source

```powershell
git clone https://github.com/yomide01/angelic-celestial-planetary-ai
cd angelic-celestial-planetary-ai
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock.txt
.\start.bat
```

To rebuild the single-file installer: `powershell -File installer\build.ps1`
