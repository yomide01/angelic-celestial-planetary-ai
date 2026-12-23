# AAT Junior: architectural audit and transformation plan

> **Historical document:** this is the audit the December 2026 rebuild started from. Files and tools it names
> (`main.py`, `tasks.py`, `mouse_keyboard`, `list_open_apps`, `screen_marks`...) have since been replaced; see README.md.

**Date:** 21 Dec 2026.

**Scope:** all 50 source files (about 8,800 lines) in `jarvis/`, plus `config.yaml`, `requirements.txt` and the
runtime data in `data/`.

**Method:** I read the source and ran probes against the live install: the installed packages, the tool-call
audit log (485 calls), the HUD log (brain failures) and the memory database. Every finding below cites the code
or a measurement. Nothing is credited because a button or a prompt line exists.

---

## 1. Verdict

Junior is a **single-loop, text-history chatbot with a large tool belt**. Several of the tools are genuinely good:
- the WebView2 browser driven through the DevTools protocol;
- file, app, power and settings control;
- MT5 market data;
- the HUD and voice ID.

Three structural problems hold everything back.

1. **No orchestration layer.**
   - `Agent.handle()` (`jarvis/agent.py:231-332`) is one ReAct loop: ask a model, run whatever tools it names,
     repeat.
   - There is no plan, no task state, no verification step and no clarification step.
   - Conversation memory stores only the final text (`memory.db`: 128 user and 115 assistant rows, zero action
     rows). The agent cannot tell what it did, what failed or what was abandoned.
2. **The model layer is chosen by availability, not capability.**
   - `BrainRouter._next()` (`jarvis/brains.py:279-285`) picks the first *ready* brain. The only capability it
     checks is a `vision` flag.
   - The free tiers it relies on failed **249 times today**: 95 rate limits, 49 server errors, 47 daily-quota
     errors, 8 bad requests, 8 slow and 2 too-large (from `data/hud.log`).
   - The brains that are left are small free models. They pick the wrong tool and improvise: today one clicked
     around the real-money MT5 window by guessing coordinates.
   - **No amount of architecture fully compensates for this.** See the decision in section 7.
3. **Tools are blocking, uncancellable and unclassified.**
   - `run_tool()` (`jarvis/tools/__init__.py:110-139`) calls the function directly on the agent thread, with no
     timeout and no cancellation token. "Stop" only takes effect *between* tool calls.
   - Every approval switch in `config.yaml` is off except live trades. Tools have no risk level, so "delete a
     folder", "send an email" and "list files" are treated the same.

Some of what was built in earlier rounds sits on top of these problems rather than fixing them: the router
tweaks, the follow-up regexes, the MT5 bridge and the Code tab. That is why it feels disconnected.

---

## 2. Current architecture (as is)

```
 pythonw -m jarvis.hud
 ├─ HUD (hud/app.py, 1,230 lines): pywebview dot + panel, tray, hotkey, socket 47391, job queue, quick regex commands
 │   ├─ Listener (hud/listen.py): mic -> energy-threshold segmenting -> Groq Whisper / faster-whisper -> voice-ID gate
 │   └─ Speaker (hud/speak.py): edge-tts -> sounddevice, stop() flag
 ├─ Agent (agent.py): system prompt (+memory, lessons, screen title, group guides) -> ReAct loop, max 30 steps x rounds
 │   └─ BrainRouter (brains.py): 14 free models, hedging, rests, failover; vision() for images
 ├─ Tools (tools/*.py, 40 tools): direct Python functions, regex-selected "groups" to save tokens
 ├─ Browser (browser_pane.py): WinForms + WebView2 + CDP, docked in the panel
 ├─ ScreenContext (screen_context.py): foreground window title, once a second
 └─ Stores: memory.db (messages, facts), tasks.json (notebook), lessons.json, audit.log, brain_rests.json
```

---

## 3. Capability audit

**Status key:**
- ✅ **works:** verified live.
- 🟡 **partial:** works for simple cases; structural gaps.
- 🟠 **fragile:** works by luck or heuristics.
- ❌ **missing.**
- 🧱 **placeholder:** exists but doesn't really do the job.

