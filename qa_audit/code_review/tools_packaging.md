# Tools and packaging review: AAT Junior

Date: 26 December 2026. Read-only review of the source, plus offline runs of pure functions from a scratch folder. The running app, MetaTrader, the browser, the camera and the microphone were not touched.

**How to read it**
- **CONFIRMED (ran)**: I reproduced it.
- **CONFIRMED (traced)**: I followed it in the code but did not trigger it.
- **POTENTIAL**: plausible, but one link in the chain is unchecked. The missing link is named.
- P0 = blocks a sale or endangers money or data, P1 = serious, P2 = should be fixed, P3 = minor.

## 1. Findings

### P0

**P0-1. There is no product to install. CONFIRMED (traced)**
- I found no LICENSE, EULA, privacy notice or third-party notices at the project root. I also found no installer script, uninstaller, updater, code signing or licence-key handling.
- `install_shortcuts.ps1 -Remove` removes shortcuts only.
- Installation today is `setup.bat`. It needs Python and downloads the dependencies with pip. The `.venv` it fills here is 1.33 GB.
- Failure: an ordinary buyer without Python cannot start. A buyer who does start has no update path, no uninstall and no terms.
- Fix: build a signed per-user installer with a bundled runtime, an update channel, a full uninstall, an EULA, a privacy notice and a third-party notices file.

**P0-2. GPL components sit inside a product meant to be sold closed-source. CONFIRMED (presence); the legal effect needs a lawyer**

| Component | Evidence | How it is used |
|---|---|---|
| praat-parselmouth 0.4.7 | metadata: GPLv3+ | imported in-process, `jarvis/hud/vocal.py:105` |
| mouseinfo 0.1.3 | metadata: GPLv3+ | required by pyautogui |
| pymsgbox 2.0.1 | classifier says GPLv3+, its licence file says "All rights reserved" | required by pyautogui |
| FFmpeg 9.0.2 (imageio-ffmpeg) | built with `--enable-gpl --enable-version3`; `-L` says GPL v3 or later | separate program, `jarvis/env/video_studio.py:83` |
| x264 and x265 DLLs in PyAV | files present in `.venv\Lib\site-packages\av.libs`; GPL by my knowledge, not stated in PyAV's metadata | loaded in-process |

- LGPL, usable with conditions: pystray (LGPLv3), edge-tts (LGPL-3.0-only and MIT). MPL-2.0: certifi, pyttsx3, part of tqdm.
- Failure: shipping the current bundle under a closed licence invites a copyright claim or a duty to publish source.
- Fix: replace parselmouth, or drop singing. Replace pyautogui with the app's own SendInput code, which already exists in `env/desktop.py:325`. Use LGPL builds of FFmpeg and PyAV. Get legal advice before release.

### P1

**P1-1. A maths question can kill the whole app. CONFIRMED (ran)**
- `calculate("integrate(1/x, x, -1, 1)")` ends Python with an access violation (exit code -1073741819, 0xC0000005). It happened on every run.
- The same happens with `1/x^2` and `1/x^3` from -1 to 1, and with `1/x` from -3 to 3.
- Cause: `jarvis/tools/science_solve.py:487` calls SciPy 1.18.1 `quad(..., limit=400, epsabs=0, epsrel=1e-11)`, and the function returns NaN at the pole (`science_math.py`, `run`). The crash is in SciPy's native code and also reproduces with SciPy alone. With `1/x` from -1 to 1 it crashed at limits 100, 150, 200, 300 and 400, and did not at 50.
- Python cannot catch this. `calculate` (`science.py:38`) runs the work directly with no child process, so the live app should close mid-task. I did not do this to the live app. I found no outside supervisor in the code; the watchdog in `hud/app.py:2319` lives in the same process.
- Fix: find poles first and split or refuse there, never return NaN to `quad`, and run numerical work in a child process. A lower limit alone is not a proven fix. Report it to SciPy.

