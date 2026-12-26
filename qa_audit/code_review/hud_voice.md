# Interface, voice, camera and proactive behaviour: code review

Reviewed 26 December 2026, commit 1a893df, read-only. The running app, microphone, camera and mouse were not touched.

**Evidence labels**
- **CONFIRMED (trace)**: the code path was followed from start to end.
- **CONFIRMED (run)**: a pure function or regex was run, or counts were taken from `data/hud.log` and file names. No personal text is copied here.
- **POTENTIAL**: likely from the code, but needs a live test.

Nothing here proves that a feature works well live. This is a code review with log evidence.

## 1. Verdict

The voice and safety engineering is stronger than usual for a one-person product: own echo cancelling, voiceprint gating, hardened permission cards and several levels of fallback. It is not ready to sell, for four reasons:

1. What the app says about privacy does not match what it does (H2, H3, H8, H9, H10, H11).
2. The camera can come back on after a restart without a word (H1).
3. A lost microphone leaves a voice assistant deaf with no message (H6).
4. It is built around one person in one country, with no first-run set-up for anyone else (H12, H13).

## 2. Findings

### P1

**H1. Guard mode turns the camera back on after a restart without asking or saying so.** CONFIRMED (trace, and one "back on guard" line in the log)
- Where: `jarvis/hud/app.py:2620-2625`, `jarvis/tools/eyes.py:471-504`, `jarvis/guard.py:139-146`.
- `guard.json` keeps the end time (10 h by default, 12 h at most). At start-up, if more than 60 s are left, a thread calls `eyes.guard(..., again=True)`, which sets `live.enabled = True`. The returned explanation goes only to the log, cut to 80 characters. The camera also runs while the screen is locked (`eyes.py:487`).
- Failure: the owner starts guard mode, comes back, quits or reboots instead of saying "stop guarding", and opens the app again. The camera is on, and a touch or a second face sets off a full-volume siren.
- Fix: on start, show and speak "I was on guard until 23:00. Continue?" and wait for yes. Clear `guard.json` on an explicit quit. Resume silently only after the app's own watchdog restart.

**H2. Words read from the screen are written to disk, against the stated promise.** CONFIRMED (run)
- Where: `jarvis/initiative.py:290` logs `what[:200]`; the "stuck: <line>" key is saved in `data/initiative.json`. The promise ("never on the disk") is in `jarvis/observer.py`.
- Evidence: 9 of 9 "contribute" entries in `hud.log` were followed by screen text, and one "stuck" line is in `initiative.json`.
- Failure: a customer has a private document open, and a piece of it sits in a plain-text log that they may later send to support.
- Fix: log only the kind and length. Store a hash as the "seen" key. Clean existing files.

**H3. Screen reading is on by default, with no consent step and no sign that it is on.** CONFIRMED (trace)
- Where: `config.yaml` (`watch_screen: true`), `jarvis/observer.py`.
- Real frequency: a thumbnail every 4 s; text recognition at most every 14 s when the screen has changed and settled, otherwise 90 s or more. It pauses when the CPU is over 70 %, when busy, when locked, and after 150 s idle. Text is held in memory for 30 min or 60 items. Up to 2,400 characters can go to Groq, at most about every 12 min.
- "Stop watching my screen" works, clears the memory and is remembered.
- Fix: off until the user agrees at first run, plus a visible sign and a pause switch.

**H4. In live mode a song or a ringing alarm cannot be reliably stopped by voice.** CONFIRMED (trace and regex run). Full trace in section 3(a).

**H5. Screen filters miss most banks, health sites and mail outside Nigeria.** CONFIRMED (run)
- Where: `initiative.py` (`PRIVATE`), `character.py:34` (`MONEY`).
- Made-up window titles for Chase, Barclays, Monzo, Wells Fargo, Coinbase, NHS results and a payslip matched neither filter. GTBank and PayPal matched only `MONEY`.
- Failure: the observer reads such windows by OCR, and live mode includes them in pictures sent to Google. The filter fails open: an unknown title counts as harmless.
- Fix: also use the browser address and a much wider list; let the user choose apps to exclude or include; default to not sending when unsure.