### 3.1 Orchestration and intelligence

**Intent understanding:** 🟠
- Evidence: regex tool "groups" (`tools/__init__.py:64-80`) decide which tools the model even sees.
- Gap / blocker: a request without a keyword gets no trading or coding tools; follow-ups depend on regex luck.
- Keep / replace: **replace** with an intent and plan step done by a capable model.

**Clarifying questions:** ❌
- Evidence: only a prompt line ("only ask if it's really unclear"). There is no ask-the-user tool that waits for
  an answer mid-task.
- Gap / blocker: the agent cannot pause, ask, and resume.
- Keep / replace: **add** an `ask_user` tool and a waiting state.

**Planning and task decomposition:** 🧱
- Evidence: `tasks.py` notebook (goal, plan, notes) that the model may choose to call.
- Gap / blocker: nothing enforces or checks the plan; there are no sub-tasks.
- Keep / replace: **replace** with an orchestrator-owned plan.

**Observe, recover, re-plan:** 🟡
- Evidence: the model sees tool output and can retry.
- Gap / blocker: no error taxonomy, no retry policy, no plan revision.
- Keep / replace: **rebuild** inside the orchestrator.

**Verification of completion:** ❌
- Evidence: a prompt line ("never claim something worked unless a tool confirmed it").
- Gap / blocker: no verifier step. Today the "change to M30" task reported nothing and left the chart on H1.
- Keep / replace: **add** a verifier role and per-tool post-conditions.

**Persistent task state:** 🟡
- Evidence: `tasks.json` plus `steps` held in memory for one request.
- Gap / blocker: a restart loses everything except the free-text notebook; actions aren't stored.
- Keep / replace: **replace** with a SQLite task / step / action store.

**Memory:** 🟠
- Evidence:
  - `memory.py`: messages plus FTS5 facts.
  - **0 real facts saved.** The 28 `remember` calls are all from the test suite.
  - `lessons.json` has 1 rule.
- Gap / blocker: no record of actions or outcomes; facts rely on the model choosing to call `remember`.
- Keep / replace: **keep** the stores; **add** episodic action memory and automatic extraction.

**Model selection:** 🟠
- Evidence: availability-ordered failover (`brains.py`); a hedge after 4 s.
- Gap / blocker: no role routing (planner, coder, vision, verifier); free-quota exhaustion is routine.
- Keep / replace: **keep** the failover mechanics; **add** a capability registry and role routing (section 5.2).

**Specialist agents:** 🧱
- Evidence: `delegate` (`tools/helpers.py`) sends small read-only jobs to lighter models.
- Gap / blocker: no planner, coder, vision or verifier specialists with their own prompts and tools.
- Keep / replace: **build**.

### 3.2 Computer use (Windows desktop)

**Screenshot plus vision:** 🟡
- Evidence: `look_at_screen` grabs `monitors[1]` only (`tools/screen.py:11-25`) and asks a vision model for
  coordinates.
- Gap / blocker: only the primary monitor; coordinates are guessed by small vision models (3 of 11 calls failed);
  no marked overlay; no re-check after acting.
- Keep / replace: **improve** with set-of-marks screenshots and an action-then-observe step.

**UI Automation / accessibility tree:** ❌
- Evidence: no `uiautomation`, `pywinauto` or IUIAutomation anywhere (grep).
- Gap / blocker: the agent cannot read a button's name, a field's value or a menu's items. It clicks pixels.
- Keep / replace: **add**. This is the biggest computer-use gain.

**Mouse and keyboard:** 🟡
- Evidence: `mouse_keyboard` via pyautogui; a trading-window guard was added today.
- Gap / blocker: blind actions with no verification; no drag; no per-window targeting.
- Keep / replace: **keep** as the low-level layer under UIA.

**Window and app discovery:** 🟡
- Evidence: `list_open_apps`, `open_app` (Start-menu AppIDs, `apps.py:26-55`), `close_app`; `ScreenContext`
  reads the foreground title.
