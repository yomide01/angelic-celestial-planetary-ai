# AAT Junior: audit report

26 December 2026, commit `1a893df`. No application file or setting was changed.

- Every capability, with its test status: [2_FEATURE_MATRIX.md](2_FEATURE_MATRIX.md)
- Fixes in order, and the regression suite: [3_ROADMAP_AND_REGRESSION.md](3_ROADMAP_AND_REGRESSION.md)
- Detailed reviews: [security](code_review/security.md), [brains and memory](code_review/brains_memory.md), [interface and voice](code_review/hud_voice.md), [tools and packaging](code_review/tools_packaging.md)
- Critical security findings on their own: [5_CRITICAL_SECURITY.md](5_CRITICAL_SECURITY.md)
- Raw results: `evidence/`. What is left to test: [4_PROGRESS.md](4_PROGRESS.md)

## A. Executive assessment

**Conclusion: NOT READY for sale.** With roadmap items R1-R6 fixed, a small closed test with people you know would be reasonable. The directive's "limited beta" level isn't earned yet, because several problems could harm a tester's files or privacy.

**How complete this audit is.** The code, safety rules, failure handling and packaging were examined closely. Live testing is **not complete**: long desktop jobs, coding, browser workflows, games, the camera and sound were not run, and none of your ten scenarios has passed from start to finish. More testing can add problems; it can't remove the ones found.

**What it is.** A Windows assistant in Python (68,300 lines, 161 files, 81 tools) that runs a free-model agent with hands on the desktop, its own browser, voice, camera, coding tools, chart analysis, games and science tools. It is a real agent, not a chatbot with buttons. It is also built for one laptop and one person: yours.

**Strongest**
- Everyday orders are instant and right: 0.3 s in three of three tests on the running app.
- Live mode answered your real voice in 0.8 s typically (21 answers).
- Ordinary provider failures are handled well, usually in about 0.3 s.
- Exact tools are excellent: 50 of 50 game checks and 33 of 33 ordinary calculations.
- Trading orders are off in code, separate from analysis, and refused on real accounts in demo mode.
- Stopping, failure and "nothing changed" are often reported honestly.

**Weakest**
- The safety policy can be sidestepped by wording. Eleven of eleven reworded risky actions I tried would run without a question (I classified them; I ran none).
- Fast isn't the same as done. In your live session today he couldn't draw a chart setup, couldn't pause a song or alarm, and took three requests to close the browser while recording each as done.
- He obeyed an instruction hidden in a letter he was asked to summarise, and didn't tell the user.
- The same web question got the previous question's answer in 2 of 3 tries, marked "done".
- One maths expression closes the whole Python process.
- He is deaf after losing the microphone and doesn't say so.
- No installer, licence, set-up wizard or update path, and GPL parts inside a product meant to be closed.

**Architecture maturity:** thoughtful and well commented, with good individual parts, but concentrated in a few very large files and without automated tests.

**Reliability:** good on short, single-step jobs. Long on-screen jobs were **not** independently tested in this audit.

## C. Architecture

```mermaid
flowchart TD
  U[You: voice, typing, live mode] --> H["Interface: hud/app.py<br/>figure, panel, home screen, tray (pywebview + WebView2)"]
  M[Microphone] --> L["listen.py: Silero VAD, voiceprint, local Whisper for the name,<br/>Groq Whisper or local Whisper"]
  L --> H
  H --> I["instant.py: everyday orders, no AI"]
  H --> A["agent.py: plan, act, check loop"]
  H --> V["live.py: Gemini Live, voice + screen"]
  V --> LH["live_hands.py"]
  V -.->|"junior: hand over a bigger job"| A
  A --> O["core/orchestrator.py: planner, truth checks, verifier"]
  A --> R["brains.py router: NVIDIA, Groq, OpenRouter, Gemini,<br/>SambaNova, offline Qwen"]
  A --> T["tools/__init__.py run_tool"]
  T --> P["core/policy.py: refuse, ask or go"]
  P --> X["Tools: files, shell, web, browser, computer, coding, market,<br/>games, science, video, Blender, Google, MCP, skills"]
  LH --> X
  X --> E["env/: UI Automation, screenshots, OCR, browser, MT5"]
  X --> Q["audit.log, tasks.db"]
  Q --> O
  O --> H
  A <--> K["memory.py + encrypted vault"]
  S["core/scheduler.py: reminders and jobs"] --> H
  N["initiative.py, observer.py: his own ideas, screen reading"] --> H
```