**H6. If the microphone fails or is unplugged, listening ends silently until a restart.** CONFIRMED (trace), not seen in the log
- Where: `jarvis/hud/listen.py:356, 369-376, 411`; `jarvis/hud/app.py:631-632`.
- The input stream is opened once. If that fails, the listener thread returns for good. If the device disappears later, callbacks stop, the queue waits forever and `mic_ok` stays true, so the panel still says it is listening. "I can't reach the microphone" goes to `Hud.notice()`, which only writes to the log.
- Failure: a customer takes out a USB or Bluetooth headset and Junior is deaf with a normal-looking face.
- Fix: treat 3 s without audio as a failure, reopen with back-off on the default device, and show the message in the panel.

**H7. Before voice enrolment, any voice can give orders and approve a permission.** CONFIRMED (trace)
- Where: `listen.py:1079` (the check is skipped when not enrolled; enrolment needs three prints).
- Failure: a new customer has not enrolled. Somebody in the room, or a video, says "yes" while a permission card is open.
- Fix: no spoken approval until enrolled; clicks only.
- Related, POTENTIAL P2: there is no check for a recording of the owner's voice. `config.yaml` sets the threshold to 0.4 while the code default is 0.55; the comment there bases it on ten other people.

**H12. No first-run set-up.** CONFIRMED (trace)
- Where: `app.py:2630-2633`, `setup.bat`.
- The only onboarding is a card for AI keys, shown when no brain is usable. Nothing introduces or asks about the microphone, voice enrolment, screen reading, camera, cloud services, name, language or voice. `setup.bat` needs Python and tells the user to edit a `.env` file. Settings open as a raw `config.yaml`.
- Fix: a short set-up wizard with a separate yes/no for each sensor and cloud service, a microphone test, voice enrolment, and a real settings page.

**H13. Built for one Nigerian man.** CONFIRMED (trace)
- `jarvis/voice.py:172-174`: every cloud transcription is primed with "A Nigerian man talks to his assistant Junior…" plus Pidgin.
- `config.yaml`: `user_name` is the developer's name, `owner_title: sir`.
- Recognition is English only (`language="en"`, `.en` models). Voice practice includes Pidgin sentences (`practice.py`), song prompts fix a Nigerian accent and a male voice (`acemusic.py:547`), and one theme is named after Nigeria (`panel.css:24`).
- A search for locale words found 137 matches in 38 files. Many are harmless optional words in patterns, not defects.
- Fix: make name, title, accent, language and speech prompt part of a user profile, with neutral defaults.

### P2

**H8. The day log keeps window titles in plain text for 7 days.** CONFIRMED (run). `initiative.py` (`DayLog`) uses only `PRIVATE`, so titles from mail, WhatsApp and banks pass. Titles are also sent to helper models for remarks. Fix: reuse the chat and money filters, keep the app name only, encrypt.

**H9. A camera picture stays on disk although the tool says video is never saved.** CONFIRMED (file present). `eyes.py:749-750` writes `data/captures/camera_latest.jpg` after each look; guard mode writes `guard_latest.jpg`. Only the Caretaker sweeps them, after 14 days. Fix: do not write the picture, or delete it at once, and correct the text.

**H10. Folder names go to Groq with every recording.** CONFIRMED (trace). `voice.py:186-190` adds the user's name and the five most recent Desktop and Documents folder names as a spelling hint. Folder names can hold clients or illnesses. Fix: opt-in, or use local names only.

**H11. "Nothing leaves unless it starts with Junior" is not true.** CONFIRMED (trace). The docstring at `listen.py:3-7` promises this. Audio is also sent when the owner's phrase starts with a common command word (`listen.py:35-46`), and for any speech within `conversation_seconds` (180 s) of an answer. Fix: correct the text and shorten the window.

**H14. "Stop" does not clear work that is waiting.** CONFIRMED (trace). `Hud.stop()` (`app.py:1990-2010`) never empties `self.jobs`. `Agent.handle` also makes a new cancel event when it starts (`agent.py:904`), so a stop in the gap before that is lost. Failure: two jobs are queued, the user says stop, the second one runs. Fix: a stop counter checked by each job, and empty the queue.