- Gap / blocker: no focus / switch / move / resize / minimise tool; ScreenContext sees titles only.
- Keep / replace: **extend** with a window-manager tool built on UIA.

### 3.3 Browser

**Engine:** 🟡
- Evidence: WinForms WebView2 driven through raw CDP (`browser_pane.py`, 1,038 lines), docked in the panel. It
  has real mouse and keyboard events, frames, a cookie autopilot and downloads.
- Gap / blocker: a hand-built automation layer: 10 of 110 browser calls failed. There are no auto-wait or
  actionability checks, and no robust locators.
- Keep / replace: **keep the window; drive it with Playwright** over CDP (section 5.4).

**DOM / accessibility reading:** 🟡
- Evidence: `read()` is innerText, capped at 6,000 characters (`browser_pane.py:713`); `_find()` is a text and
  role heuristic.
- Gap / blocker: no accessibility snapshot; long pages are truncated.
- Keep / replace: **replace** with Playwright `aria_snapshot` / locators plus chunked full-page reading.

**Tabs:** ❌
- Evidence: `NewWindowRequested` forces pop-ups into the same window (`browser_pane.py:476`).
- Gap / blocker: there is only one tab.
- Keep / replace: **add** with Playwright contexts and pages.

**Uploads:** ❌
- Evidence: no file-chooser handling.
- Keep / replace: **add** with Playwright `set_input_files`.

**Downloads:** ✅
- Evidence: `DownloadStarting` saves to `Downloads\Junior`.
- Keep / replace: **keep**.

**Load, error and change detection:** 🟡
- Evidence: `wait_loaded`, `watch`.
- Gap / blocker: no network-idle or response-status checks.
- Keep / replace: **replace** with Playwright waits.

**CAPTCHA:** ✅ (policy)
- Evidence: never solved.
- Keep / replace: **add** an explicit "hand to the user" state.

### 3.4 Coding

**Workspace:** ✅
- Evidence: `code_project` creates projects with a venv / npm and git; `code_run` runs commands in the project
  environment. Verified: 4 of 4 tests pass.
- Keep / replace: **keep**.

**IDE:** 🧱
- Evidence: the Code tab (today) shows a file list, read-only text and tool output.
- Gap / blocker: no editor, terminal, git UI, debugger, problems view, highlighting or language server.
- Keep / replace: **replace** with VS Code integration (section 5.5). Keep the tab as an activity feed.

**Terminals:** 🟡
- Evidence: one-shot PowerShell (`run_powershell`, `code_run`).
- Gap / blocker: no persistent or interactive sessions; no CMD; no long-running process management.
- Keep / replace: **add** a terminal service.

**Edit, compile, test, fix loop:** 🟡
- Evidence: works when the model chooses to do it.
- Gap / blocker: nothing requires the tests to pass before "done"; there are no diffs.
- Keep / replace: **enforce** through the coder and verifier roles.

**Diagnostics, git, diffs:** ❌
- Keep / replace: **add**: VS Code diagnostics, git tool, diff view.

### 3.5 Voice

**Speech in:** 🟡
- Evidence:
  - Segmenting uses an energy threshold (`rms > noise*3.2`, `hud/listen.py:361`).
  - Groq Whisper, with a faster-whisper fallback.
  - Voice ID uses sherpa-onnx.
- Gap / blocker: no neural VAD; noise and music trigger it; speech start is detected late.
- Keep / replace: **upgrade** to Silero VAD, which already ships with sherpa-onnx (no new package).

**Interrupting while Junior speaks (barge-in):** ❌
- Evidence: `wake_allowed()` returns False while speaking (`hud/app.py`); the mic is paused during speech.
- Gap / blocker: you cannot talk over Junior. It must finish or be stopped with Esc or the panel.
- Keep / replace: **build**: listen during speech, gated by voice ID, and stop audio the moment speech starts.

**Interrupting while Junior works:** 🟡
- Evidence: added today: the corrections regex, `_superseded`, `STOP_NOW`.
- Gap / blocker: regex-based; tools can't be interrupted mid-call; history doesn't mark the abandoned task.
- Keep / replace: **rebuild** on cancellation tokens and task states.