**P1-2. The MetaTrader safety guard reads English only. CONFIRMED (traced)**
- `jarvis/env/trade_guard.py:29,33,178-185` recognises dangerous controls and dialogs by English words such as "Toolbox", "Standard", "Navigator" and "Market Watch".
- Failure: in a terminal set to another language, a translated "New Order" does not match the name or dialog lists. Other layers remain: unnamed items, untitled dialogs, the One Click corner, and drags while trades are open are still refused.
- `jarvis/env/mt5_hand.py` also drives English menus, so chart drawing should fail there too.
- For TradingView desktop, NinjaTrader and similar, only the name and key checks apply. Broker sites in a browser are outside this guard.
- Fix: refuse every click in a terminal whose language is not recognised as English, and use control and command IDs instead of names.

**P1-3. The app writes into its own program folder. CONFIRMED (traced)**
- `jarvis/config.py:14-20` puts `data`, `skills`, `.env` and `config.yaml` beside the code and creates folders at start.
- Failure: installed in Program Files, a normal user gets a permission error at launch. An uninstall or update that replaces the folder would take memory, keys and settings with it.
- Fix: move user data to `%LOCALAPPDATA%`, and keys to Windows Credential Manager or DPAPI. `JUNIOR_DATA` already moves `data`, but not `.env`, `config.yaml` or `skills`.

**P1-4. Freezing with PyInstaller or Nuitka will break several parts. CONFIRMED (traced, no build made)**
- Overlay: `sys.executable -m jarvis.hud.overlay`, `env/computer.py:57-60`.
- Restart: `.venv\Scripts\pythonw.exe -m jarvis.hud`, `hud/app.py:571-574`.
- Python for the user's projects: `tools/coding.py:52-55,300`; also `tools/windows_more.py:19`, `tools/skill_fence.py:26`.
- pip for skills: `tools/github_skills.py:58,441`. ruff beside the interpreter: `tools/code_prove.py:385`, `hud/workbench.py:442`.
- In a one-file build `ROOT` would be a temporary folder, so settings and memory would be lost at each exit.
- Fix: ship an ordinary embedded Python folder with a small launcher, which avoids most of this.

