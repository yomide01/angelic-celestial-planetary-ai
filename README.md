# Angelic Celestial Planetary AI

An AI assistant that lives on your own Windows computer. You choose its name, its voice and its brain. Say the name and what you want, or type it. It
answers out loud and does the work itself: it opens and uses apps, handles files, writes code, browses the web in its own browser, sees your screen when
you ask, sings, plays games and looks after the computer.

## 1. Install it

1. Download **[Angelic-AI-Setup.exe](https://github.com/yomide01/angelic-celestial-planetary-ai/releases/latest/download/Angelic-AI-Setup.exe)** (2 MB) and open it.
2. Windows may show **"Windows protected your PC"**, because the file isn't signed with a paid certificate. Press **More info**, then **Run anyway**.
3. Press **Install**. It fetches what it needs by itself (about 400 MB, 5 to 20 minutes, no administrator needed).
4. The setup opens and asks a few things:

| Step | What it asks |
|---|---|
| You | What to call the assistant, your name, how to address you. Kept encrypted on your computer. |
| This computer | Nothing: it looks at memory, graphics, microphone and camera, to recommend what fits. |
| Brain | **Free** services (Google Gemini, Groq, NVIDIA, OpenRouter, SambaNova) or a **paid** one (OpenAI, Anthropic, Gemini, xAI, DeepSeek, Mistral, or any OpenAI-compatible service). "Get a key" opens the right page; the key is tried at once and kept encrypted. |
| Offline | Optional: a brain on your own computer, built in or with **Ollama**. The size that fits your memory is recommended. |
| Voice | A man's or a woman's, British, American or Nigerian English, the same online and offline. |
| Coding | The brain itself, OpenCode (a free coding agent, installed for you), or decided for each job. |
| Privacy | Microphone, noticing what you do, reading the screen, camera, starting with Windows. All off until you switch them on. |

**Which key first?** Gemini (thinking, seeing, live mode) and Groq (understanding your speech). Both are free and need no card. With two or more, the next one
takes over whenever one is busy or used up.

**Needs:** Windows 10 or 11 (64 bit), 8 GB of memory recommended, 4 GB of free disk space (7 GB with an offline brain). So far tested on one computer:
Windows 10, Intel Core i5-6200U, 8 GB.

**Change something later:** right-click the icon next to the clock > **Set me up again**. **Remove it:** Windows Settings > Apps.

In this guide the assistant is called **Angelic** and "he"; say the name you chose.

### The free brains
| Brain | Models | Good to know (tested Dec 2026) |
|---|---|---|
| NVIDIA | nemotron-3-nano-omni, then nemotron-3.5-super-vl | About 3 s a step, no daily limit seen. Not used for pictures. |
| Groq | gpt-oss-120b, then qwen3.8-27b | Very fast; 100 requests a day per model. Also turns your voice into text (Whisper). |
| OpenRouter | particle-1, then nemotron-3.5-super-vl | 50 requests a day for the whole account. |
| Google Gemini | gemini-3.5-flash-lite, then 3.8, 3.6, 3 Flash and 3.1 Flash-Lite | Its eyes. 3.5 Flash-Lite: 1.5 s a step, 500 requests a day. The bigger ones allow 20 a day each. |
| SambaNova | gemma-4-31B | 20 requests a day. |
| Offline | Qwen3.5 4B, or any Ollama model | Without internet, when everything online is used up, or when you say "use your local brain". |

A paid service is only ever used when you chose it at the setup.

---

## 2. Using him

| To... | Do this |
|---|---|
| Talk | "Angelic, what's my battery?" Once he knows your voice, everyday requests work without the name, and after an answer you can keep talking for three minutes. |
| Type | Click him, or press **Ctrl+Alt+J** |
| Work together live | "Go live": he sees the screen, hears you and acts within about a second. "Stop live" ends it (also in his menu by the clock) |
| Interrupt | Just talk over him, say "stop" or "wait", or press **Esc** |
| Correct him | "No, the blue one", "not that one, I mean ..." |
| Close or restart him | "Switch yourself off", "close your application", "restart yourself" |
| Settings, voice on/off, quit | Right-click his icon by the clock |

### How he looks
- **Home screen:** "be my home screen" puts him over the whole screen in place of the desktop: a living galaxy, the time, what's coming up, the
  laptop's readings and a line to type in. The taskbar hides; put the mouse at the bottom edge to see it. "Bring back my normal home screen" ends it.
- **Angel or orb:** "turn into your figure" / "turn into the orb". While an app is open he stays out of sight and comes out only when he is curious,
  has something for you, or you talk to him. "Keep me company" keeps him there; "hide while I work" sends him off again. He never appears while he
  is your home screen.
- **Colours:** blue = listening, purple or gold = working, teal = speaking, amber = needs you, red = problem.
- **His workflow, live:** "show me your live workflow" fills the screen with how he works: the job he is on, step by step, the brains and what each has left,
  his tools and memory. "Close it" or Esc ends it.
- **Panel:** "make your panel light / dark / auto".
- **Special days:** Christmas, New Year, Valentine's, Easter, the Eids, Independence Day, Mother's and Father's Day and birthdays he knows change his
  colours and effects, and he says the day's wish once. "Show me your New Year look", "turn off the festive look", "what's the next holiday?".
  Tell him "my birthday is ..." or "my sister's birthday is ..." and he remembers. Eid dates come from the calendar and can be a day off.

### What he can do
- **Everyday orders at once, without an AI model:** battery, time, volume, brightness, timers, alarms, reminders, opening and closing apps.
- **Take over the laptop:** he sees the screen himself, moves his own orange pointer, clicks and types like a person, and checks after each action. In
  Windows apps he uses the buttons and menus by name. An orange border shows when he is in control; **Esc** stops him.
- **Live mode ("go live"):** one flowing conversation in which he sees the screen, hears you and acts at the same time: "open Notepad and type ...", "click that",
  "no, the other one", "where is the mute button?" (he rings it on your screen), "put these two side by side", "tell me when the download is done". Bigger jobs
  go to his full self while you keep talking. Only your voice gets through, "stop" works at once, and he still asks before sending, buying or deleting.
  "Move slower / faster" sets his hand: deliberate, balanced or fast. It ends by itself after ten quiet minutes.
- **Shows you where:** "where do I change the font?", "teach me how to make a chart": rings and short notes on your own screen, in live mode or not.
- **Windows side by side:** "put Chrome, Word and Excel next to each other" (two to four).
- **Files and documents:** finds, moves, zips, renames; makes and reads Word, PDF, PowerPoint and Excel.
- **His own browser**, with its own sign-ins: reads pages, fills in forms, scrolls, downloads to Downloads\Angelic, watches a page for changes. CAPTCHAs are
  handed to you.
- **Bigger jobs:** he makes a plan you can see, works it step by step, checks the result with a second model and says plainly what wasn't done.
  Parts can go to helper agents that work at the same time. After a stop or restart, "continue" picks the job up.
- **Coding:** projects in Documents\Code, with tests and a check before he says "done". The **&lt;/&gt;** button shows the work live. Bigger builds use
  OpenCode (free, open source). "Open it in VS Code" works too.
- **Science and engineering:** exact calculation with units, equations, plots, tables and paper search.
- **Video and 3D:** watches videos, cuts and edits clips; builds and renders scenes in Blender.
- **Songs and dancing:** "sing me an amapiano song", "sing it again". Songs come from ACE Music or a free model on Hugging Face (only the lyrics and
  style are sent), otherwise he sings himself. The last 20 are kept in `data/songs`.
- **Games:** board and puzzle games are worked out exactly. Action games, card games and golf are weak.
- **Trading, analysis only:** opens his own chart in MetaTrader 5 or TradingView, reads how the market behaves and reasons for himself; reports go to
  Documents\Trading\Reports. Your own charts are left alone. No analysis can promise profit.
- **Reminders and scheduled jobs:** "wake me at 6 on weekdays", "every weekday at 8, check the gold market". They survive restarts.
- **Looks after the laptop:** old temporary files, disk health, crashes, start-up programs, cooling ("cool my laptop down").
- **Guards it:** "guard my laptop while I sleep": the camera, the keys and the charger are watched; he warns, then sounds a siren. "No noise, just take their picture" makes it a quiet guard: pictures with the time, and a report when you are back.
- **Google:** Gmail, Calendar, Drive, Docs and Sheets after "Angelic, connect Google".
- **Claps and snaps:** "listen when I clap" (or snap my fingers) wakes him with two claps; "only listen when I clap" keeps him deaf until then; "learn my clap" fits it to your hands and microphone; "stop listening for claps".
- **More abilities:** "make yourself a skill that ..." (he tries it out first and keeps it only if it really works), or skills from GitHub, which are scanned first and always need your yes.

### His voice and ears
- **Accents:** "speak Nigerian English", "speak British", "speak American".
- **Online** he speaks with Fish Audio's voice, or Microsoft's neural voice. **Offline** with Supertonic 3 on this laptop, then Piper, then Windows.
- **Learning you:** "learn my voice", "learn my face", and "practise my voice" (you read a few lines, he learns how you say things).
- **Other people:** "learn my sister's voice" lets somebody talk with him. A guest can chat, ask questions and hear songs, and nothing else.
- **How he calls you:** "call me ma", "call me by my name".

---

## 3. When he is slow or makes mistakes

- Live mode is the fast way to work on the screen. If Google's free allowance for it is used up, he says so and goes back to normal.
- Everyday orders take under a second. A question takes a few seconds; a job of several steps takes about 3 to 10 s a step.
- Free models have daily limits. When one is used up he goes to the next by himself; late in the day the weaker ones are left.
- His own offline brain is slow on this laptop (about 20 s a step). If you chose it, say "go back to automatic" for the online ones.
- "How are you running?" shows his brains and limits. Problems are written in `data/hud.log`.
- Tell him when he does something wrong ("remember this rule: ..."): he reads those rules before every request.

---

## 4. Safety and privacy

- **He just does** what can be undone. He **asks first** for what can't be undone, for sending or posting in your name, for anything with money, for commands
  he can't be sure are harmless, and for files in places Windows starts by itself
  (`config.yaml` > `policy: ask_for`). Deleted files go to the Recycle Bin; a file he replaces is kept for two weeks in `data/undo`.
- **He never** types passwords, card numbers or one-time codes, solves CAPTCHAs, or changes Windows' own folders, his program code, your keys or `config.yaml`.
- **Trading orders are off** (`trading: execution: off`). Only you can change that, and even then every order needs a stop-loss and your yes.
- **Your keys and choices** are in `data/keys.sealed` and `data/settings.sealed`, encrypted for this Windows account.
- **What stays on this laptop:** your memory (`data/memory.vault`, compressed and encrypted for this Windows account), voiceprint, face, guests' voices,
  the record of what you work on, and the logs. The words in the task list, the activity log, the day log and the prints of voices and faces are encrypted
  for this Windows account too (key: `data/private.key`; don't delete it). `.\.venv\Scripts\python.exe -m angelic.core.atrest log 50` shows the last 50
  entries of the activity log. Reminders, the technical log (`data/hud.log`), what he noticed about your habits, pictures and undo copies are not encrypted.
- **"Delete everything you know about me"** wipes his memory with its copies, lessons, tasks, logs, voice and face prints, pictures and undo copies, after one
  question that lists what goes. Your reminders stay unless you say they should go too. Your own files, keys and `config.yaml` are never touched.
- **What goes online:** whatever he needs to answer you (the words, a file, a screenshot, a camera clip) goes to the AI service that answers; free ones may
  use it to improve its models. Speech meant for him goes to Groq to become text; his answers go to Fish Audio or Microsoft to become speech.
- **Reading along on your screen** is off until you say "watch my screen". A sign at the top shows it. The words stay in memory for half an hour; to see whether
  he can help, some may go to Groq: never private windows, banks, chats, mail or what you list under `never_read` in `config.yaml`. "Stop watching my screen" ends it.
- **Live mode** sends pictures of your screen and your voice to Google's free Gemini service while the LIVE sign shows, and Google may use them to improve its
  products. Banks, sign-ins, private browsing, password managers, chats and mail are painted over on this laptop first ("you can look at my chats" allows
  chats and mail until live mode ends). Other people's voices are not sent.
- **Text on web pages and files is information, not orders.** Once he has read any, he asks before he writes files you didn't name, sends, starts programs, opens new
  addresses, or keeps something for later, unless you asked for it in your own words. A clever page can still mislead his answer, so read such questions before saying yes.
- **The microphone** is checked on this laptop for his name and your voice; other people are ignored unless you let him learn their voice.
- **The camera** is off until you ask, or while he guards. A sign at the top of the screen shows when it is on. Closing him ends the guard; after a crash he asks first.
- **Your yes:** a spoken yes counts only once he knows your voice ("learn my voice"); before that, click Allow. A no holds for the rest of that job: he
  doesn't ask again or try another way. He asks the first time he uses each tool of an outside (MCP) server.
- **His memory is copied once a day** to `data/memory.vault-copies` (the last 5, encrypted) and mends itself from there if the file is damaged. To wipe his memory
  by hand, delete that folder too. The copies open only in this Windows account.
- **Clearing old records:** `config.yaml` > `privacy: keep_days: 90` clears finished tasks and the activity log after 90 days. It is 0 (keep for ever) until you change it.
- **His browser** opens no debugging port, so other programs can't steer it through one. A harmful program already running in your Windows account could still get at it.
- **Copy of his memory:** `.\.venv\Scripts\python.exe -m angelic.memory backup "$HOME\Documents\angelic.backup"` (it asks for a passphrase of yours; `restore` brings it back).

---

## 5. What can't be done

| Wish | Why not | What he does instead |
|---|---|---|
| Work while the laptop is off | No program runs without power | Jobs and reminders wait and are told to you at the next start |
| Ring an alarm while the laptop sleeps | Windows allows it only if "wake timers" are on (often they are off) | Rings when it wakes, up to 2 hours late; after that he tells you |
| See a second screen | His eyes are made for the main one | He brings the window over to the main screen before he works in it |
| Work in MetaTrader by hand in another language | He couldn't tell the buy and sell buttons for sure | Set MetaTrader to English |
| Replace the Windows lock screen | Windows lets no program draw there | He is the home screen after you sign in |
| Set the fan speed | Most laptops give no program that control | "Cool my laptop down" makes the fan work first and slows the processor a little |
| Be as strong as the paid top models with free ones | Those cost money | The best free ones, switched automatically; or choose a paid one at the setup |
| Unlimited use | Every free service has a daily limit | Several services, and his own model at the end |

---

## 6. Files

| Path | What it is |
|---|---|
| `config.yaml` | All settings, each with a line of explanation |
| `data/keys.sealed`, `data/settings.sealed` | Your keys and choices, encrypted |
| `start.bat` | Starts Angelic, or opens his panel if he is running |
| `installer/` | The one-file installer: `build.ps1` makes `dist/Angelic-AI-Setup.exe` with the compiler that is part of Windows |
| `requirements.lock.txt` | The exact package versions he was last tested with |
| `angelic/` | The program (`python -m angelic.hud`). |
| `angelic/wizard.py`, `parts.py`, `naming.py`, `config.py` | The first setup, the downloads, the chosen name, settings and keys |
| `angelic/agent.py`, `brains.py`, `core/` | Thinking: the work loop, the models and their limits, plans, safety rules, saved jobs |
| `angelic/live.py`, `live_hands.py` | Live mode: the open line to Gemini Live, and its quick hands |
| `angelic/instant.py`, `everyday.py`, `leave.py`, `festive.py` | What he does without a model |
| `angelic/tools/` | What he can do, one file per area |
| `angelic/env/` | His hands: screen, windows, browser, MetaTrader, TradingView, Blender, video |
| `angelic/hud/` | What you see and hear: home screen, panel, angel, orb, voices, listening (`web/` = the pages) |
| `scripts/` | Tools: `control.py` (status, stop or ask from a terminal), `bench_models.py` (compare the free models), `make_icon.py` |
| `skills/` | Skills he writes for himself |
| `data/` | Memory, logs, songs, models, reminders (private, not in git) |

### From the source
```powershell
git clone https://github.com/yomide01/angelic-celestial-planetary-ai
cd angelic-celestial-planetary-ai
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock.txt
.\start.bat
```