**H15. Live mode is never told that it can hand over trading, drawing, songs or alarms.** CONFIRMED (trace). See section 3(b).

**H16. The live model's words are treated as the user's own request.** Trace CONFIRMED, exploit POTENTIAL. `live.py:714-719` submits the model's wording through `hud.submit(..., from_live=True)`. `request_of()` (`tools/__init__.py:311-317`) then returns it as "what the user asked for in their own words", and the policy decision uses it (`tools/__init__.py:381`), as do the browser, git, shell and coding tools. Failure: text on a web page steers the live model, and its hand-off then counts as the user's wish. Fix: pass the real transcript beside the task and let policy see only that.

**H17. Unsaved code is lost on quit or watchdog restart.** CONFIRMED (trace). `code.js` guards closing a tab (line 241) and switching project (line 121). `quit()` (`app.py:2425`), `restart()` (`app.py:568`) and the panel have no check for changed tabs, and no draft is kept. Fix: save drafts every few seconds and ask on quit.

**H18. Notice about Google comes after live mode has started, and only once.** CONFIRMED (trace). `live.py:116, 219-228`. It says that screen pictures and voice may be used by Google to improve its products. That needs a yes before the first picture.

**H19. Voice learning can claim success when it failed.** CONFIRMED (trace). `tools/senses.py:45-50`: with only one or two sentences heard it still says it will ignore others, but `enrolled` needs three. Together with H7, the user believes in a protection that is off.

**H20. Automatic changes to the laptop without asking.** CONFIRMED (trace). `caretaker.py` deletes files older than a week from `%TEMP%` every 12 h (document types are kept). `cooling.py` changes the Windows power plan at 85 °C and restores it later. Both are on by default. Fix: ask once, and show a log of what was done.

**H21. The camera is fixed to device 0.** CONFIRMED (trace). `eyes.py:106` uses `VideoCapture(0, CAP_DSHOW)`. There is no choice of camera, so a virtual camera or an external webcam gives the wrong picture. Fix: list devices and let the user choose.

**H22. No sign on the screen that the camera is on.** CONFIRMED for the files read. Only the laptop's own light shows it, and some webcams have none. The LIVE sign (`overlay.py`) covers live mode only. Fix: a camera sign with a Stop button.

**H23. The watchdog covers only the display.** CONFIRMED (trace). `_watch` (`app.py:2306-2324`) restarts when WebView2 is gone or a call hangs for 20 s. It does not notice a stuck worker or listener, nothing restarts the app if Python itself crashes, and there is no limit on restart loops.

**H24. Permission questions can be dropped.** Trace CONFIRMED, occurrence POTENTIAL. `_js` (`app.py:532-541`) drops events when its 300-place queue is full, and `request_permission` (`app.py:2128-2143`) uses the droppable path. The user sees nothing and the request is refused after 180 s. That is the safe direction, but confusing. Fix: use `emit_sure`.

**H25. Two voices can overlap, and an early "stop" can be lost.** POTENTIAL. `Speaker.say` clears its stop flag at the start (`speak.py:151`), and `_announce` (`app.py:1871`) speaks without the shared lock.

**H26. Voice, face and practice recordings are stored unencrypted.** CONFIRMED (trace). `voiceprint.npz`, `faces.npz` and `data/practice/*.wav`. Biometric data has special legal status in many countries. Fix: Windows DPAPI, and a "forget me" button.

**H27. Song services depend on one person's web accounts.** CONFIRMED (trace), legal side needs a lawyer. `acemusic.py` fills in the ACE Music website in a hidden window with the owner's sign-in and plays songs from a hidden page. The free allowance is about two songs a day by connection; Hugging Face allows about two minutes a day without a token. It can break with any page change and may not suit a sold product. Whether their terms allow it was not checked.

### P3

