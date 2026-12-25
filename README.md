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
| **main**: NVIDIA, **nemotron-3-nano-omni** (then nemotron-3.5-super-vl) | <https://build.nvidia.com> | The winner of the test of all the free models on 24 Dec 2026 (`scripts/bench_models.py`): as right as the best, about 3 s a step, and no daily limit seen. It can't see pictures: the Gemini models do that. |
| **backup-3**: Google Gemini, **gemini-4-helium** (then gemini-4-hydrogen and the Flash models 3.8, 3.7, 3.6, 3.5, 2.5) | <https://aistudio.google.com/apikey> | Junior's eyes, and the reserve: Helium and Hydrogen allow only 20 requests a day (tested 21 Dec 2026: Gemini 4 Carbon/Neon and Pro answer "limit: 0" on free keys). Reads up to ~1M tokens and can see images. Free limits are per model, so each extra Gemini adds its own daily allowance. |
| **backup-1**: Groq, **openai/gpt-oss-120b** (then qwen3.8-27b; gpt-oss-20b does side jobs) | <https://console.groq.com/keys> | Very fast. Groq's free tier has only these 3 tool-using models, each 100 requests/day and 8,000 tokens/minute. Also turns your voice into text (Whisper). |
| **backup-2**: OpenRouter, **nvidia/nemotron-3-ultra-550b-a55b:free** (then nemotron-3.5-super-vl, which can see) | <https://openrouter.ai/keys> | 50 requests/day for the whole account, whichever model is used. |
| **backup-3**: NVIDIA, **nvidia/nemotron-3-ultra-550b-a55b** (then nemotron-3.5-super-vl) | <https://build.nvidia.com> | About 4 s an answer; 24 quick requests in a row hit no limit (tested 23 Dec 2026). |
| **offline**: Qwen3.5-4B on this laptop | no key | Used only without internet, or when every online model is used up for the day. Simple jobs only. |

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
| Talk | Say **"Junior, ..."** ("Junior, what's my battery?"). Once it knows your voice, requests in your voice ("open Chrome", "what's the time?") work without the name, and so does anything plainly said to it ("are you hearing me?"). After any answer, spoken or typed, you can keep talking for three minutes without the name. When someone else is talking in the room it only takes what is meant for it. |
| Teach it you | "Junior, learn my voice" (read 3 sentences) and "Junior, learn my face" (look at the camera). It also keeps learning your voice every time you say "Junior, ...". |
| Type | Click the orb (or press **Ctrl+Alt+J**). A small panel opens; type and press Enter. |
| Close the panel | Click the orb again, the X, or press Esc |
| Stop it talking or working | Esc in the panel, or "cancel" |
| Move the orb | Drag it anywhere; it remembers the spot |
| Settings, hide the orb, voice on/off, quit | Right-click Junior's icon in the tray (bottom-right, by the clock; maybe under the ^ arrow) |

The face is a small globe of dark glass with a galaxy and orbiting rings inside; each state moves differently. When nothing is open on screen (or you haven't touched the
laptop for 3 minutes) it rests, full-size, in the middle of the screen. While you work it's a small faint orb in
the corner that steps aside while you're typing or clicking (it comes back when you pause, or when you move the
mouse towards it).
When Junior listens, thinks or speaks it grows into the full face, with a voice waveform and rotating rings:
blue = listening, purple = working, teal = speaking, amber = needs you, red = problem.

- **Just does it:** Junior has full authority over the laptop: apps, files, settings, installs, updates, coding and the
  browser, without asking. It asks only when something can't be undone (deleting for good, formatting, wiping), speaks in
  your name (sending, posting) or costs money; trading is off unless you switch it on (and then asks). Deleted files go to
  the Recycle Bin, a file it replaces is kept for two weeks in `data/undo`, and restart/shut down give 15 seconds to say
  "cancel". Windows itself still shows its admin prompt (UAC) where it wants one. Junior never types passwords or card numbers.
