# AAT Junior: your laptop's own AI assistant

AAT Junior ("Junior") lives on this laptop as a see-through glowing orb in the corner of the screen, and
starts with Windows. Just say **"Junior, ..."** followed by your request: no clicking, no terminal. It answers
out loud. Click the dot when you'd rather type. It thinks with three free AI "brains", remembers you between
sessions, knows this machine in detail, and can act on it: open apps, read and organise files, run commands and
code, browse the web in its own browser window, see your screen and camera, use your mouse and keyboard, and
sleep, lock, restart, shut down or update the laptop. Anything risky asks you first.

---

## 1. Setup (about 10 minutes, all free)

### Get your free API keys
You need at least one. Get all three so Jarvis has backups.

| Brain | Where to get the key | What you get free (Dec 2026, it changes, so check your dashboard) |
|---|---|---|
| **main**: Google Gemini, **gemini-4-helium** (then gemini-3.8-flash, gemini-3.7-flash) | <https://aistudio.google.com/apikey> | The smartest Gemini on the free tier: Gemini 4 family (tested 21 Dec 2026: Gemini 4 Carbon/Neon and Pro answer "limit: 0" on free keys). Reads up to ~1M tokens and can see images. Free limits are per model, so the two Flash models add capacity when Helium is busy. |
| **backup-1**: Groq, **openai/gpt-oss-120b** (then qwen3.8-27b, gpt-oss-20b) | <https://console.groq.com/keys> | Very fast. Groq's free tier has only these 3 tool-using models, each 100 requests/day and 8,000 tokens/minute. Also turns your voice into text (Whisper). |
| **backup-2**: OpenRouter, **nvidia/nemotron-3.5-super-vl:free** | <https://openrouter.ai/keys> | Free; reads text, images and video; 1M context. 50 requests/day on a free account. |

### Install
Already done on this laptop. On a new one: double-click **`setup.bat`**, then run `install_shortcuts.ps1`.

### Connect the brains
Keys live in `.env` on this laptop only. To change them: tray icon > **Connect / change API keys**, or edit
`.env` in Notepad.

---

## 2. Using it

### Junior's face (normal use)
| To... | Do this |
|---|---|
| Talk | Say **"Junior, ..."** ("Junior, what's my battery?"). Once it knows your voice, requests in your voice ("open Chrome", "what's the time?") work without the name, and after an answer you can keep talking for a minute. |
| Teach it you | "Junior, learn my voice" (read 3 sentences) and "Junior, learn my face" (look at the camera). It also keeps learning your voice every time you say "Junior, ...". |
| Type | Click the orb (or press **Ctrl+Alt+J**). A small panel opens; type and press Enter. |
| Close the panel | Click the orb again, the X, or press Esc |
| Stop it talking or working | Esc in the panel, or "cancel" |
| Move the orb | Drag it anywhere; it remembers the spot |
| Settings, hide the orb, voice on/off, quit | Right-click Junior's icon in the tray (bottom-right, by the clock; maybe under the ^ arrow) |

The face is a see-through orb of moving light. When nothing is open on screen (or you haven't touched the
laptop for 3 minutes) it rests, full-size, in the middle of the screen. While you work it's a small faint orb in
the corner that steps aside while you're typing or clicking (it comes back when you pause, or when you move the
mouse towards it).
When Junior listens, thinks or speaks it grows into the full face, with a voice waveform and rotating rings:
blue = listening, purple = working, teal = speaking, amber = needs you, red = problem.

- **Just does it:** Junior acts on what you ask without asking permission (you can turn asking back on per
  kind of action in `config.yaml` > `safety`). Exceptions: real-money trades ask first, deleted files go to
  the Recycle Bin, restart/shut down give 15 seconds to say "cancel", and Windows itself shows its admin
  prompt (UAC) for installing Windows updates. Junior never types passwords or card numbers.
- **One mind:** it never mentions which AI model answered, and replies say what was done, not how (no code or
  commands read out unless you ask).
- **Stays out of your way:** while Junior uses the screen or apps, the orb and panel disappear (and they're
  never in its screenshots). It also hides during full-screen videos, games and slideshows.
