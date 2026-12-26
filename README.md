# AAT Junior: your laptop's own AI assistant

AAT Junior ("Junior") lives on this laptop and starts with Windows. Say **"Junior, ..."** and what you want, or type it
in his panel. He answers out loud and does the work himself: opens and uses apps, reads, writes and organises files,
runs commands and code, browses the web in his own browser, sees your screen (and the camera when you ask), uses the
mouse and keyboard, sings, plays games, and looks after the laptop.

He thinks with free online AI models that take over from each other, and with a small model of his own on this laptop
when there is no internet. He only ever uses free models: a paid one is refused even if it is written in `config.yaml`.

*Last brought up to date: 26 December 2026.*

---

## 1. Setup

Already done on this laptop. On a new one:

1. Double-click **`setup.bat`** (makes a private Python environment and installs what he needs).
2. Get the free keys below and paste them in `.env`, or later through the tray icon > **Connect / change API keys**.
3. Run `install_shortcuts.ps1`: Junior starts with Windows and gets a desktop icon (`-Remove` undoes it).

### The brains
They are tried in this order. You need one key at least; the first four together work best.

| Brain | Models | Free key from | Good to know (tested Dec 2026) |
|---|---|---|---|
| **main**: NVIDIA | nemotron-3-nano-omni, then nemotron-3.5-super-vl | <https://build.nvidia.com> | Winner of my test of all free models; about 3 s a step, no daily limit seen. Not used for pictures. |
| **backup-1**: Groq | gpt-oss-120b, then qwen3.8-27b | <https://console.groq.com/keys> | Very fast; 100 requests a day per model, 8,000 tokens a minute. Also turns your voice into text (Whisper). |
| **backup-2**: OpenRouter | particle-1, then nemotron-3.5-super-vl | <https://openrouter.ai/keys> | 50 requests a day for the whole account. |
| **backup-3**: Google Gemini | gemini-3.5-flash-lite, then 3.8, 3.6, 3 Flash and 3.1 Flash-Lite | <https://aistudio.google.com/apikey> | His eyes. 3.5 Flash-Lite won the latest test: 1.5 s a step, 500 requests a day. The bigger ones allow only 20 a day each. |
| **backup-4**: SambaNova (optional) | gemma-4-31B | <https://cloud.sambanova.ai> | Off until its key is there; 20 requests a day. |
| **offline** | Qwen3.5-4B on this laptop | no key | Without internet, when everything online is used up, or when you say "use your local brain". Simple jobs, slowly. |

Optional keys: `FISH_API_KEY` (a more human voice, <https://fish.audio>) and `HF_TOKEN` (more songs a day, Hugging Face).

Keys live only in `.env` on this laptop. Never share that file.

---

## 2. Using him

| To... | Do this |
|---|---|
| Talk | "Junior, what's my battery?" Once he knows your voice, everyday requests work without the name, and after an answer you can keep talking for three minutes. |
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
- **His own browser**, with its own sign-ins: reads pages, fills in forms, scrolls, downloads to Downloads\Junior, watches a page for changes. CAPTCHAs are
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
- **Google:** Gmail, Calendar, Drive, Docs and Sheets after "Junior, connect Google".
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
- **He never** types passwords, card numbers or one-time codes, solves CAPTCHAs, or changes Windows' own folders, his program code, `.env` or `config.yaml`.
- **Trading orders are off** (`trading: execution: off`). Only you can change that, and even then every order needs a stop-loss and your yes.
- **What stays on this laptop:** your memory (`data/memory.vault`, compressed and encrypted for this Windows account), voiceprint, face, guests' voices,
  the record of what you work on, and the logs. The words in the task list, the activity log, the day log and the prints of voices and faces are encrypted
  for this Windows account too (key: `data/private.key`; don't delete it). `.\.venv\Scripts\python.exe -m jarvis.core.atrest log 50` shows the last 50
  entries of the activity log. Reminders, the technical log (`data/hud.log`), what he noticed about your habits, pictures and undo copies are not encrypted.
- **"Delete everything you know about me"** wipes his memory with its copies, lessons, tasks, logs, voice and face prints, pictures and undo copies, after one
  question that lists what goes. Your reminders stay unless you say they should go too. Your own files, `.env` and `config.yaml` are never touched.
- **What goes online:** whatever he needs to answer you (the words, a file, a screenshot, a camera clip) goes to the free AI service that answers, which may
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
- **Copy of his memory:** `.\.venv\Scripts\python.exe -m jarvis.memory backup "$HOME\Documents\junior.backup"` (it asks for a passphrase of yours; `restore` brings it back).

---

## 5. What can't be done

| Wish | Why not | What he does instead |
|---|---|---|
| Work while the laptop is off | No program runs without power | Jobs and reminders wait and are told to you at the next start |
| Ring an alarm while the laptop sleeps | Windows allows it only if "wake timers" are on (they are off here) | Rings when it wakes, up to 2 hours late; after that he tells you |
| See a second screen | His eyes are made for the main one | He brings the window over to the main screen before he works in it |
| Work in MetaTrader by hand in another language | He couldn't tell the buy and sell buttons for sure | Set MetaTrader to English |
| Replace the Windows lock screen | Windows lets no program draw there | He is the home screen after you sign in |
| Set the fan speed | This laptop gives no program that control | "Cool my laptop down" makes the fan work first and slows the processor a little |
| Be as strong as the paid top models | Those cost money | The best free ones, tested and switched automatically |
| Unlimited use | Every free service has a daily limit | Several services, and his own model at the end |

---

## 6. Files

| Path | What it is |
|---|---|
| `config.yaml` | All settings, each with a line of explanation |
| `.env` | Your keys (private); `.env.example` is the empty form |
| `start_jarvis.bat` | Starts Junior, or opens his panel if he is running |
| `setup.bat`, `install_shortcuts.ps1`, `requirements.txt` | Installing him |
| `requirements.lock.txt` | The exact package versions he was last tested with |
| `jarvis/` | The program (`python -m jarvis.hud`). The folder kept its first name |
| `jarvis/agent.py`, `brains.py`, `core/` | Thinking: the work loop, the models and their limits, plans, safety rules, saved jobs |
| `jarvis/live.py`, `live_hands.py` | Live mode: the open line to Gemini Live, and its quick hands |
| `jarvis/instant.py`, `everyday.py`, `leave.py`, `festive.py` | What he does without a model |
| `jarvis/tools/` | What he can do, one file per area |
| `jarvis/env/` | His hands: screen, windows, browser, MetaTrader, TradingView, Blender, video |
| `jarvis/hud/` | What you see and hear: home screen, panel, angel, orb, voices, listening (`web/` = the pages) |
| `scripts/` | Tools: `junior_socket.py` (status, stop or ask from a terminal), `bench_models.py` (compare the free models), `make_icon.py` |
| `skills/` | Skills he writes for himself |
| `data/` | Memory, logs, songs, models, reminders (private, not in git) |