**Speech out:** ✅
- Evidence: edge-tts; `stop()` works.
- Keep / replace: **keep**.

### 3.6 Windows productivity

**Apps, files, power, settings:** ✅
- Evidence: verified today: volume, brightness, Settings pages, file search, battery, `power`.
- Keep / replace: **keep**; add verification read-backs (`pc_settings` already does).

**Reminders and alarms:** ❌
- Evidence: none (grep finds no `remind` / `alarm` / scheduler).
- Keep / replace: **add** a persistent scheduler.

**Low-battery alert:** ❌
- Evidence: battery is only read on request (`laptop.py:102`).
- Keep / replace: **add** a monitor plus a notification.

**Windows notifications:** ❌
- Evidence: the HUD has only its own toast inside the panel.
- Keep / replace: **add** native toasts.

**Calendar:** 🧱
- Evidence: the `google` tool exists, but **no OAuth token** (`data/google_token.json` is absent).
- Gap / blocker: never connected.
- Keep / replace: **finish** setup with you, or use Outlook.

**CMD:** ❌
- Evidence: PowerShell only.
- Keep / replace: **add** through the terminal service.

**Processes:** 🟡
- Evidence: `laptop_info`; `close_app`; `run_powershell`.
- Gap / blocker: no process list or kill tool with safety rules.
- Keep / replace: **add**.

### 3.7 Trading

**Market data:** ✅
- Evidence: the MetaTrader5 Python API: account, quotes, rates (`tools/trading.py`).
- Keep / replace: **keep**.

**Analysis:** 🟡
- Evidence: `strategy.py`: market type on 3 timeframes → strategy → plan (24 of 24 live plans consistent).
- Gap / blocker: rule-based only; no visual chart reading; no report.
- Keep / replace: **keep** as the quantitative core; add visual and AI layers.

**Platform discovery:** ❌
- Evidence: hard-wired to `terminal64.exe` and TradingView.
- Keep / replace: **add**.

**Chart control and annotation:** 🧱
- Evidence: the `JuniorBridge` EA, which needs a manual drag (`mt5_bridge.py`). Not yet attached, so untested.
- Keep / replace: **keep** as an optional drawing adapter; it is not the "intelligence".

**Visual inspection:** 🟠
- Evidence: `chart_picture` needs the bridge; `look_at_screen` guesses.
- Keep / replace: **add** window capture of the terminal and TradingView.

**Analysis kept apart from execution:** 🟡
- Evidence: orders exist in the same `market` tool; they ask first on real accounts.
- Keep / replace: **split** into an analyst tool and a separately gated execution tool, off by default.

### 3.8 Security and reliability

**Approvals:** 🟠
- Evidence: all `ask_before_*` switches are false except trades (`config.yaml`, safety section).
- Gap / blocker: no risk tiers; an install, a delete or an email all run unasked.
- Keep / replace: **replace** with a policy engine (section 5.7).

**Secrets in logs:** ❌
- Evidence: `ToolContext.audit()` writes raw args. All 32 `write_file` entries in `data/audit.log` hold the full
  file content. Today a spoken password reached `hud.log` and `memory.db`.
- Keep / replace: **fix**: redaction plus a secret detector.

**Self-protection:** ✅
- Evidence: `kills_junior()` and `close_app` guards; the trading-window click guard.
- Keep / replace: **keep**.

**Cancellation:** 🟠
- Evidence: an `Event` checked between steps.
- Keep / replace: **rebuild**: tokens passed into tools, plus timeouts.

**Tests:** 🟠
- Evidence: `tests/test_offline.py` (25 checks) **writes to the real `data/`** (it produced the 28 `remember`
  entries).
- Keep / replace: **isolate**; add a scripted end-to-end suite.

---

## 4. What is retained