- **Its own browser:** "Junior, find me cheap flights to Abuja" opens *Junior's Browser*, a real Edge window
  with its own sign-ins (separate from yours). It reads pages, clicks, fills forms, scrolls, downloads (to
  Downloads\Junior) and looks at pages with vision. Sign in to sites there once and Junior stays signed in.
  It opens *inside the chat panel* (browser on the left, chat on the right): drag the panel's top-left corner
  to resize, the size button cycles small / medium / big, the pop-out button gives it its own window (the same
  button in the browser's bar docks it back), and the x puts it away. Junior's own glowing pointer (labelled
  "Junior") glides around the page so you can watch every move, click and drag.
  Everything is real mouse and keyboard inside the page: key-by-key typing (long text is pasted), key combos
  (ctrl+a...), scrolling the exact panel or chat it means, hover menus, right-click, dragging sliders and
  boxes, and reading/clicking inside embedded frames (payment boxes, players, widgets). It comes to the front
  when it works, rejects cookie banners for you (`browser: cookies` in config.yaml), skips YouTube ads the moment
  "Skip" appears (unskippable ones play muted), and can *watch* a page until something changes - even in the
  background, telling you out loud when it happens. Picture-heavy pages (charts, maps) get a screenshot look
  automatically, with numbered tags on everything clickable.
- **Eyes (live video):** the camera stays on (its light stays on too), so Junior always knows who's at the laptop
  (offline face recognition, a few times a second; frames stay in memory, never saved) and says "welcome back"
  when you return after 5+ minutes. "What am I holding?" looks at the live picture; "watch me / what am I
  doing?" looks at a few seconds of video. "Junior, close your eyes" turns the camera off ("open your eyes"
  back on). It pauses while the laptop is locked.
- **Singing and music:** "Junior, sing me a song" (its own lyrics, a sing-song synthetic voice over a little
  backing track) or "play Burna Boy" (finds it on YouTube in its browser and plays it).
- **Long jobs:** for big tasks Junior keeps a work notebook (`data/tasks.json`: goal, plan, progress) and
  works in rounds, so it can keep going for hours without losing track, and after a restart it tells you about
  the unfinished job ("say continue"). The real limit is the free AI quota: roughly a few hundred steps a day.
- **Memory:** permanent, on this laptop (`data/memory.db`): facts about you ("remember that..."), and every
  conversation, searched each time you talk.
- **Power and updates:** sleep, lock, sign out, restart, shut down, cancel, check/install Windows updates,
  update all apps.
- **Coding:** projects in Documents\Code, each with its own Python environment (or npm) and git. Junior writes
  the code, runs and tests it, fixes errors, opens it in VS Code or a terminal, and installs tools and packages
  (winget, pip, npm).
- **Trading:** "Junior, analyse gold on MT5", "show me EURUSD on TradingView". It reads MetaTrader 5
  (account, prices, positions, history), computes trend, EMAs, RSI, MACD, ATR, structure, support/resistance
  and candle patterns on several timeframes, and can place/modify/close orders: always with a stop-loss and
  risk-based size (max 2% a trade). Your account is a REAL-money account, so every order asks you first. In
  MT5, turn on the "Algo Trading" button so orders are allowed. No analysis can promise profit.
- **Google Workspace:** Gmail (search, read, send, reply, drafts), Calendar, Drive, Docs, Sheets. One-time
  setup: say "Junior, connect Google" and it shows the steps (create a free OAuth client in your own Google
  Cloud project, publish it, then approve once in the browser). After that it stays connected.
- **Starts with Windows** and says hello; says "Welcome back" when you unlock after a couple of minutes.
- **Lock screen:** Windows doesn't let any app draw on the lock screen (it's a protected secure desktop), and
  listening while locked is off by default, because anyone near a locked laptop could give it commands.
- **Microphone and privacy:** each phrase spoken near the laptop is checked offline, on this laptop: a small
  speech model listens for "Junior" and a voiceprint model checks whether it's your voice (your voiceprint is
  `data/voiceprint.npz`; your face is `data/faces.npz`; neither leaves the laptop). Only phrases meant for
  Junior go to Groq's Whisper to be turned into text. Phrases aren't saved or logged. Other people's voices
  are ignored once it knows yours.