- **Thinks for itself:** Junior keeps a private record of what you work on (window titles, on this laptop only, 7 days: "what
  have I been doing today?") and notices things: an error message, a finished download, the laptop choking, hours without a
  break. Its own model decides whether that's worth a word; there are no ready-made lines and silence is normal. "Don't disturb
  me" keeps it quiet. Settings: `initiative` in `config.yaml` > `hud`.
- **A body of its own:** say "turn into your figure" / "turn into the orb". The winged figure of light flies about by itself, clear of your mouse,
  your typing and the middle of your window; clicks go through it unless your mouse rests on it. Its colour shows what it is doing, its mood and
  memories decide what it does. Try "do a trick", "do a backflip", "fly around", "guard your folder", "why did you do that?", "be still". Orders are kept until their time is up or you say "you can move": "go to the corner, stay put and meditate for 2 hours". "Close yourself" and "restart yourself" work too, and "alert me if someone comes close to my laptop" keeps his eyes open and rings.
- **Minds its own folder:** open it and Junior comes to stand guard; open, change or remove its files and it gets nervous, puts up its fists or takes
  fright. It's all show: nothing is ever blocked or undone. Setting: `guard_home`.
- **Reads along and lends a hand:** Junior reads the words on your screen with Windows' own text recognition, offline, and keeps them in memory for half
  an hour, never on the disk. Private windows, banks, chats and mail are never read. Two things can go online: to decide whether it can help with what
  you're doing or with an error you're stuck on, the words go to Groq; and when you answer its offer or ask what it saw, they go to the model that
  answers. "Stop watching my screen" switches it off, also after a restart. Setting: `watch_screen`.
- **Company:** after a while without a word it may start a chat, and it reminds you of work you began and left. Settings: `chat_every_minutes`,
  `initiative_a_day`. At night it shows a bubble instead of speaking.
- **Looks after the laptop:** twice a day, when you're away, it removes temporary files older than a week and checks protection, disk health, crashes,
  space and new start-up programs ("clean my laptop", "what have you done for my laptop?"). It never touches documents or empties the Recycle Bin.
- **Its own small model first, when it fits:** long quiet jobs on this laptop ("overnight, sort my Pictures by date") and "use your local brain to ..."
  run on Qwen3.5-4B even with internet: no limits and nothing leaves the laptop, but slow (about 20 s a step). What it can't do goes online.
- **Knows Windows:** 41 ready skills (`jarvis/tools/windows_skills.py`) for Wi-Fi, Bluetooth, hotspot, power, startup apps, health
  checks, crashes, searching inside files, the Recycle Bin, printers, reading text in pictures and more.
- **Plans, asks, checks:** bigger requests get a short plan first (shown in the panel, ticked off as it goes);
  if something is unclear Junior asks you on a card instead of guessing; when it finishes, a second model checks
  the work against what you asked, and anything not done is said plainly. "Continue" picks a task back up after
  a stop or restart without redoing finished steps.
- **Stop, wait, change that:** while Junior works or talks you can say (or type) "stop" (it stops and tells you
  what was finished, what was cut off midway and may be half-done, and what never started), "wait" / "hold on"
  (it pauses at the next safe point until "go on"), or just say the correction ("no, the blue one") and it
  switches to it. Once it knows your voice you can talk over it: your voice interrupts, its own doesn't.
- **Uses apps through their controls:** for Windows apps (Notepad, Settings, Explorer, dialogs...) Junior reads
  the app's buttons, boxes and menus by name (Windows UI Automation), acts on them and checks the result, rather
  than guessing where to click. Blind clicking is held back until it has looked.
- **Browser automation:** inside its own browser it reads pages as an accessibility outline with references
  for every control (Playwright attached to Junior's own browser on a private local port), checks a button is
  really clickable before pressing it, reads back what it typed, and never types into card-number or
  one-time-code fields.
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
- **Eyes:** the camera is off until you ask ("what am I holding?", "what am I doing?" looks at a few seconds of
  video). "Junior, open your eyes" keeps it on, so Junior knows who's at the laptop (offline face recognition,
  frames are never saved) and says "welcome back" when you return; "close your eyes" turns it off again.
  `eyes_live: true` in `config.yaml` makes always-on the default.
- **Singing and music:** "Junior, sing me an amapiano song" (its own lyrics; sung or rapped over a beat made for that
  song) or "play Burna Boy" (finds it on YouTube in its browser and plays it). Songs come from a free open music model on
  Hugging Face first: about one a day without an account, more with a free token as `HF_TOKEN=` in `.env`; only the
  lyrics and the style are sent (`sing_studio: false` turns that off). Otherwise Junior sings with its own voice. The
  last 20 songs are kept in `data/songs`.
- **Taskbar:** one AAT Junior button: tap it to open or close the panel; orange means Junior has a question for you.
- **Long jobs:** every task, its plan and each finished step are saved (`data/tasks.db`), so after a stop or a
  restart Junior offers to pick the job up where it was ("say continue"). The real limit is the free AI quota:
  roughly a few hundred steps a day.
- **Instant answers:** battery, time, volume, brightness, timers, "open Notepad", "close Chrome" and similar need no
  AI model: they happen at once and use no quota (`instant_answers` in `config.yaml`).
- **Documents:** Word, PDF, PowerPoint and Excel files, made properly ("make me a 2-page PDF about...", "put this in
  a spreadsheet"), and it reads them too. It also copies, zips and unzips, and finds big, old or duplicate files.
- **Memory:** permanent, on this laptop (`data/memory.vault`: compressed and encrypted, only this Windows account can open it; `python -m jarvis.memory backup <file>` makes a copy with a passphrase of yours): facts about you ("remember that..."), and every
  conversation, searched each time you talk.
- **Power and updates:** sleep, lock, sign out, restart, shut down, cancel, check/install Windows updates,
  update all apps.
- **Coding:** projects in Documents\Code, each with its own Python environment (or npm) and git. Junior works
  like a professional: before building anything significant it shows you the plan on a card (files and
  folders, dependencies, exact install / run / test commands) and waits for "Go ahead"; then it writes the
  code and tests, and runs **code_check** (compiles every file, runs the tests, reads VS Code's Problems list)
  until it passes. It isn't allowed to say "done" or "tests passed" without a passing check; if it can't get
  one, it tells you so. It works inside **VS Code** through its own extension (`vscode-junior`, installed):
  opens files at a line, edits and saves through the editor, reads the errors the language servers report,
  and runs commands in a visible "Junior" terminal. (In a folder VS Code hasn't been told to trust, VS Code's
  Restricted Mode may switch off its language checks; Junior says so. Trust the folder in VS Code for them.)
- **Reminders, alarms, timers:** "remind me in 20 minutes to call mum", "wake me at 6am on weekdays",
  "set a 10 minute timer". They survive restarts (missed ones are told to you when Junior starts). You get a
  Windows notification, a message in the panel, and Junior says it, even in the middle of a task. Alarms ring
  until you say or type "stop" (or press Esc); "snooze" (or "snooze for 5 minutes") pushes it back. Saying stop
  to an alarm never stops a task Junior is doing.
- **Battery, programs, Command Prompt:** warnings at 20% and 10% when unplugged and when it's full on the
  charger ("warn me at 30%" changes it). "What's slowing my laptop?" lists programs by CPU or memory; Junior can
  end a program (never Windows' core processes or itself).
- **Calendar:** Google Calendar (see Google Workspace below). The new Outlook app on this laptop has no way for
  other programs to read its calendar, so Outlook's calendar isn't connected.
- **Trading (analyst):** "Junior, analyse gold on MT5", "give me a full report on EURUSD H1", "which trading
  platforms do I have?". It opens its own chart in MetaTrader 5, looks at three timeframes, reads how that market
  is behaving now, looks up professional strategies that could fit in its playbook
  (`jarvis/knowledge/trading_playbook.md`), and picks, mixes or rejects them with its own reasoning. Code checks its
  prices against the real data, and it draws the result on the chart by hand. "How good were your analyses?" shows
  what price did after each one. Reports go to
  Documents\Trading\Reports. **Analysis and trading are separate:** placing, closing or changing orders is a
  different tool that is **off** (`config.yaml` > `trading: execution: off`). Only you can switch it on
  (`demo` = demo accounts only, `live` = real money too); Junior can't edit that file. When it's on, every
  order needs a stop-loss and asks you first, and an order only happens when you ask for that specific trade:
  there is no automatic trading. No analysis can promise profit.
- **Google Workspace:** Gmail (search, read, send, reply, drafts), Calendar, Drive, Docs, Sheets. One-time
  setup: say "Junior, connect Google" and it shows the steps (create a free OAuth client in your own Google
  Cloud project, publish it, then approve once in the browser). After that it stays connected.
- **Starts with Windows** and says hello; says "Welcome back" when you unlock after a couple of minutes.
- **Lock screen:** Windows doesn't let any app draw on the lock screen (it's a protected secure desktop), and
  listening while locked is off by default, because anyone near a locked laptop could give it commands.
- **Microphone and privacy:** each phrase spoken near the laptop is checked offline, on this laptop: a small
  speech model listens for "Junior" and a voiceprint model checks whether it's your voice (your voiceprint is
  `data/voiceprint.npz`; your face is `data/faces.npz`; neither leaves the laptop). Only phrases meant for
  Junior go to Groq's Whisper to be turned into text (whether a phrase is meant for it is judged on the laptop). Phrases aren't saved or logged. Other people's voices
  are ignored once it knows yours.
- **Voice:** a natural Microsoft neural voice (needs internet; reply text goes to Microsoft's speech service).
  Offline it uses the built-in Windows voice. Change it in `config.yaml` (`hud: voice`).
- **Turn off auto-start:** delete `AAT Junior` from the folder that opens with Win+R > `shell:startup`
  (or run `.\install_shortcuts.ps1 -Remove`).
- Problems? See `data/hud.log`.

### Things to ask
`start_jarvis.bat` starts Junior (or opens its panel if it's already running).

- `what's my battery health?` / `how much space is left on my drives?`
- `open spotify` / `close chrome`
- `find my CV in Downloads and summarise it` / `turn it into a clean PDF`
- `what's the latest news about AI?` (live web search)
- `go to bbc.com in your browser and read me the top headline` (its own browser window)
- `look at my screen: what does this error mean?`
- `remember that my sister's birthday is 3 March` / `what do you remember about me?`
- `how are you running?` (its brains, limits and notices)
- `make yourself a skill that tells me the weather for a city`

**Emergency stop:** press **Esc** while Junior is using the mouse and keyboard, or say "stop".

---

## 3. How the brains work

- **Failover:** brains are tried top to bottom (`config.yaml`). If the main brain is rate-limited, out of daily
  quota or down, it "rests" and the next brain answers. The moment its rest is over, the main brain takes back
  over. Switching is invisible (it's one mind; `data/hud.log` records which model answered), and a task
  started on one model continues on another. Each provider slot also has extra models, because free limits
  apply per model.
- **Why it used to get rate-limited:** every step of a task is one request, and each request used to send
  ~4,500 tokens (all tools + 40 old messages) while Groq's free tier allows 8,000 tokens a minute. Now each model
  gets a prompt its limits can take: tool sets are picked by what the request is about, small-limit models get
  shortened descriptions, and Junior can load another set mid-task when it needs one.
- **Quotas last longer (Dec 2026 fixes):**
  - A second model is asked "as well" only when the first takes about 2.5x its usual time, once, and never an
    OpenRouter model. A fixed 4 s used to throw away 60 answers in a day.
  - Junior reads each provider's own "requests left today / tokens left this minute" headers and rests a model
    *before* it fails.
  - It learns each model's real token count, so prompts are cut to fit Groq's 8,000-tokens-a-minute limit. A
    prompt that can't fit is never sent; before, 28 requests a day were refused as "too large".
  - OpenRouter's free tier is **50 requests a day for the whole account**, shared by NVIDIA, GLM, the helper and
    the Fish voice. When it says the day is used up, every OpenRouter model rests until OpenRouter's own reset time
    instead of each one wasting a request.
  - Models that are about equally good share the work by how much allowance each has left. A dropped Wi-Fi
    connection no longer puts every model on a multi-minute rest.
- **A real team (`jarvis/tools/subagents.py`):** for a big job Junior hands parts to subagents: researcher, analyst, coder,
  tester, writer, operator, organiser, critic, or a specialist it invents (and can save). Each has its own instructions,
  tools, memory and model; three work at once, and one can wait for another's report. Junior puts the results together.
- **Helpers:** when a page, file or listing comes back huge, a helper model (its own allowance)
  condenses it to what matters for your request before the main brain reads it. Code files are never condensed.
- **Speed:** look-ups that don't depend on each other run at the same time, your speech is turned into text while
  you finish the sentence, and speaking starts as soon as the first sentence is ready. Your words are turned into text by the most accurate Whisper model, told your folder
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
On free tiers that means a few dozen to a couple of hundred actions a day across all three brains. Battery,
time, volume, timers and opening apps don't count: they use no AI at all. **Junior only ever uses free models:** a
paid model is refused even if one is written in `config.yaml`, so it can't cost you anything.

---

## 4. Safety and privacy

- Every action gets a risk level (`jarvis/core/policy.py`): read, change (can be undone), destructive (can't be undone),
  external (sending, publishing, buying) and financial. Only the last three ask first (`config.yaml` > `policy: ask_for`).
  Windows, program folders, Junior's own code, `.env` and `config.yaml` are protected: Junior's tools refuse to change
  them. Any other kind of action can be switched to "ask first" in `config.yaml` > `safety`.
- Every task is recorded step by step in `data/tasks.db` (what was planned, every action and its result, with
  keys and passwords blanked out), so "continue" resumes after a restart and "stop" reports exactly what was
  finished, cut off midway, or never started.
- CAPTCHAs are handed to you, never solved or bypassed. Junior never types passwords, card numbers or one-time
  codes.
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
| **Self-aware** | No AI today is conscious. | Self-monitoring: it knows its brains, models, limits, tools, memory and deprecation warnings, and can report on itself ("how are you running?"). |
| **Improves itself** | Letting an AI rewrite its own core unsupervised is how it breaks itself. | It writes new skills (tools) for itself, which you review and approve. |
| The **smartest models, free** | The top models (Claude, GPT, Gemini Pro-class) cost money through their APIs. | The best free models available, auto-upgraded daily, with failover. |
| **Unlimited context** | Every model has a limit. | Gemini's ~1M-token window for big jobs, plus permanent local memory that's searched every time you talk. |
| **Train the models** to be as capable as Claude/Codex | The free hosted models can't be fine-tuned, and a laptop can't train a model of that class. | Junior learns the way top agents do: a short rulebook (`data/lessons.json`) built from your corrections and the rules you give it ("Junior, remember this rule: ..."), read before every request. |

### MetaTrader 5

Nothing needs installing in MT5: Junior uses its mouse and keyboard there, on charts of its own. Your charts and any
Expert Advisor on them are left alone. Prices are read (read-only) through MetaTrader's official Python package.

Say things like "XAUUSD, 30 minutes", "analyse this and give me a setup" or "clear your drawings". Placing trades is
off unless you switch it on yourself (`trading: execution` in config.yaml), and even then it asks first.

Junior can also work MT5 **by hand** with the `computer` tool:
- It opens the terminal, looks at the chart, and changes the timeframe from the Charts menu or the timeframe
  buttons.
- It zooms in on the screenshot to read candles and prices, and drags trend lines with the drawing tools.
- Every click and key press in a trading terminal is checked first. It refuses New Order, Buy/Sell, close or
  modify, One Click Trading, Algo Trading, Depth of Market, the Toolbox, the Standard toolbar, the chart's
  top-left corner (the one-click panel), a double-click in Market Watch, Expert Advisors in the Navigator, F9 and
  Ctrl+E. Drags on a chart are refused while positions or pending orders are open, or when that can't be checked.

### Junior uses your screen like a person

With the `computer` tool Junior *sees* the screen itself:
- The model that decides gets the screenshot, with a coordinate grid and numbered boxes on the front app's
  controls, menus and MT5's toolbars.
- It moves **its own orange pointer** to the target, then clicks, double-clicks, right-clicks, hovers, drags or
  scrolls, and types at a human pace. After every action it looks again to check.
- For a click, your real pointer jumps there and straight back to where you left it. If you are moving the mouse,
  Junior waits for you.
- While it's in control an orange border and a banner say "AAT Junior is using your computer - press Esc to stop".
  **Esc** stops it. The border and pointer never appear in Junior's own screenshots.
- It never types into password boxes.

### Scheduled tasks (cron)

"Every weekday at 8am, check the gold market and give me a report" or "in 2 hours, summarise my unread email":
Junior saves it (`data/schedule.db`, survives restarts) and at that time **does it** as if you had just asked.
List and cancel them like reminders. Alarms now ring with a real looping alarm sound (`hud.alarm_sound`) for up
to 3 minutes, saying what they're for every ~20 seconds, until you say "stop" or press Esc.

### Code tab and the coding engine

The **&lt;/&gt;** button in the chat panel opens Junior's coding workspace. It shows the project Junior is working
on, its files (click one to read it), and every file write, install and command with its output, live.

Junior's coding engine is **OpenCode** (open source, MIT; `npm install -g opencode-ai`):
- Junior shows you the plan first, then hands the build to OpenCode inside the project. OpenCode reads the
  codebase, writes and edits files, runs the tests and fixes until they pass, and every step appears live in
  the Code tab.
- Then Junior runs its own `code_check` before saying it works.
- It uses OpenCode's own free models (no key; their allowance is separate from Junior's brains), then Junior's
  Gemini or Groq keys.
- It can only edit inside the project folder. It may not push to git, delete folders recursively or touch
  Junior's settings.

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

**Agent upgrade, done (Dec 2026), phases 0-7:** 0 safety policy, task records and cancellable actions;
1 planner / executor / checker roles with questions and resume; 2 app control through UI Automation; 3
Playwright-grade browser with CAPTCHA hand-off; 4 speech detection (Silero VAD) with interrupt / wait / stop
reports; 5 professional coding (plan first, VS Code extension, code_check before done); 6 reminders, alarms,
timers, battery alerts, processes, cmd; 7 trading analyst (reports, discovery) with execution separated and off.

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
| `jarvis/` | The code: `brains.py` (failover), `model_watch.py` (deprecation watching), `agent.py` (thinking loop), `instant.py` (answers without a model), `memory.py`, `laptop.py`, `tools/` |
| `jarvis/hud/` | Junior on screen: `app.py` (dot, panel, tray, hotkey), `listen.py` ("Junior" trigger, recording), `speak.py` (voice), `web/` (dot and panel pages) |
| `jarvis/tools/power.py` | Sleep, lock, restart, shut down, Windows and app updates |
| `install_shortcuts.ps1` | Adds AAT Junior to Startup, the desktop and the Start menu (`-Remove` undoes it) |
| `skills/` | Skills Jarvis wrote for itself |
| `data/` | Memory database, audit log, notices, browser profile, captures (private) |
| `tests/test_offline.py` | Checks failover, tools and memory without needing any API key |
| `tests/test_*.py` | One suite per area: `agent_loop`, `files_docs`, `core` (safety, records), `orchestrator`, `desktop`, `web`, `voice`, `coding`, `productivity`, `trading` (never trades) |
| `tests/e2e/test_phase*_live.py` | Live checks against the running Junior (it does the work with its real models) |
| `vscode-junior/` | Junior's VS Code extension (`scripts\build_vsix.py --install` rebuilds and installs it) |
| `data/schedule.db` | Reminders, alarms, timers and battery-alert levels |