**How a request travels:** interface, then instant answers, then tool groups picked by word patterns, an optional plan, the model and tool loop, checks written in code, sometimes a second model as verifier, then the reply.

| Topic | Finding |
|---|---|
| Window and work | Two frameless web windows. Python and the pages talk through one queue; one worker does the jobs. No long blocking work was found on the window thread |
| State after a restart | Tasks, reminders, memory, model limits and choices are kept. Unsaved code is not |
| Clean-up | Child processes are ended on quit. The old WebView2 processes on your laptop belong to Windows Search, not Junior |
| Error handling | 905 handlers, 421 of them catch everything and 108 of those say nothing. That hides faults |
| Bottlenecks | One worker for all jobs; no streaming; free quotas; a window thread and the brain in the same process, so one native crash ends everything |
| Concentration | `hud/app.py` 3,051 lines and 212 functions; `Agent.handle` 270 lines; `policy.classify` 181 lines and the most branches in the project |
| Duplication | Three separate "stop" word lists disagree, which is why live mode can't pause a song. Private-window filters also differ between modules |
| Unused code | No clear dead modules. Most names seen once are called by name from the pages |
| Missing | Consent and set-up layer, crash supervisor, automated tests, installer, updates |

## D. Reliability

"Shown" is what I measured or saw in the real app today. "App's own record" is what Junior wrote about himself since 21 December; you've rightly said not to trust that as proof.

| Area | Shown in this audit | App's own record | Judgement |
|---|---|---|---|
| Computer control | Your live session: many quick steps worked; wrong charts, a refused right-click and three tries to close the browser | `computer` 81% of 176 actions without error; `ui_act` 65% of 23 | Useful with you watching; not dependable alone |
| Browser | Not independently tested today | 95% of 196 actions | Promising, unproven |
| Voice in | Your voice understood in live mode, with some errors ("Add good" for gold). Offline model on synthetic Nigerian English: 2.1% word errors clean, 12.5% with noise | | Good when quiet; test real speakers |
| Coding | Not run on a task today | `code_check` 12 of 12; OpenCode 2 of 3, about 28 minutes typical | Unproven here |
| Model routing | 29 failure cases: most handled, 2 let an error escape, 4 gave the wrong reason | 24 times no model was available | Good base, poor messages |
| Memory | Saves, restarts, forgetting and encryption passed. Different wording: 0 of 4 found. In the running app a changed fact was repeated back but not saved | | Facts safe; search and updating weak |
| Tool servers (MCP) | Connect, call, tool error, crash, recovery, time-out and removal all worked | | Works; trust too loose |
| Reminders | Add, delete, missed and daily worked; several time phrases misread | 94% of 36 | Fix the time reading |
| Stability | 194 starts in five days, mostly development; 2 restarts because the display engine stopped | | No long-run test done |

## E. Security and privacy

Confirmed problems, with details in [security.md](code_review/security.md) and [hud_voice.md](code_review/hud_voice.md):

| Severity | Confirmed |
|---|---|
| P0 | Shell policy bypass (R1); a hidden instruction in a file was obeyed in a test (R2); silent writes to autostart places (R3); camera back on after a restart (R5); screen reading by default, with screen words in the log (R6) |
| P1 | Another project's `.env` opened without asking (R34); text Junior wrote can count as your consent; tool servers trusted by name; private-window filter misses many banks and health pages; any voice can approve before enrolment |
| P2 | Browser control port open to local programs; keys, tokens, tasks, logs, voice and face prints unencrypted; safety checks that allow on error; no per-user separation |