- **Voice:** a natural Microsoft neural voice (needs internet; reply text goes to Microsoft's speech service).
  Offline it uses the built-in Windows voice. Change it in `config.yaml` (`hud: voice`).
- **Turn off auto-start:** delete `AAT Junior` from the folder that opens with Win+R > `shell:startup`
  (or run `.\install_shortcuts.ps1 -Remove`).
- Problems? See `data/hud.log`.

### Terminal mode (optional)
`start_jarvis.bat` opens the original text version. Examples of things to ask (in either mode):

- `what's my battery health?` / `how much space is left on my drives?`
- `open spotify` / `close chrome`
- `find my CV in Downloads and summarise it`
- `what's the latest news about AI?` (live web search)
- `go to bbc.com in your browser and read me the top headline` (its own browser window)
- `look at my screen: what does this error mean?`
- `look through the camera: what am I holding?`
- `remember that my sister's birthday is 3 March` / `what do you remember about me?`
- `make yourself a skill that tells me the weather for a city`

| Command | What it does |
|---|---|
| `/voice` or `/v` | Talk instead of typing (press Enter to stop recording). Needs the Groq key. |
| `/speak on` / `/speak off` | Read replies out loud (offline Windows voice) |
| `/status` | Brains, models, deprecation notices, tools, memory |
| `/refresh` | Re-check every brain's models now |
| `/memory` / `/forget 12` | See or delete what Jarvis remembers |
| `/exit` | Quit |

**Emergency stop:** while Jarvis is using your mouse/keyboard, slam the mouse into any screen corner.
`Ctrl+C` stops the current task.

---

## 3. How the brains work

- **Failover:** brains are tried top to bottom (`config.yaml`). If the main brain is rate-limited, out of daily
  quota or down, it "rests" and the next brain answers. The moment its rest is over, the main brain takes back
  over. Switching is invisible (it's one mind; `data/hud.log` records which model answered), and a task
  started on one model continues on another. Each provider slot also has extra models, because free limits
  apply per model.
- **Why it used to get rate-limited:** every step of a task is one request, and each request used to send
  ~4,500 tokens (all tools + 40 old messages) while Groq's free tier allows 8,000 tokens a minute. Now only the
  core tools are sent (~2,600 tokens), extra tool sets (coding, trading, Google...) only when a request needs
  them, with the last 16 messages; and short per-minute limits are waited out instead of switching.
- **Speed:** Gemini gets 3.5 seconds; if it hasn't answered, Groq is asked at the same time and the first answer
  wins (the slow one rests 2 minutes, so the rest of the task stays fast). Speech starts after the first
  sentence is ready, and your words are turned into text by the most accurate Whisper model, told your folder
  names and that you speak Nigerian English.
- **Never on old models:** with `model: auto`, every day Jarvis lists each provider's models, drops deprecated
  ones, ranks the rest by the `prefer` list and version number, and tests its pick with one tiny request.
- **Knows when a brain is being deprecated:** it notices when its model disappears from the provider's list,
  is marked deprecated, starts returning "model not found", or the provider silently answers with a different
  model. It tells you, logs it (`data/notices.json`), knows about it in conversation, and switches to the best
  current model.
- **More brains:** add more entries to `config.yaml` (any OpenAI-compatible provider). With free tiers, more
  backups means fewer "all brains busy" moments.

**Honest note on free limits:** one request to Jarvis can take 2-10 brain calls (each tool step is one call).
On free tiers that means a few dozen to a couple of hundred actions a day across all three brains. If you
outgrow that, a paid key for any one brain removes the problem.

---

## 4. Safety and privacy

- At your request nothing asks first except real-money trades. Each kind of action can be switched back to
  "ask first" in `config.yaml` > `safety` (commands, files, mouse/keyboard, browser typing, closing apps,
  power, installs, sending email, new skills).
- Jarvis treats text on web pages, files and the screen as information, not orders, so a web page can't tell
  it what to do. It won't type passwords or payment details, and only sends emails or messages you asked for.
- Every action is logged in `data/audit.log`.
- **Privacy:** your memory, logs and files stay on this laptop. But whatever Jarvis reads to answer you
  (a file, a screenshot, a camera photo) is sent to the AI provider. Free tiers may use that data to improve
  their models, so don't point Jarvis at documents you'd never share with Google or OpenRouter's providers.
- Keep `.env` private: it holds your keys.

---

## 5. What's real and what isn't

Some parts of the original idea can't exist as described. Here is what Jarvis does instead:

| Wish | Reality | What we do instead |
|---|---|---|
| Works when the laptop is **dead/off** | No software can run on, or control, a computer with no power. | Phase 4 below: a free 24/7 cloud copy of Jarvis you reach from your phone, which keeps chatting, searching and remembering while the laptop is off and queues laptop jobs for when it's back on. Wake-on-LAN can wake a *sleeping*, plugged-in laptop on Ethernet. |
| **Self-aware** | No AI today is conscious. | Self-monitoring: it knows its brains, models, limits, tools, memory and deprecation warnings, and can report on itself (`/status` or "how are you running?"). |
| **Improves itself** | Letting an AI rewrite its own core unsupervised is how it breaks itself. | It writes new skills (tools) for itself, which you review and approve, and logs improvement ideas in `data/improvement_ideas.md`. |
| The **smartest models, free** | The top models (Claude, GPT, Gemini Pro-class) cost money through their APIs. | The best free models available, auto-upgraded daily, with failover. |
| **Unlimited context** | Every model has a limit. | Gemini's ~1M-token window for big jobs, plus permanent local memory that's searched every time you talk. |
| **Train the models** to be as capable as Claude/Codex | The free hosted models can't be fine-tuned, and a laptop can't train a model of that class. | Junior learns the way top agents do: a short rulebook (`data/lessons.json`) built from your corrections and the rules you give it ("Junior, remember this rule: ..."), read before every request. |

### MetaTrader 5 chart helper (one-time step)

To let Junior switch your MT5 chart's symbol and timeframe and draw its analysis (zones, entry, stop-loss,
targets), add its chart helper once. In MT5, press **Ctrl+N** (Navigator), open **Expert Advisors > AAT Junior**,
drag **JuniorBridge** onto your chart and press **OK**. It contains no trading code, so it can never open,
close or change an order. It stays on the chart after restarts.

Then say things like "XAUUSD, 30 minutes", "analyse this and give me a setup" or "clear your drawings".
Junior reads the market type on three timeframes, picks the strategy that fits it (trend pullback, range
reversal, squeeze breakout, or no trade), and draws the plan on your chart. It never places a trade unless you
tell it to, and it asks first on a real account. It will never click inside the MT5 window.

### Code tab

The **&lt;/&gt;** button in the chat panel opens Junior's coding workspace. It shows the project Junior is working
on, its files (click one to read it), and every file write, install and command with its output, live.

---

## 6. Roadmap

**Phase 1, done (this version):** three brains with failover and deprecation watching, memory, full laptop
knowledge, apps, files, PowerShell, live web search, its own browser, screen vision, mouse/keyboard, camera
snapshots, push-to-talk voice, spoken replies, self-written skills.

**Phase 2a, done:** the glowing on-screen face, "Hey Jarvis" wake word (offline), hotkey, spoken
conversation with follow-ups, tray icon, start with Windows, welcome-back greeting on unlock, on-screen
permission cards and key setup.

**Phase 2b, done:** AAT Junior: the orb face, voice recognition (your voice only, no name needed), face
recognition, its own Edge browser, coding workspace, MT5/TradingView trading, Google Workspace, act-without-asking.

**Next:** live camera and voice conversation through Gemini's Live API (the free tier allows only a few
sessions a day).

