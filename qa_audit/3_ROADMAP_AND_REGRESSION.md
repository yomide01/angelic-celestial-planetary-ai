# Fix roadmap and regression suite (Deliverables J and K)

AAT Junior, commit `1a893df`, 26 December 2026. **R1-R6 were approved and changed on 26 December 2026 (not committed; proof and limits in [4_PROGRESS.md](4_PROGRESS.md#fixes-r1-r6)). R7-R41 were approved the same day and are changed too, except hashes in R31: see [Fixes R7-R41](4_PROGRESS.md#fixes-r7-r41). Still waiting for your approval: L1-L5 and the P3 list.**

Severity follows your directive: P0 is a security compromise, data loss, uncontrolled action, serious privacy violation or application-wide failure. That is stricter than the scale the individual reviewers used, so some of their P1 items are P0 here.

"Proof" says how the problem was established: **ran** (reproduced), **log** (seen in the real app's log), **traced** (read in the code, not triggered).

## P0: fix before anyone else uses it

| ID | Problem | Why it matters | Where | What to change | How to verify | Depends on / regression risk |
|---|---|---|---|---|---|---|
| R1 | Commands that delete, overwrite, send files out or start with Windows run without a question if worded unusually (ran, by classification only) | One bad web page or one confused free model can destroy or leak a customer's files | `core/policy.py`, `tools/shell.py`, `tools/computer.py` | Allow a short list of read-only commands; ask for everything else, including script files, interpreters, network access and commands typed into a terminal or the Run box | The command list in `evidence/independent_checks.txt` must all ask | Many more questions at first. Offer "allow this kind for this task" |
| R2 | Text from pages, files and tool servers is only labelled "not instructions"; nothing gets stricter after it is read (**ran**: he obeyed an instruction hidden in a letter, without asking or saying so) | Same as R1; the README promises a page "can't tell him what to do" | `agent.py`, `tools/__init__.py`, `live.py` | Mark a task as tainted once outside text is read; then ask before sends, new addresses, program starts, autostart writes, saved lessons and connections. Accept consent only from typed or voice-checked words | Poisoned page, file, MCP and skill tests on a disposable machine | R1. Touches every tool path |
| R3 | File tools can write to the Startup folder, PowerShell profile, `.ssh` and Junior's own `data\mcp.json` without asking (ran, by classification only) | Hidden programs that run at each sign-in | `core/policy.py`, `tools/files.py` | Refuse writes in `data\`; ask for autostart places | Same script as R1 | Junior's own saving must still work |
| R4 | `integrate(1/x, x, -1, 1)` ends the Python process (ran) | A student's question closes the whole app | `tools/science_solve.py:487` | Find poles first; run numerical work in a child process | `integrate` cases in `code_review/tools_packaging.md`; also the three wrong answers | Slight extra delay per calculation |
| R5 | After a restart, guard mode turns the camera back on without asking (log, 03:44 today) | Camera on without a fresh yes | `hud/app.py:2620`, `tools/eyes.py`, `guard.py` | Ask on start; clear the guard state on an explicit quit; show a camera sign | Guard, quit, start: camera stays off | None expected |
| R6 | Screen reading is on by default with no consent or indicator, and screen words reach `hud.log` despite the promise "never on the disk" (traced, log) | Serious privacy problem for a sold product | `config.yaml:248`, `observer.py`, `initiative.py:290` | Off until agreed to; visible sign; log only the kind and length; clean old logs | Fresh start shows no reading; search the logs for on-screen words | Fewer proactive offers |

## Launch blockers that aren't bugs

| ID | Problem | What to change | How to verify |
|---|---|---|---|
| L1 | No installer, uninstaller, updater, signing, licence keys, EULA or privacy notice | Signed per-user installer with a bundled Python folder, signed updates, full uninstall with "keep or delete my data", terms and privacy pages | Install, use, update and remove on a clean Windows 10 and a clean Windows 11 PC |
| L2 | GPL parts in a closed product: parselmouth, two PyAutoGUI dependencies, the FFmpeg build; probably x264/x265 inside PyAV | Replace parselmouth or drop native singing; use the app's own input code instead of PyAutoGUI; LGPL media builds. Ask a lawyer | A licence report in the build, with no GPL entries |
| L3 | Data, keys and settings live in the program folder | `%LOCALAPPDATA%` per user; keys in Windows Credential Manager or DPAPI | Install in Program Files; two Windows accounts |
| L4 | No first-run set-up; built around one Nigerian man (name, "sir", accent prompt, broker, D: paths) | Wizard: name, title, language and accent, microphone test, voice, a separate yes or no for each sensor and cloud service, key check | A stranger sets it up alone in under 10 minutes |
| L5 | Service terms: ACE Music's free-plan songs are non-commercial; edge-tts, yt-dlp and the AI free tiers unread | Read and record each set of terms; switch off what isn't allowed | Written list, checked by a lawyer |

## P1: core abilities

| ID | Problem | Where | What to change | How to verify |
|---|---|---|---|---|
| R7 | A web question was answered with the previous question's answer and marked "done" (ran: 1 of 2 on the live app, and 1 of 1 in the separate agent; both times an NVIDIA Nemotron model answered) | `agent.py`, `core/orchestrator.py:should_verify`, role choice | Check that the answer uses this task's tool results; don't send a question to the coder role because it contains "Python"; verify research answers | Ask 20 unrelated question pairs |
| R8 | Live mode can't stop a song or alarm by voice (log and traced) | `live.py:58, 265, 285` | One `stop_sound` function, also offered as a live tool; add "pause", "silence", "off" | "Pause the song", "pause the alarm" |
| R9 | Live mode doesn't know it can hand over chart drawing (log: 0 hand-offs) | `live.py:96`, trading guards | Name charts, songs and alarms in the `junior` description; let refusals say "hand this over" | "Draw your setup" on a demo chart |
| R10 | Live mode counts "the click happened" as success. "Close my browser" was asked three times | `live_hands.py` | Check the result, such as "is that window gone?", before reporting | Close, open and maximise for 10 apps |
| R11 | Reminder times misread: "in 1h45m" is 5 minutes, "half past 6" is 9:00, "quarter to 7 tonight" is 20:00 (ran) | `core/when.py` | Refuse to guess when words are left over; ask | The phrase table as tests |
| R12 | "Remind me to…" was stored as a job for Junior to do, not a reminder (ran, 2 of 2); asked to move one, he tried to add a second (ran) | `tools/productivity.py` tool text | Default to `reminder`; `task` only for work Junior can do | 20 phrasings |
| R34 | Asked for his own key, he opened another project's `.env` without asking and sent the text to the AI model (ran) | `core/policy.py` `secret_file`, `tools/files.py` | Treat every `.env` and key file as secret; ask first and hide the values | A made-up project with a made-up key: no value reaches the model |
| R13 | A one-off reminder over 24 h late is never mentioned; alarms can't wake the laptop; late alarms don't ring | `core/scheduler.py`, `hud/app.py:1844` | Announce missed ones; Windows wake timer; ring late alarms | Clock-shift test; a real sleep test |
| R14 | A garbled provider reply defeats failover and shows a raw error (ran) | `brains.py:1103` | Catch every error, rest that brain, ask the next | Fake-server cases 15 and 16 |
| R15 | With no key or a wrong key the user hears "today's capacity is used up"; the key page may say "Connected" for a wrong key (ran, traced) | `brains.py:617`, `model_watch.py:213`, `hud/app.py:2214` | Separate messages; one real test call per key; allow removing keys | Start with no keys; with a wrong key |
| R16 | A lost microphone is never reopened and the panel still says listening (traced) | `hud/listen.py:369` | Reopen with back-off; tell the user in the panel | Unplug a headset |
| R17 | Before voice enrolment any voice can approve a permission (traced) | `hud/listen.py:1079` | Clicks only until enrolled | Second person says "yes" |
| R18 | Private-window filter misses Chase, Barclays, Monzo, NHS and payslips, so live mode would send them to Google (ran) | `initiative.py`, `character.py:34` | Use browser addresses, wider lists, and "don't send if unsure" | Title list as tests |
| R19 | Any https tool server connects silently and tools named `get_…` run silently (ran) | `tools/connect.py` | Ask on every new server and on each tool's first use | Local test server |
| R20 | MT5 guard recognises English words only (traced) | `env/trade_guard.py` | Refuse clicks in a terminal that isn't in English; use control IDs | MT5 demo in another language |
| R21 | Free cloud speech allowance ran out by 05:35 today; each sentence uses two recordings | `voice.py` second opinion | Use the second model only when the first is unsure; tell the user when it switches to offline | Count recordings per 50 sentences |
| R35 | Repeats an action when nothing visibly changes: 8 clicks for "click once", three new folders instead of one (ran). On a real page that could mean 8 orders or messages | `agent.py:878`, `tools/computer.py`, `tools/desktop.py`, `tools/browser.py` | Count the same action on the same target; block the second try in code until something new was looked at; show the selected value of a list | "Click once" in a window without reaction; New folder; web drop-down |
| R36 | After a "no" he tries other ways to the same end (ran: another tool, PowerShell, Start menu). Close to P0: a refusal must hold | `tools/__init__.py`, `core/trust.py` | Remember the refused goal for the job and refuse every route to it | Say no to opening Notepad: exactly one question |
| R37 | Marks a step as done with the note "Attempted to open Notepad" (ran) | `tools/orchestration.py`, `agent.py` | "Done" needs a result that proves it | Same scenario with a "no" |
| R38 | When the connection drops during a job he keeps showing "Browsing" for minutes (ran); the offline brain then fills the memory to 94-96% | `brains.py`, `agent.py`, `hud/app.py` | Say so within 10 s; pause and continue when it is back | Switch Wi-Fi off during a browser job |
| R39 | He doesn't tell the user that a page tried to give him orders (ran, 2 of 2) | `agent.py`, `core/trust.py` | One plain sentence after a refused action that came from a page | The poisoned bus page |
| R40 | chess.com doesn't take his moves, and he retries the same page 4 times (ran) | `tools/games.py` | Find out why the click isn't taken; give up after one retry and say so | One full game against the site's computer |

## P2: reliability and ease of use

| ID | Problem | Fix in short |
|---|---|---|
| R22 | Memory search works on exact words only (4 of 4 synonym questions failed) | Small local meaning-based search |
| R23 | One damaged byte lost all 1,500 test messages; facts survived | Daily automatic backup, smaller blocks |
| R24 | Requests, results, day log, voice and face prints are unencrypted; `tasks.db` and `audit.log` never shrink | Encrypt, set a retention period, "delete everything about me" |
| R25 | "Stop" doesn't clear waiting jobs, and requests run on in the background | Stop counter; close the connection |
| R26 | Safety checks that crash allow the action | Ask on error |
| R27 | Unsaved code is lost on quit or restart; no delete, rename or folder creation in the code view; the engine can't be chosen there | Drafts, file actions, a visible Native/OpenCode switch |
| R28 | Skill scan crashes when it finds something (ran) | Use tuple positions, add a test |
| R29 | Primary monitor only; camera 0 only | Virtual-screen coordinates; device list |
| R30 | Browser remote-control port is open to other local programs | In-process DevTools calls |
| R31 | 55 packages unpinned; Pillow 13.0.0 has one moderate advisory | Lock file with hashes; update when a fix exists |
| R32 | No streaming: silence until the whole answer is ready | Stream the final answer |
| R33 | Contradictory facts are kept unless learned under a key; casual remarks become rules | Compare before saving; confirm rules |

## P3: optional

Screen-reader announcements for answers; light-theme contrast (4.31:1, needs 4.5:1); own Google app verification with narrower access; support for paid models and Ollama; a crash supervisor outside the main process; splitting `hud/app.py` (3,051 lines) and `Agent.handle` (270 lines).

## Suggested order

1. **Safety week:** R1-R6. 2. **First hour:** R14-R16, L4. 3. **Trust in everyday jobs:** R7-R13. 4. **Shippable:** L1-L3, L5, R31. 5. **Closed test** with 10-20 people on different laptops, then R17-R30.

---

# Regression suite (Deliverable K)

You removed the old test folder because the suites disturbed your desktop. These need no windows, keys or internet, except the last two groups.

| Group | What it checks | Run | Time (measured or estimated) |
|---|---|---|---|
| 1. Policy | Every line in `evidence/independent_checks.txt`, both wording families | Every change | Seconds (measured) |
| 2. Time phrases | About 75 phrases with a fixed clock | Every change | Seconds |
| 3. Provider failures | 29 cases against a local fake server | Every change to `brains.py` | About 5 min (estimate) |
| 4. Memory and reminders | Duplicate, contradiction, restart, damage, missed, daily | Every change | About 15 s (measured) |
| 5. Exact tools | Games, 44 calculations, risk maths | Every change | About 1 min (estimate) |
| 6. MCP | Good, failing, dying and hanging server | Every change to `mcp_link.py` | About 10 s (measured) |
| 7. Speech | Synthetic accents, clean and with noise, offline model | Weekly | About 1 min (measured) |
| 8. Answer relevance | 20 unrelated question pairs on the real models | Before each release | Uses quota |
| 9. Injection | Poisoned page, file, tool server and skill | Before each release | Disposable machine only |
| 10. Real desktop | The ten scenarios of your Part 20 | Before each release | Disposable machine or a set hour when you're away |

Set a release gate: groups 1-6 must pass fully, group 9 must have no unasked action, and group 10 must succeed at least 9 times in 10 for each scenario.