- The HUD (orb, panel, tray, socket).
- Voice ID and face ID.
- edge-tts.
- The brain failover mechanics.
- Memory and FTS.
- File, app, power and settings tools.
- The WebView2 browser *window* (docking, downloads, profile).
- Coding projects and venvs.
- MT5 data and `strategy.py`.
- The self-protection guards.
- The lessons file.

Everything below wraps or replaces the weak layers around these. It is not a rewrite.

---

## 5. Target architecture

```
                         ┌─────────────────────────── HUD / Voice ───────────────────────────┐
  you ── speech/text ──▶ │ VAD + barge-in ─▶ intent events (request / stop / wait / change)  │
                         └───────────────────────────────┬───────────────────────────────────┘
                                                         ▼
 ┌────────────────────────────────────── ORCHESTRATOR (jarvis/core/) ──────────────────────────────────────┐
 │ TaskManager: task -> plan(steps) -> actions; states: planned/running/waiting_user/done/failed/cancelled   │
 │ Loop per step:  decide (role model) ─▶ policy check ─▶ execute (cancellable, timeout) ─▶ observe ─▶ verify │
 │ Re-plan on failure / user change.  ask_user pauses the task.  Everything persisted (SQLite tasks.db).     │
 │ Roles: planner · executor · coder · vision · researcher · verifier  ──▶ ModelRegistry (capability routing) │
 └───────────────┬───────────────┬────────────────┬───────────────┬───────────────┬────────────────────────┘
                 ▼               ▼                ▼               ▼               ▼
            Desktop env     Browser env      Coding env     Productivity     Trading analyst
           UIA tree +      Playwright over   VS Code ext +   scheduler,      platform discovery,
           screenshots +   CDP into Junior's workspace svc,  toasts, battery, MT5 data + window
           set-of-marks,   WebView2 (tabs,   terminals,      calendar,       capture + vision,
           pyautogui       upload, a11y)     git, tests      processes, CMD  strategy.py, reports
                 └───────────────── Policy engine · redaction · audit · cancellation ─────────────────┘
```

### 5.1 Orchestrator (new `jarvis/core/`)

- **`tasks_db.py`.**
  - SQLite tables: `tasks`, `steps`, `actions`.
  - Each action records its tool, redacted arguments, result, status (`ok` / `error` / `cancelled` / `abandoned`)
    and a verification result.
  - Replaces `tasks.json`; that data is migrated.
- **`orchestrator.py`.**
  - Takes over from `Agent.handle()`.
  1. Intake: classify the request as chat, quick action or multi-step task. It may call `ask_user`.
  2. Plan: multi-step tasks get explicit steps with a "done when …" check each.
  3. Per step, an executor loop.
  4. A verifier pass before reporting.
  5. The final report lists done, skipped and failed items.
  - Quick actions skip planning, so "volume up" stays fast.
- **Cancellation.**
  - A `CancelToken` is passed to every tool.
  - Tools run in a worker thread with a timeout.
  - Long tools check the token (browser waits, shell, downloads, installs). Shell commands are killed through
    their process.
- **History.**
  - Conversation memory gets action summaries, e.g. `[done] opened MT5`, `[cancelled] typing into TradingView`.
  - This lets the model tell completed actions from abandoned ones.

### 5.2 Model registry and roles (`jarvis/core/models.py`)

- Each model gets a profile: tool-calling reliability, vision, context, speed, daily and per-minute quota.
- Profiles are measured by a small benchmark script, not assumed.
- Roles map to ranked models:
  - **planner / verifier:** the strongest reasoning model available.
  - **executor:** a reliable tool-caller.
  - **vision:** the best image model.
  - **coder:** the best coding model.
  - **helper:** cheap and fast.
- Router mechanics (hedging, rests, failover) are kept; they now work per role.

### 5.3 Desktop computer use (`jarvis/env/desktop.py`)

- **UI Automation** through the `uiautomation` package. It lists windows and walks a window's control tree:
  name, type, value, enabled, bounding box.
- It acts on controls by name: invoke, set value, select, expand, scroll, toggle.
- **Set-of-marks screenshot:** a capture of one window or monitor (`mss`, or `PrintWindow` for background windows),
  numbered boxes drawn from the UIA tree, and the vision model answering with mark numbers instead of guessed
  pixels.