- **H28. Answers are not announced to screen readers.** CONFIRMED. `#thread` has no `aria-live`. The panel's grips and chat divider work by mouse only.
- **H29. Faint text in the light theme is slightly too weak.** CONFIRMED (calculated). `--faint` gives 4.31:1 on the background and 4.0:1 on sunk areas; 4.5:1 is needed for small text. Other checked pairs pass: light 4.99 to 15.94, dark 5.8 to 18.16.
- **H30. The code view cannot delete, rename or move files, or make a folder by itself.** CONFIRMED.
- **H31. The preview blocks site storage.** Trace CONFIRMED, effect POTENTIAL. The iframe has no `allow-same-origin` (`code.js:511`): safe, but sites using localStorage or cookies may fail there. The button for Junior's browser is the way round; say so.
- **H32. "Quiet hours" silence speech only in some displays.** CONFIRMED (trace). Otherwise a remark can be spoken at night.
- **H33. Long watch says at most 12 looks; the code allows 40.** CONFIRMED. `eyes.py:434`.
- **H34. Only the main monitor is supported** by the overlay, home screen and screen picture. CONFIRMED (trace).
- **H35. A headset connected later may not be used for speech**, because the device list is read at start. POTENTIAL.
- **H36. `look_at_screen` does not hide private windows**, unlike live mode. CONFIRMED (trace), `tools/screen.py`. Arguably P2 for customers.

## 3. The three questions from today's live session

### (a) Song and alarm in live mode

What live mode can do is limited to act, read, show, look, watch, junior, see_chats, set_speed, end_live and not_for_me. There is no tool to stop a sound, and its instructions never mention a playing song or an alarm. So it tried the Clock app, which `open_app` refuses with advice to use `reminder`, a tool live mode does not have.

The local shortcut does not help either:

| Said | Normal stop | Normal wait | Alarm off | Live `HALT` |
|---|---|---|---|---|
| "stop" | yes | no | - | yes |
| "stop the song" / "stop the music" | no | - | - | yes |
| "pause the song" | no | no | no | no |
| "pause the alarm" | no | no | no | no |
| "stop the alarm" | - | - | yes | yes |
| "silence the alarm" / "off the alarm" | - | - | yes | no |
| "stop the ringing alarm" | - | - | no | yes |

(CONFIRMED by running the patterns; "-" = not recorded.)

- "Pause" is missing from `HALT` (`live.py:58`).
- Even when `HALT` matches, `_hush()` stops the speaker only when `not hud.replying` (`live.py:285`). A song runs with `replying = True` (`app.py:1722-1728`), so it plays on.
- `halt()` (`live.py:265`) never calls `silence_alarm()`.
- While a song plays, the ears can be switched from barge-in back to live, which removes the route that would have worked.

What works today: Esc, the Stop button, or typing "stop" or "stop the alarm".

**Fix (small):** one local function that silences the alarm, stops the speaker whatever `replying` says, and stops song making. Call it from the live shortcut and offer it as a live tool `stop_sound`. Add pause, quiet, silence and off to the three patterns.

### (b) Drawing a trading setup

Live mode **can** hand it over: `junior` → `hud.submit` → the full agent, whose `market` tool has the action `setup` that analyses and draws on the MT5 chart. Nothing tells the model so. The description (`live.py:96`) lists "files, documents, research, code, reminders, mail, memory, long jobs", and the instructions add "never place, change or close a trade". Working by hand is refused by the trading guards, and the text that would point to the `market` tool does not reach the model. The log shows 33 `act` calls and 0 `junior` hand-offs in three live sessions.

**Fix:** add "chart analysis and drawing in MT5 or TradingView, songs, alarms" to the tool description and instructions. Let each trading refusal end with "hand this to junior". Keep the ban on trades.

### (c) Camera at start-up

**Yes.** See H1. It happened at least once according to the log.

## 4. How it works

**Interface.** pywebview on WebView2, with two frameless windows (figure and panel) and an optional home screen; tray icon; Ctrl+Alt+J. Python sends events through one queue and one thread; JavaScript calls back through a bridge. One worker thread does jobs in order, with about 15 helper threads around it. No long blocking work was found on the window thread.

**What stop, wait and corrections cancel.**

| Layer | What happens |
|---|---|
| Speech | stops at once |
| Model request | abandoned, not aborted: the answer is ignored |
| Running tool | waiting ends at once; its thread may finish in the background |
| Queued jobs | not cancelled (H14) |
| Wait / resume | holds at the next safe point; a running command keeps running |
| Correction | cancels, then starts a new job with the earlier context |