**Phase 3, phone control (laptop on):** a free Telegram bot running on the laptop, so you can message Jarvis
from your phone anywhere, approve risky actions with buttons, and get screenshots back.

**Phase 4, 24/7 (laptop off):** move the phone-facing part to a free always-on server (Oracle Cloud's Always
Free ARM VM: 4 cores, 24 GB RAM; it needs a card for identity checks and capacity is often limited). The laptop
connects to it whenever it's on; when it's off, cloud Jarvis keeps working and queues laptop tasks.

---

## Files

| Path | What it is |
|---|---|
| `config.yaml` | Brains, safety switches, voice and on-screen (`hud:`) settings |
| `.env` | Your API keys (private) |
| `jarvis/` | The code: `brains.py` (failover), `model_watch.py` (deprecation watching), `agent.py` (thinking loop), `memory.py`, `laptop.py`, `tools/` |
| `jarvis/hud/` | Junior on screen: `app.py` (dot, panel, tray, hotkey), `listen.py` ("Junior" trigger, recording), `speak.py` (voice), `web/` (dot and panel pages) |
| `jarvis/tools/power.py` | Sleep, lock, restart, shut down, Windows and app updates |
| `install_shortcuts.ps1` | Adds AAT Junior to Startup, the desktop and the Start menu (`-Remove` undoes it) |
| `skills/` | Skills Jarvis wrote for itself |
| `data/` | Memory database, audit log, notices, browser profile, captures (private) |
| `tests/test_offline.py` | Checks failover, tools and memory without needing any API key |