- Every action is followed by an observation (tree diff and/or screenshot) and a check that the expected change
  happened. On failure: re-locate, try a different strategy, then escalate to the user.
- Window manager: focus, switch, minimise / maximise, move, resize, close (guards kept).
- Multi-monitor aware. Trading apps stay read-only for the desktop layer.

### 5.4 Browser (`jarvis/env/browser.py`)

- **Recommended:** keep Junior's docked WebView2 window and start it with
  `--remote-debugging-port=<random local port>`. Then attach **Playwright** with `chromium.connect_over_cdp()`;
  Playwright documents WebView2 support for this.
- That gives:
  - Playwright locators with auto-wait;
  - `aria_snapshot` / accessibility trees;
  - tabs (pages);
  - `set_input_files` uploads and download events;
  - drag and drop;
  - network and response checks;
  - screenshots;
  - full-page chunked reading.
- The current CDP code is kept only for the glowing pointer and the cookie and ad autopilot. It is ported as page
  scripts.
- Fallback if CDP attach proves unstable: a Playwright-launched Edge window outside the panel.
- CAPTCHAs and logins put the task in `waiting_user` with a notice; Junior never types passwords.

### 5.5 Coding environment

- **Recommendation: integrate real VS Code** (installed at `code.cmd`). Do not build a Monaco IDE. A
  Monaco-based IDE with a debugger, language servers, git and terminals is months of work and would still be worse
  than VS Code.
- **Junior VS Code extension** (`vscode-junior/`, TypeScript). Junior talks to it over a local socket, and it
  exposes:
  - open / reveal files;
  - apply edits with a **diff preview**;
  - read **diagnostics** (the Problems view and language servers);
  - run **tasks / tests**;
  - start and control **debug sessions** (breakpoints, stack, variables);
  - drive **integrated terminals** (PowerShell and CMD);
  - **git** status / diff / commit through the built-in git extension.
- **Workspace service** (`jarvis/env/workspace.py`) for headless work: persistent terminals, run / test / build,
  parse errors. It also runs when VS Code is closed.
- **Code tab in the panel:** becomes the live activity feed (plan, files created and changed with diffs,
  commands, test results), with "Open in VS Code" links.
- **"Done" rule for the coder:** build passes, tests pass, diagnostics are clean or explained.

### 5.6 Voice (`jarvis/hud/listen.py`, `speak.py`)

- Silero VAD through `sherpa_onnx.VoiceActivityDetector` (model file only, about 2 MB).
- While Junior speaks the mic stays live.
  - When speech starts **and** voice ID matches you: stop audio within about 150 ms, then transcribe.
  - Junior's own voice is rejected by voice ID and an energy margin over the playback level.
- Interrupt classes:
  - **STOP / CANCEL:** cancel the task.
  - **WAIT / HOLD ON:** pause; the task goes to waiting.
  - **CHANGE THAT / ACTUALLY …:** redirect; the current step is cancelled and the planner revises.
- Each class maps to a task-state transition and is recorded in history.

### 5.7 Productivity (`jarvis/env/productivity.py`)

- **Scheduler:** persistent reminders, alarms and recurring jobs (SQLite plus a thread); they survive restarts.
- **Native Windows toasts** (`windows-toasts`), with actions such as "Snooze".
- **Battery monitor:** alerts at 20% and 10% on battery (configurable).
- **Calendar:**
  - Google Calendar once you complete the OAuth setup (needs your client file); or
  - Outlook through COM, if you use Outlook desktop.
  - Windows' own Calendar app has no public API.
- **Processes:** list, inspect, end process (Junior and system processes protected).
- **CMD** alongside PowerShell, through the terminal service.
- Verification read-backs for every setting change.

### 5.8 Trading analyst (`jarvis/env/trading/`)

- **Discovery:** installed MT5 / MT4 terminals (with account type), TradingView desktop, browser platforms. It
  asks which platform to use when more than one fits.