**Speech to text.** The microphone is always on when listening is on. Silero VAD, then a local faster-whisper check for the name "Junior", then Groq `whisper-large-v3` with the turbo model as second opinion (the same audio twice), with local Whisper as fallback.

**Text to speech.** Fish Audio (with a key) → Microsoft edge-tts → Supertonic 3 → Piper → Windows voice. The first two send reply text to the cloud.

**Live mode.** Gemini Live by websocket, starting only after the voiceprint matches. One screenshot at the start of a phrase and after its own steps, not a constant film. Private windows are painted over, by title (H5). It dozes at 100 s, resumes with a handle, gives up after four failed reconnects and ends after 10 quiet minutes or on lock.

**Camera.** Off by default, apart from H1. A look records about 2 s plus a still; watch and guard run at 4 frames a second. Successive frames go to a video model, or a numbered frame grid if none is free. Retries after 10 s (read failure) or 30 s (open failure).

**Proactive remarks.** At most 36 a day, 7 min apart by config, 90 s if urgent. Never while the user types, is on a call, presents or is in full screen. It only looks things up. Good restraint.

**Figure.** The panel states idle, listening, thinking, speaking, asking and error follow real events, except after a microphone loss (H6). Moods come from real events and stored state.

**Songs.** ACE Music → Hugging Face models → Junior's own synthesis, which pitches a speaking voice. So there is native singing, but it is processed speech, not a singing model. Quality was not judged.

**Code view.** Present: file tree, new file, tabs, editing, syntax colours, bracket matching, find and replace, save with conflict check, search in files, git changes and diff, commit, problems for Python/JS/JSON, terminal, local preview, VS Code button. Missing: H30, autocomplete, an interactive terminal (no input to a running command) and drafts (H17). The engine cannot be chosen: OpenCode is a tool the agent picks itself, and it appears only as the title of a step.

## 5. Genuine strengths

- Own echo canceller with ducking and barge-in (19 barge-ins in the log).
- In live mode nothing is sent before the voiceprint matches.
- Permission cards never take keyboard focus, ignore clicks in the first 0.8 s and accept only real clicks; the control socket cannot say yes.
- Saves are atomic, notice changes made on disk, and keep encoding and line endings.
- Strict content policy, and all outside text is inserted as text, not HTML.
- Speech works offline in both directions, with unclear phrases asked again instead of acted on.
- The code view is well usable by keyboard and has reduced-motion support.
- Quit restores the taskbar and power plan and closes the browser.

## 6. Order of repair

1. H1, H2, H6, H7 and H4 (small changes, large effect).
2. H3, H5, H8 to H11, H18 and H22: make privacy true, visible and chosen.
3. H12 and H13: set-up wizard and user profile.
4. H14, H16, H17 and H23.
5. The rest.

## 7. Coverage

**Read fully or nearly so:** hud/app.py, listen.py, speak.py, voiceid.py, workbench.py, homescreen.py, web/panel.js, panel.html, code.js; live.py, live_hands.py, initiative.py, observer.py, screen_context.py, voice.py, guard.py, caretaker.py, cooling.py; tools/eyes.py, senses.py, screen.py.

**Read in part (top of file or searches only):** hud/echo.py, vad.py, naija.py, mouth.py, fish.py, supertonic.py, practice.py, overlay.py, studio.py, acemusic.py, web/editor.js, panel.css; character.py, mind.py, reader.py, songs.py, runtime.py, brains.py.

**Not reached:** hud/spirit.py, body.py, singer.py, vocal.py, pixel.py, dances.py, piper.py, offline_voice.py, winutil.py, forme.py, guests.py, butler.py, blueprint.py, caption.py, tone.py; web/home.js, dot.js, cosmos.js, highlight.js, markdown.js, blueprint.html and the other style sheets. Leaks in the figure's drawing code and its CPU use are therefore unassessed.

**Needs a live test:** H16, H24, H25, H31, H35, voice accuracy, a real microphone unplug (H6), long-run memory use, screen reader use.