**Potential, not shown:** how often each model obeys hidden instructions (one of one so far), and whether web pages work as well as files; another Windows user reaching the browser port; whether passing Google mail to AI providers fits Google's policy.

**Good:** a fresh token protects the control line and it can't say "yes"; no passwords or card numbers typed; Google sends and uploads made through its API always ask; GitHub skills are pinned, scanned and need your yes; live mode checks the voice before sending; key files have the right permissions and were never in git.

**Defender:** one review script contained attack-style words as text and Windows Defender blocked it. Nothing harmful ran. You may see that alert, dated today.

## F. AI providers and orchestration

| Provider | Models in use | Tools | Pictures | Prompt room | Limits in the config |
|---|---|---|---|---|---|
| NVIDIA (main) | nemotron-3-nano-omni, nemotron-3.5-super-vl | Yes | Switched off: pictures gave error 503 | 60,000 | None seen |
| Groq | gpt-oss-120b, qwen3.8-27b | Yes | Qwen only | 5,600 | 100 a day per model |
| OpenRouter | particle-1, nemotron-3.5-super-vl | Yes | Second model | 40,000 | 50 a day in all |
| Gemini | 3.5-flash-lite, then 3.8, 3.6, 3 Flash, 3.1-flash-lite | Yes | Yes | 200,000 | 500 a day for the first, 20 each for the larger ones |
| SambaNova | gemma-4-31B | Not tested: no key | Yes | 24,000 | 20 a day |
| Offline | Qwen3.5-4B through llama.cpp | Reduced set | No | 6,144 | Slow, about 20 s a step by your README |
| Live mode | gemini-4-live, gemini-live-1 | Yes | Yes | | Google's free allowance |

Tools and pictures are from the config and today's logs; I didn't run every model.

- **One key per provider.** There are no four or five key slots, and keys are not rotated, so limits aren't dodged that way.
- **Not supported:** Ollama, streaming, paid models (refused in code). A buyer with a paid OpenAI or Anthropic key can't use it. For a bring-your-own-key product that is a commercial problem.
- **Choice of model** is rule-based, with roles for planning, doing, coding, checking and seeing. It isn't learned, but it is sensible. A weak point: a web question containing "Python" went to the coding role.
- **Failures:** 429, 401, 500, 503, time-outs and empty replies all move to the next model. Garbled replies don't.
- **Real use since 21 December:** 329 daily-quota refusals, and three of the larger Gemini models already used up at 03:35 today. One person is enough to exhaust the free tiers.
- **Speech:** both free cloud speech allowances (100 each) were used up by 05:35. My test took the last few, at most 7. The offline model takes over.

## G. Performance

HP EliteBook 840 G3, i5-6200U (2 cores, 4 threads), 7.9 GB RAM, Intel HD 520, 1366 x 768, Windows 10 Pro 19045. Claude was running at the same time, so whole-laptop figures are higher than normal; Junior's own figures are measured from his processes.