- **Data:** MT5 API rates and ticks when MT5 is available; otherwise read visually from the platform.
- **Visual:** window capture of the chart, then the vision role reads structure and patterns; cross-checked
  against `strategy.py` numbers.
- **Method selection:** market type → method (existing logic, extended); the report explains why the method was
  chosen.
- **Annotation:**
  - MT5 through the JuniorBridge EA, kept as an optional adapter;
  - TradingView through browser drawing tools (Playwright);
  - otherwise an annotated chart image in the report.
  - Each annotation is checked with a screenshot afterwards.
- **Report:** a saved Markdown/HTML report with charts, levels, plan, risk and invalidation.
- **Execution:** a separate `trade_execute` tool, **disabled in config by default**, enabled only by you. When on,
  every order asks first.

### 5.9 Security (`jarvis/core/policy.py`)

**Risk tier per tool and per action:**

| Tier | Examples | Default |
|---|---|---|
| read | list files, read page, screenshot | never asks |
| change | open app, type, settings, write file in workspace | doesn't ask |
| destructive | delete, overwrite outside workspace, kill process, uninstall | asks |
| external | send email / message, publish, submit form, install a package or app | asks |
| financial | orders, payments | always asks; trading off by default |

**Other safeguards:**
- Filesystem scopes: free inside the workspace and `Documents`; system folders read-only.
- Shell commands classified by the same rules.
- Redaction of secrets (keys, passwords, card numbers, tokens) before anything is logged or sent to a model.
- Credential fields are never typed.

---

## 6. Phased implementation plan

Each phase follows the same order: explain the change, list affected files, show the dependencies, implement, run
the tests, report failures honestly, fix them, and verify end to end. Each phase ends with a demo you can repeat.

### Phase 0: Foundations (safety, state, cancellation, tests)

**New files:**
- `jarvis/core/tasks_db.py`
- `jarvis/core/policy.py`
- `jarvis/core/redact.py`
- `jarvis/core/runtime.py` (cancellable tool execution with timeouts)
- `tests/conftest.py` (isolated temporary data folder)
- `tests/e2e/` (scripted scenarios through the socket)

**Changed files:**
- `tools/__init__.py`: `run_tool` goes through the runtime, policy and redaction; each tool gets a risk tier.
- `agent.py`: action records in history.
- `config.yaml`: a `policy:` section replaces the `ask_before_*` switches; old keys are still read.
- `tests/test_offline.py`: no longer touches the real `data/`.

**Dependencies:** none new.

**Done when:**
- A destructive action prompts.
- A long tool (sleep, browser wait, shell) is cut off by "stop" within 1 s.
- `audit.log` contains no file contents or secrets.
- The tests don't touch `data/`.

### Phase 1: Orchestrator and model roles

**New files:**
- `jarvis/core/orchestrator.py`
- `jarvis/core/models.py`
- `jarvis/core/roles/*.py` (planner, executor, verifier prompts)
- `tools/ask_user`
- `scripts/bench_models.py`

**Changed files:** `agent.py` becomes a thin adapter; `hud/app.py` gets task states, a pause / resume UI, and the
`ask_user` card.

**Dependencies:** none new.

**Done when:**
- A multi-step task shows its plan, executes it, verifies it and reports per-step status.
- A clarifying question pauses the task and resumes it with your answer.
- A restart mid-task resumes from the database.
- The benchmark table shows which model serves which role.

### Phase 2: Desktop computer use

**New files:**
- `jarvis/env/desktop.py`
- `jarvis/env/marks.py`
- `tools/desktop.py` (`ui_tree`, `ui_act`, `window`, `screen_marks`)

**Changed files:** `tools/screen.py` stays as the low-level layer.

**Dependencies:** `pip install uiautomation`

**Done when:**
- Junior completes, with verification and without coordinates from guesswork:
  - open Notepad, type, save as a file in `Documents`, confirm the file exists;
  - change a Settings toggle and read it back;
  - work a dialog by its button names.

### Phase 3: Browser on Playwright

**New files:**
- `jarvis/env/browser.py`
- `tools/web_agent.py`