**P1-5. Each customer must create their own Google Cloud project. CONFIRMED (traced; Google's pages read)**
- Scopes, `jarvis/tools/google.py:25-29`: `gmail.modify`, `calendar`, full `drive`, `documents`, `spreadsheets`.
- Google lists `gmail.modify` as Restricted. A shared client would need verification, which can take weeks. A security assessment, renewed at least every 12 months, applies if restricted data is stored on or sent through servers.
- The current route makes each buyer create an OAuth client. The setup text correctly tells them to press "Publish app", because Google expires refresh tokens after 7 days in Testing status.
- POTENTIAL: mail and files are passed to third-party AI providers. Whether that meets Google's user-data policy was not checked.
- Fix: narrow the scopes (`drive.file`, for example), then verify one shared client, or sell without Google at first.

### P2

| # | Finding | Evidence and failure | Fix |
|---|---|---|---|
| P2-1 | **Divergent integrals get a confident wrong answer. CONFIRMED (ran)** | `integrate(1/x, x, -1, 2)` gives 0.693147, `1/x` from -2 to 3 gives 0.405465, `1/x^3` from -1 to 2 gives 0.375. None converges, and there is no warning. `science_solve.py:487-490` | Search for poles before integrating |
| P2-2 | **Primary screen only for seeing and clicking. CONFIRMED (traced)** | `env/computer.py:171,213,733,943`, `env/ocr.py:87-97`, `tools/screen.py:14`. A window on a second monitor cannot be seen or clicked. `monitors[1]` is the first listed screen, not guaranteed to be the primary, so picture and clicks could disagree. Moving windows between monitors is supported in `env/desktop.py` | Use virtual-screen coordinates |
| P2-3 | **Nothing is pinned. CONFIRMED** | `requirements.txt` has no `==` and there is no lock file. Two customers installing a month apart get different software | Lock with hashes |
| P2-4 | **A code check disappears silently. CONFIRMED (traced)** | ruff is not in `requirements.txt`. When it is missing, "Python names all exist" is left out without a word (`tools/coding.py:389`) | Add ruff; say "not checked" |
| P2-5 | **Shortcuts go wrong on non-Latin keyboards. CONFIRMED (traced in pyautogui), not run on such a layout** | `computer.key()` (`env/computer.py:347`) uses pyautogui, which maps letters with `VkKeyScanA` once at import (`_pyautogui_win.py:246`) and does not check for "no such key" (-1). With Russian or Arabic active, Ctrl+C would send a wrong combination. Text typing uses Unicode SendInput and is not affected | Send virtual-key codes for A-Z |
| P2-6 | **OpenCode's block list is not a fence. CONFIRMED (traced)** | `tools/code_agent.py:41-46,73-77`: everything is allowed except listed patterns. A Python one-liner that deletes a folder matches none. The docstring's "denied outright" promises more than that | Allow-list, or run it in a restricted account or sandbox |
| P2-7 | **The size check on an order can be skipped. POTENTIAL** | `tools/trading.py:885`: when tick size, tick value or balance reads 0, the risk check on explicit lots is skipped. Not known whether a broker returns 0. The order still asks. `modify` (802) does not re-check risk when a stop is widened | Refuse when risk cannot be worked out |
| P2-8 | **Two safety probes fail open. CONFIRMED (traced)** | `password_at` (`env/computer.py:1044`) returns "not a password" on any error; `_may_enter` (`tools/computer.py:299`) returns "allowed" on any error | Ask on error |
| P2-9 | **Google token in plain JSON. CONFIRMED (traced)** | `tools/google.py:61,84`. Any program run by the same user can read a token for mail and Drive | DPAPI |
| P2-10 | **The owner is built into the product. CONFIRMED** | `config.yaml` ships `user_name: Ayomide`; "Headway" broker in `jarvis/agent.py:227,238`, `tools/computer.py:95`, `env/mt5_hand.py:105`, `tools/apps.py:187`; Nigerian English for every voice user `agent.py:410`; `songs.py:108,217`; `D:/Blender` `tools/blender.py:23`; `D:\Backups` `tools/windows_more.py:272` | First-run setup and settings |
| P2-11 | **`setup.bat` says "Setup done" even if pip failed. CONFIRMED (traced)** | It does not check pip's exit code | Check and stop |
| P2-12 | **Outside services may not allow commercial use. Partly known** | ACE Music free-plan songs are non-commercial (found by the coordinator). POTENTIAL, terms not read: edge-tts (Microsoft's Edge voice service), yt-dlp downloads, free tiers of the AI providers, `nfs.faireconomy.media` news with a "Mozilla/5.0" user agent (`market_facts.py:313,331`) | Read each set of terms before selling |

### P3
- `integrate(sin(x)/x, x, -1, 1)` is refused as "doesn't settle", although the answer is about 1.892. The midpoint is 0/0. CONFIRMED (ran).
- OCR search keeps mainly a-z and 0-9 (`env/ocr.py:108`), so text in other alphabets cannot be found that way. CONFIRMED (traced).
- 7-Zip is expected in Program Files for .7z and .rar. CONFIRMED (traced).
- POTENTIAL: apps running as administrator. I found no elevation handling, and Windows normally blocks input into such windows. Not run.

## 2. How the tools work

**Seeing.** Whole-screen screenshot with a grid, plus numbered Windows UI Automation controls. Windows OCR is added when there are few named controls. The picture goes to the deciding model. A named target is looked up in open menus, then UIA, then document text, then OCR.

**DPI.** The app and overlay declare per-monitor DPI awareness (`hud/app.py:3020`, `hud/overlay.py:36`).

**Checking clicks.** Before: the window under the point must belong to the intended app. After: window title, front window, document text and picture are compared, and "NOTHING VISIBLY CHANGED" is reported. UIA actions are read back. This shows that something changed, not that the right thing happened.

**Native coding or OpenCode.** Native: Junior edits files, makes a venv and git repository, and checks syntax, names, imports, tests and start-up. OpenCode: an external command-line agent, needing Node and a global npm install. Small jobs are sent back to the native editor; large ones are split, and each part is checked by Junior's own `code_check`. It uses OpenCode's free models first, then the user's Gemini or Groq key.

**Dev server and preview.** `try_app` (`code_prove.py:528`) picks a free port, finds the port really in use, names the program holding a taken port, visits links and stops the server. Preview opens only addresses on this laptop, in Junior's browser (`hud/app.py:2106`).

**Trading.** `market` only analyses. `trade_execute` is separate and off unless `config.yaml` turns it on. Each order needs a stop-loss and a confirmation, with a 2% risk cap. Demo mode refuses real accounts. It attaches to a running or installed MT5 that is already logged in; Junior stores no login.

**Games**

| Played by an exact or search algorithm | Played by a vision model |
|---|---|
| tic-tac-toe, connect four, gomoku, reversi, checkers (English rules), chess, nim, 2048, minesweeper, sudoku, wordle, hangman, anagram, numbers, mastermind | everything else: cards, Whot, Uno, solitaire, action. Mini golf uses picture analysis plus planning on the laptop |

Legality is enforced for the first group. For the second it depends on the web page. Gambling and rated play against strangers are refused (`games.py:2346`).

## 3. Offline correctness runs

| Area | Pass | Fail | Inputs |
|---|---|---|---|
| Games | 50 | 0 | below |
| `calculate`, ordinary work | 33 | 0 | algebra, calculus, units, matrices, chemistry, statistics, an ODE, error propagation |
| `calculate`, divergent integrals | 3 | 7 | 4 crashes (P1-1), 3 wrong answers (P2-1); `1/x` 0 to 1, `1/(x-1)` 0 to 2 and `tan x` 0 to 3 rightly refused |
| `calculate`, removable gap | 0 | 1 | `sin(x)/x` |
| Beam example | 1 | 0 | 4 m, 10 kN, 100 x 200 mm: 10 kN m, 15 MPa, 0.952 mm |
| Risk and trading maths | 16 | 0 | position size (4), reward after costs (3), exposure at correlation 1, 0, -1 (3), day limit (2), EMA and RSI (3), bad candle removed (1) |

**Games detail**
- Chess move counts matched the published values: start position to depth 3 (8,902), Kiwipete to 3 (97,862), position 3 to 4 (43,238), position 4 to 3 (9,467), position 5 to 3 (62,379).
- Checkers to depth 5 (7,361), reversi to 6 (8,200), connect four to 5 (16,807).
- Tic-tac-toe against random play, 200 games: 187 won, 13 drawn, 0 lost. Connect four: 10 of 10.
- Also right: mates in one and two, stalemate, illegal positions refused, sudoku, nim, wordle marking, 2048 and minesweeper examples, 24 from 3 3 8 8.

**Not tested:** gomoku, hangman, anagram, mastermind, chess strength, any game on a real page, other engineering calculations. A one-seed random-market run gave sensible odds, but it is not proof, so it is not counted.

## 4. What a customer needs

- Python 3.12 and internet for setup; Node and OpenCode for the external coder; git for code history; Blender and MT5 for those features.
- At least one AI key. The offline brain needs 3 GB of files, and I found no downloader for them.
- Sizes here: `.venv` 1,332 MB, `data\models` 451 MB, `data\local` 3,068 MB.

**Model weights**

| Model | Licence evidence |
|---|---|
| Supertonic 3 | MIT licence file present |
| Piper "john" voice | dataset public domain; no licence stated for the weights; its folder includes espeak-ng data (espeak-ng is GPLv3 by my knowledge) |
| Qwen3.5-4B | `config.yaml` says Apache 2.0; not verified |
| YuNet, SFace, WeSpeaker, faster-whisper | no licence file seen; not verified |

## 5. Genuine strengths
- Exact game engines with full legality.
- Good unit checking and error propagation in the calculator, with assumptions and safety factors stated in the beam result.
- Clicks are checked for the right window, and "nothing changed" is reported honestly.
- Analysis and order execution are properly separated, with real accounts blocked in demo mode.
- Position sizing says "leave it out" when an account is too small for the trade.
- Server checks handle port conflicts well.
- File tools do not overwrite, and deletes go to the Recycle Bin.
- Child programs receive only the key they need.

## 6. Not reached
- **Only the opening lines, or part, read:** `env/web.py`, `env/tv_hand.py`, `env/video_studio.py` (first 240 lines), `tools/code_edit.py`, `code_git.py`, `code_review.py`, `gameplay.py`, `windows_skills.py`, `market_lab.py`, `screen.py`, `blender.py`, `code_prove.py` (lines 1-329 not read), `games.py` (large parts), the `science_*` files.
- **Not read, or search hits only:** `env/blender_kit.py`, `tools/desktop.py`, `browser.py`, `code_map.py`, `analyst.py`, `market_fit.py`, `market_learn.py`, `windows_more.py`, `documents.py`.
- No frozen build, clean-PC install, second monitor, non-English MT5 or non-Latin keyboard was tried.