| Measure | Result |
|---|---|
| Start to ready | 5.6 s, 5.7 s and 9.2 s (last three starts, counted from his first log line; the Python loading before that isn't included) |
| Loading the tools | 4 s and 7 s |
| Idle, 60 s | 1.8% of the processor; 464 MB private memory (933 MB counted with shared parts); 9 processes |
| Live mode, two samples | 24% and 8.7% of the processor; 689 MB and 656 MB private |
| Instant answers | 0.3 s |
| Simple questions with a model | 2.3 to 4.0 s |
| Web questions | 8, 15 and 57 s |
| Live mode answers | 0.8 s typical, 1.7 s slowest of 21 |
| Tasks in his own record | 13.5 s typical, 131 s for the slowest tenth |
| Market analysis in his own record | 114 s typical |
| Disk | 1,332 MB program environment, 451 MB voice models, 3,068 MB offline brain |

Not measured: long-run memory growth, camera cost, the figure's drawing cost.

**Hardware (estimates except the 8 GB row)**

| RAM | Expectation |
|---|---|
| 4 GB | Not advised. Junior alone uses about 0.5 to 0.7 GB; the offline brain (2.7 GB by your config) won't fit |
| 8 GB | Works on this laptop. The offline brain fits only with little else open |
| 16 GB | Recommended |
| 32 GB or a graphics card | Not needed; no graphics-card support was seen for the offline brain |

Suggested minimum: Windows 10 22H2, 4 threads, 8 GB, 6 GB free disk (3 GB without the offline brain), internet. Only Windows 10 on this laptop was tested.

## H. Compared with other products

Their columns come from public pages read today, not from tests. Blank-looking gaps mean the page didn't say.

| | AAT Junior (verified here) | [OpenAI Skydive](https://www.datastudios.org/post/chatgpt-skydive-vs-claude-computer-use-comparison) | [Jarvis AI Assistant](https://jarvis.institute/windows/) | [AskToby](https://prori.ai/products/asktoby--ee6110f8-150b-4e4f-8f56-20ed5391f0f9) | Open Interpreter | [OpenCode](https://opencode.ai/) |
|---|---|---|---|---|---|---|
| Price | Not for sale | Within ChatGPT Pro, from $100 a month | $24.99 once; own key or plan | $29.99 once; own free keys | Sources disagree | Free, open source |
| Live screen and voice | Yes, 0.8 s typical | Yes | Voice in beta; screenshots | Not mentioned | Limited | No |
| Controls the PC | Yes, unreliable on long jobs | Yes | Yes, with emergency stop | Not mentioned | Experimental (one source) | Code only |
| Free or own keys | Yes, free models only | No | Yes, 8 providers | Yes | Yes | Yes, 75+ providers |
| Local models | Own offline brain | No information | Ollama or built in | Ollama | Yes | Yes |
| Installer | None | Yes | Store and .exe, unsigned .exe | Not mentioned | | Yes |
| Asks before risky acts | Can be sidestepped | Pauses before sending or deleting | Yes, plus an "ask every time" mode | Not mentioned | | Permission rules |

**Your closest rival is Jarvis AI Assistant**, not Skydive: same idea, own keys, one payment of $24.99, already in the Microsoft Store. "Jarvis" is also a crowded name, so AAT Junior is the better choice.

**Real advantages:** live voice and screen on free keys; exact games and science tools; careful chart analysis with orders kept off; offline speech and brain; Nigerian English.

**Behind them:** installation, choice of models, consent, polish for strangers, and proven long jobs. I found no evidence that Junior beats Skydive at computer use. There was no side-by-side test.

## I. Commercial readiness

| Area | State |
|---|---|
| Installation | Fails for ordinary buyers: needs Python and a script |
| Windows versions | Only Windows 10 on one laptop shown; Windows 11 not tested |
| Licence keys, terms, privacy notice | None |
| Third-party licences | GPL parts must go, or the source must be offered. Ask a lawyer |
| Own-key safety | Plain-text file with correct permissions; wrong keys not caught |
| First run | A key card only |
| Updates and signing | None. SmartScreen will warn about an unsigned program |
| Support | Logs exist but contain personal text; not safe to ask customers for them yet |
| Documentation | The README is honest and good, but three safety and privacy claims are wrong today (see [5_CRITICAL_SECURITY.md](5_CRITICAL_SECURITY.md)) |
| Songs | Free ACE Music songs may not be used commercially ([terms](https://acemusic.ai/terms/)). Native singing exists, but is processed speech, not a singing model |

**What would cause refunds first:** can't install it; "capacity used up" on day one; free limits gone by midday; an action reported as done that wasn't.

**Positioning advice:** sell fewer things. "A voice assistant that works your Windows laptop with free AI keys" is clear. Games, dances, home screen, siren, Blender and songs add risk and support work without helping someone decide to buy. Put them in an optional pack or leave them out of version 1.

**Recommendation:** stop adding features. Fix R1-R6, then the first-hour problems, then package it, then let 10-20 other people use it.