**Changed files:** `browser_pane.py` (debug port, keep the window, docking, downloads); `tools/browser.py` (actions
mapped to Playwright).

**Dependencies:** the `playwright` package is already installed. No browser download is needed when attaching to
WebView2; `python -m playwright install msedge` only for the fallback.

**Done when:**
- The existing 20-scenario browser test passes on the new engine.
- New scenarios also pass: tabs, upload, drag and drop, a long-page summary, form validation errors detected, and
  a CAPTCHA page handed to you.

### Phase 4: Voice barge-in

**Changed files:** `hud/listen.py`, `hud/speak.py`, `hud/app.py`.

**New files:** `jarvis/hud/vad.py`.

**Dependencies:** none new (sherpa-onnx already installed) plus the Silero VAD `.onnx` model file. I'll show you
the download source and ask first.

**Done when:**
- Talking over Junior stops the audio within about 200 ms (measured).
- "Stop", "wait" and "change that" each give the right task state.
- Junior's own voice doesn't trigger itself (a test with the speakers on).

### Phase 5: Coding environment

**New files:**
- `vscode-junior/` (extension: `package.json`, `src/extension.ts`)
- `jarvis/env/workspace.py`
- `tools/ide.py`

**Changed files:** the Code tab turns into an activity feed with diffs; `tools/coding.py`.

**Dependencies:** Node / npm (installed), `@vscode/vsce` to package the extension, TypeScript as a dev dependency.
The exact commands will be shown before running.

**Done when:**
- From one request, Junior:
  - creates a project;
  - writes code with a visible diff;
  - hits a failing test, reads the diagnostics, fixes it and re-runs;
  - sets a breakpoint and inspects a variable;
  - commits with git.
- All of it is visible in VS Code and the feed.

### Phase 6: Productivity

**New files:**
- `jarvis/env/productivity.py`
- `jarvis/env/scheduler.py`
- `tools/reminders.py`
- `tools/processes.py`
- `tools/calendar.py`

**Dependencies:** `pip install windows-toasts`. Outlook COM uses pywin32, already installed.

**Done when:**
- A reminder fires as a Windows toast after a restart in between.
- The low-battery alert fires in a simulated test.
- Creating a calendar event is confirmed by reading it back.
- A process can be found and ended (protected ones refused).

### Phase 7: Trading analyst

**New files:**
- `jarvis/env/trading/discover.py`
- `jarvis/env/trading/vision.py`
- `jarvis/env/trading/report.py`
- `tools/analyst.py`
- `tools/trade_execute.py` (disabled by default)

**Changed files:** `tools/trading.py` is split; `strategy.py` is kept.

**Dependencies:** none new (matplotlib optional for report charts).

**Done when:**
- "Analyse gold" asks which platform when several are found, switches the chart (MT5 bridge or TradingView),
  captures it, and produces a report whose levels match the data.
- The annotations are visible in a verification screenshot.
- A placed order is impossible unless you enable execution.

**Order of work:** 0 → 1 first. Every later phase depends on cancellable, policy-checked, recorded actions and on
the orchestrator. After that, 2–7 can be reordered to your priority.

---

## 7. Decisions needed from you

1. **Model budget (most important).**
   - The orchestration above makes Junior more reliable, but its judgement is capped by the free models: 249
     failures today, and small models that guess.
   - Options:
     - (a) stay free-only and accept slower, less capable planning;
     - (b) add one paid key for the planner, verifier and coder roles: a paid Gemini tier or the Claude API, at
       roughly cents per task;
     - (c) a local model. This laptop (4 threads) is too weak for a useful one.
   - Needed before Phase 1.
2. **Approval policy.**
   - You asked earlier for no confirmations. This directive asks for approval of destructive or consequential
     actions. The proposed default asks only for the destructive, external and financial tiers (table in 5.9).
3. **Calendar:** Google (you'd create an OAuth client once; I can't create it for you) or Outlook desktop.
4. **IDE:** confirm VS Code integration over a home-made Monaco IDE.
