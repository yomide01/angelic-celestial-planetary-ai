# AI orchestration and memory: code review and offline experiments

Date: 26 Dec 2026. Commit reviewed: `1a893df`. Read-only: nothing in the project was changed except this file, the running app was not touched, no real API quota was used.

**CONFIRMED** = I ran it offline or traced it line by line. **POTENTIAL** = follows from the code, not reproduced.
Severity: P0 data loss/unsafe, P1 fix before selling, P2 should fix, P3 minor.

## Method and coverage

- The real router code ran against a fake HTTP server on localhost (29 scenarios, plus a separate test of the request pool). The real `when.py`, `Scheduler`, memory and lessons code ran on throwaway data in a scratch folder.
- **Read in full:** config.yaml; `jarvis/` agent, brains, model_watch, local_brain, memory, memory_vault, lessons, instant, net, config, util, mind, everyday; `core/` orchestrator, models, effort, tasks_db, runtime, scheduler, when; `tools/` `__init__`, orchestration, subagents, helpers, memory_tools, productivity.
- **Read in part:** `hud/app.py` (worker, answer, reminder, key and shutdown sections only). `local_tools.py` was skimmed by its outline only.
- **Not opened:** `scripts/bench_models.py`, `live.py`, `initiative.py`, `core/policy.py`, `core/redact.py`.
- **Not tested:** real providers' behaviour, the local model's answers, real sleep/wake of the laptop, two Windows accounts, the panel itself.

## 1. How a request travels

1. `hud/app.py` puts the text on the `jobs` queue; `_worker` calls `_answer` (1774), which calls `Agent.handle` (agent.py:899).
2. `instant.py` answers simple requests by regex, without a model.
3. Tool groups are chosen by regex; corrections and facts are learned from the text by regex; a task row is created or an interrupted one resumed.
4. If a regex says the job is big, the planner role writes a plan.
5. Loop: `router.complete()` -> tool calls -> policy/confirmation -> `runtime.execute` -> results back to the model (30 steps a round, up to 400 rounds or 24 h).
6. Code-based truth checks run on the reply, then a different model verifies it (up to 3 tries, 1 fix round).
7. The finished reply is spoken and stored in memory.

## 2. Answers to the audit questions

| Question | Finding |
|---|---|
| Providers | NVIDIA (main), Groq, OpenRouter, Gemini, SambaNova (optional); helpers on Gemini, Groq, NVIDIA; offline Qwen3.5-4B through llama.cpp |
| Paid models | Refused in code (`is_free`, brains.py:35). A customer with a paid OpenAI, Anthropic or OpenRouter plan cannot use it |
| Tool calling | Needed from every brain. Checked for OpenRouter only (model_watch.py:109-111) |
| Vision | Declared per brain in config; main NVIDIA brain is `vision: false`, so screenshots go to others |
| Streaming | **Not used** for online brains (`_call`, brains.py:901-971): the user waits for the whole reply |
| Context limits | Prompt budgets: NVIDIA 60k, Groq 5.6k, OpenRouter 40k, Gemini 200k, local 6,144 context. Tokens are estimated at 3.5 chars with a learned correction |
| Keys | One key per provider, in `.env` or the key page. No slots and **no key rotation**. Free capacity is stretched with several models per provider, not several keys |
| Key check | Shape only. See finding 3 |
| Removing a key | Not possible in the panel: empty values are skipped (app.py:2225) |
| Ollama | Not supported; only its own llama-server |
| Model choice | Rule-based: regex scores, 30-day benchmark blend, config roles, quota and latency arithmetic. The user can pin a brain |
| Task-specific models | Yes: planner, executor, coder, verifier, vision, fast roles |
| Stop | Returns to the user in under 0.5 s, but the HTTP request is not aborted. Process trees are killed; other tool threads may finish in the background, and it says so |
| Duplicate tools from racing | No: only the winning reply is acted on. The loser costs quota |
| Context trimming | Oldest history dropped, long results cut, handover note to the next model, only the latest screenshot kept |
| After a restart | Tasks resumable by "continue" for 24 h; reminders, brain rests, usage and pinned brain kept; last 16 messages reloaded |
| Memory search | Keyword/stem plus a small synonym table. Not semantic |

## 3. Simulated provider failures

b0 = first brain, b1 = healthy second brain. Client timeout 30 s unless noted.

| Failure | What the router did | User gets |
|---|---|---|
| 429, retry-after 20 | b1 asked; b0 rests exactly 20 s; 2 requests | Answer, 0.3 s |
| 429, no retry-after | b0 rests 60 s, doubling | Answer, 0.2 s |
| 429, daily limit | b0 rests 60 min | Answer, 0.3 s |
| 429 once (retry-after 3), only one provider | Waits, same brain again | Answer, 3.4 s |
| 401 | b0 disabled, notice "API key rejected" | Answer, 0.3 s |
| 401, two sister models on the same key | Each sister asked: 3 wasted requests, 3 notices | Answer |
| 402 no credit | b0 rests 30 s as "unknown error", tried again later | Answer; never told about billing |
| 403 moderation refusal | b0 **disabled as "API key rejected"** | Answer; b0 lost until restart or key save |
| 500 / 503 | b0 rests 30 s / 90 s | Answer at once |
| Connection refused | b0 rests 6 s | Answer, 2.0 s |
| Timeout (client 4 s) | b0 rests 180 s | Answer, 4.0 s |
| b0 takes 20 s | b1 asked at 12 s; b0's request runs on to 20 s | Answer, 12.0 s |
| b0 15 s, b1 6 s | b1 asked at 12 s, b0 wins | Answer, 15.0 s; b1's reply wasted |
| Context too large (400/413) | b0 skipped for this request | Answer at once |
| Empty reply, or HTML with status 200 | b1 asked | Answer |
| **Malformed JSON, status 200** | **JSONDecodeError escapes; b1 never asked** | "Sorry, something went wrong: Unterminated string..." |
| **`message: null`, status 200** | **AttributeError escapes; b1 never asked** | "Sorry, something went wrong: ..." |
| Malformed tool arguments | No tool run; error returned to the model | Model tries again |
| Stop at 2 s of a 10 s request | Returns at 2.0 s; server still finishes at 10 s | "Okay, I stopped." |
| 16 slow requests stopped, then a new question | New question waits for a free worker | **Answer after 24.2 s** (normally about 0.3 s) |
| All 500/503 | 8 requests over 91 s | "I can't think right now ... Try again in about 1m." |
| All connection refused | 45 s of retries | "free AI capacity is used up ..." (wrong cause) |
| All 429, no retry-after | 4 requests, 60.5 s | "capacity used up ... about 1m" |
| Context too large on all | Fails at once | "capacity is used up or overloaded" (wrong cause) |
| All daily quotas used | Immediate | "My online capacity for today is used up" (true) |
| **All keys rejected** | Immediate | **"My online capacity for today is used up"** (false) |
| **No keys at all** | 0 requests | **Same false message** |

The scenarios without a local model installed show these messages. With the offline model installed, the same "all used up" path hands over to it instead.

## 4. Findings

### P1

**1. A garbled provider reply escapes the failover. CONFIRMED (run).** brains.py:1103 catches only `openai.APIError, EmptyResponse, TooLarge, NoRoom`.
Scenario: a proxy or overloaded provider sends a cut-off body with status 200. The user sees a raw Python error while a healthy brain sits idle.
Fix: catch `Exception` around `fut.result()`, treat it as a bad reply, rest that brain, ask the next.
Note: I found no router case of this in the current hud.log files, so it is a proven hole, not an observed incident.

**2. A new customer with no key, or wrong keys, is told the daily capacity is used up. CONFIRMED (run).** `spent_today()` returns `all([])`, which is True when no brain is enabled (brains.py:617-631, used at 1046).
Scenario: first launch without keys; the customer waits until tomorrow and nothing changes. A refund request.
Fix: return False for an empty list, and give "no key" and "key rejected" their own messages with a link to the key page.

**3. The key page can say "Connected" for a wrong key. CONFIRMED (traced; key-listing step run with a refused listing).** `save_keys` (app.py:2214-2250) checks only the shape. `resolve` then swallows a failed listing for a pinned model and keeps it (model_watch.py:217-225); with a fresh cache it asks nothing at all (213-215). The OpenRouter list is public (103), and its key call ignores errors (189).
Fix: after saving, make one authenticated call per provider and show accepted / rejected / could not check.

**4. Some times are silently misread. CONFIRMED (run).** `core/when.py`, see section 5.
Worst cases: "in 1h45m" gives 5 minutes from now; "2h15m" gives 5 minutes; "tomorrow at half past 6" gives 09:00; "in 3 days at 9am" drops the 9am; time zones are ignored.
Whether the user hears the wrong time depends on the model repeating it back.
Fix: reject any text with unparsed leftovers instead of guessing; add these phrases as tests.

**5. A one-off reminder more than 24 h late disappears without a word. CONFIRMED (run).** scheduler.py:131-139 only sets `missed`.
Scenario: laptop off from Friday evening to Sunday; Saturday's 09:00 reminder is never mentioned. README line 142 promises missed reminders are told at the next start.
Fix: include them in the "while I was off" announcement.

**6. Alarms do not wake a sleeping laptop, and late ones do not ring. CONFIRMED (traced).** No wake timer exists in the code. An alarm over 90 s late is only announced (app.py:1844). In the test, 5 minutes of sleep was enough to mark it missed.
Fix: use a Windows wake timer or Task Scheduler, ring late alarms for a sensible window, and state the limit in the product text.

### P2

**7. A timed-out tool can still act, and a retry can then act twice. CONFIRMED (run) for the late effect; POTENTIAL for the double send.** `runtime.execute` returned `timeout` at 1 s and the side effect happened at 2.5 s (runtime.py:100-140). The real log has 3 tool timeouts among 1,615 actions.
Fix: mark side-effect tools as "outcome unknown: check before retrying"; use idempotency keys where possible.

**8. The same action twice in one reply runs twice. CONFIRMED (run with a stub) at `_run_calls`, agent.py:834-862.** Two identical `gmail_send` calls both reached `run_tool`. Policy and confirmation happen inside `run_tool`, so a user could still refuse the second.
Fix: drop identical side-effect calls within one reply.

**9. Stopped requests hold the 16-worker pool. CONFIRMED (run).** brains.py:32, 1073. After 16 abandoned slow requests a new question took 24.2 s. This is an extreme case, but each stop also wastes free quota.
Fix: stream and close the response on cancel, or close the client's connection.

**10. A 403 moderation refusal disables the provider as a bad key. CONFIRMED (run).** brains.py:500. The daily refresh skips disabled brains (model_watch.py:197).
Fix: only 401, or a 403 whose text mentions the key, should disable; retry after some hours.

**11. Remembered facts can be invisible. CONFIRMED (run).** The prompt shows 25 profile facts, 8 on small models (agent.py:408), but the recall block leaves out the top 40 (agent.py:444-445). Facts 26-40 (9-40 on small models) reach the model by neither route, even when asked about directly.
Fix: exclude only the facts actually shown.

**12. Recall misses ordinary paraphrases. CONFIRMED (run).** With matching facts stored, "what foods should I avoid", "what car do I own", "who are my siblings" and "when do I work out" found nothing; "am I allergic to anything" and "toyota" worked. Small memories are partly protected because profile facts are always in the prompt.
Fix: a small local embedding index, or let the model expand the search words.

**13. Contradictions pile up. CONFIRMED (run).** "prefers dark mode" and "prefers light mode" both stay; so do "lives in Lagos" and "moved to Abuja", and "drinks coffee" and "no longer drinks coffee". Only keyed facts learned by regex are replaced (memory.py:219-249).
Fix: compare new facts with similar old ones and replace; store and show dates.

**14. Casual remarks become permanent rules or odd facts. CONFIRMED (run).** lessons.py:29 stored "Never mind, just open Chrome please" and "Always on time, that is my dad" as rules. memory learned "Business: failing", "Level: 300" and "Works at Python daily".
Fix: exclude "never mind", require an instruction verb, and confirm before saving.

**15. A locked memory file stops the start. CONFIRMED (run).** If another program holds the vault, `open_shared` raises `PermissionError` (memory_vault.py:822-842 catches only `VaultBusy` and `VaultError`), though its text says "It always opens". Data was intact once released.
Fix: retry for a few seconds, then use the existing "aside" path.

**16. A crash while showing a reminder loses it. CONFIRMED (run).** The item is marked `fired` before `on_fire` runs (scheduler.py:110-124); an error is only logged.
Fix: mark it delivered afterwards, or put it back on failure.

**17. "Encrypted memory" is only part of the story. CONFIRMED (traced).** Requests, results and actions (redacted, up to 4,000 characters) are kept in plain `tasks.db`, plus `audit.log`. `forget` clears the vault and tasks.db but not lessons.json, audit.log, hud.log or schedule.db (memory_tools.py:134-151); it does mention that the log may still name it. API keys are plain text in `.env`.
Fix: encrypt or prune these, extend `forget`, and word the claim accurately.

**18. No streaming. CONFIRMED (traced).** Long answers are silent until complete, and a slow brain gets company only after 12 s by default (6 s for one that is normally quick).
Fix: stream at least the final text to screen and voice.

### P3

- **19. tasks.db and audit.log are never pruned. CONFIRMED (traced).** Now 893 KB and 975 KB. tasks.db holds 517 tasks and 1,615 actions from 4.6 days, about 70 MB a year at this pace. hud.log does rotate.
- **20. Repeating tasks pile up. CONFIRMED (run) at the scheduler.** An every-minute task fired 180 times in 3 simulated hours with nobody taking them; the app's `jobs` queue has no limit.
- **21. Snoozing before it rings moves a daily reminder for good. CONFIRMED (run).** 06:25 became 06:55 the next day too.
- **22. Error during shutdown. CONFIRMED in hud.log, 26 Dec 03:44:41.** The home screen asked for the agenda after the scheduler had closed: `'NoneType' object has no attribute 'execute'` (scheduler.py:69 after 205). It appeared right after "quitting"; no harm seen.
- **23. A rejected key is tried once per sister model. CONFIRMED (run).** Disable every brain that shares the key.
- **24. 402 is "unknown error". CONFIRMED (run).** Tell the user the account has no credit.
- **25. Old rests return after a new key. CONFIRMED (run).** In the same session the new key works; after a restart the brain was resting 1h59m from the old key's quota. Clear saved rests when a key changes.
- **26. `save_keys` swaps the brain list while a request may be running. POTENTIAL.** app.py:2244.
- **27. Two Windows users sharing one folder. POTENTIAL.** The vault is tied to the Windows account, so the second user's start sets the first user's vault aside; tasks, lessons and schedule are shared. Store data per user in `%LOCALAPPDATA%`.
- **28. A quick side question during a job is recorded under that job. POTENTIAL.** Its actions could count as evidence for the wrong task.

## 5. Dates, times and the scheduler

Tested with "now" = Wednesday 30 Dec 2026, 14:10; about 75 phrases.

**Right:** in 10 minutes, in an hour and a half, 90s, in 2 minutes and 30 seconds, 6:30pm, 18:45, at 5 tomorrow, tomorrow morning/evening, tonight, noon, at 3 in the afternoon, quarter past 9 am, friday 3pm, the 31st, 31/12, 5 january, 24/12 (next year), in a week, every monday, 730pm, 0700. Bare "10" and "later" correctly ask back; past times are refused by the reminder tool.

**Silently wrong:**

| Said | Understood | Expected |
|---|---|---|
| in 1h45m | today 14:15 | 15:55 ("in 1h 45m" with a space works) |
| 2h15m | today 14:15 | 16:25 |
| in 1h30m, in 1hr20min | 14:10, now (tool says it has passed) | 15:40, 15:30 |
| tomorrow at half past 6 | 09:00 tomorrow | 06:30 or a question |
| in 3 days at 9am | 14:10 in 3 days | 09:00 |
| at 5 (said 14:10) | 05:00 tomorrow | 17:00 or a question |
| wednesday 4pm (said Wednesday 14:10) | a week later | today 16:00 |
| 3pm EST, 8am london time, ISO with Z or offset | local time | converted or refused |
| quarter to 8 pm | 20:00 | 19:45 |
| 10 to 5pm | 17:00 | 16:50 |
| in -5 minutes | in 5 minutes | refused |
| monday and thursday | Monday only | both or refused |

**Not understood (says so):** next month, in 2 months, end of the month, half past six, at half past 6, seven o'clock, 5 in the evening, in the morning, 29 february.

**Repeats:** hourly, daily, weekdays, weekly and every N minutes/hours work. "every day", "every monday", monthly, yearly, every 2 days and weekends are refused.

**Scheduler:**

| Test | Result |
|---|---|
| Daily, after 3-5 days off | Next occurrence correct |
| Weekdays, from Friday | Monday, correct |
| Task 20 h late | Carried out late, as "missed" |
| One-off reminder 25 h late | Marked `missed`, not announced |
| Alarm slept through (5 min, 30 h) | Fired as "missed" on waking |
| `on_fire` raises | Lost: status `fired` |
| App closed | Nothing fires; it warns once before quitting (everyday.py:154) |

## 6. Memory under damage and load

| Test (61 messages, 1 fact) | Result |
|---|---|
| Flipped bit in a message block | 60 messages of that block unreadable, fact kept |
| Damaged header | Everything recovered through `memory.key` |
| File cut in half | 1 message, 0 facts |
| Tail cut (power loss) | Only the last record lost |
| Empty file | 1 message, 0 facts |
| Held by another program | Start raises PermissionError; data intact afterwards |
| 20,000 messages | Merged in 3.8 s, 118 KB; first search 0.09 s, later 0.05 s |

Every damage case kept a copy of the damaged file and prepared a plain message. There is no automatic older backup to fall back on when the main file is truly damaged; the owner's own passphrase backup is the only way back.

## 7. What the real logs show (counts only, since 21 Dec)

- Router failures: daily quota 329, server 221, too large 179, rate limit 172, network 114, slow 59, minute limit 54, bad request 15, empty 13, model gone 2, rejected key 0.
- A second brain was asked because the first was slow 582 times; every brain was unavailable 24 times; the agent failed outright 4 times.
- Tasks: 426 done, 61 cancelled, 11 incomplete, 9 failed, 6 interrupted, 4 dismissed. "Done" is the app's own status, not independently checked.
- Actions: 1,446 ok, 145 errors, 14 cancelled, 4 denied, 3 refused, 3 timeouts.

Quota pressure is the normal state with a single user. Every customer would need their own free keys, and the product's reliability rests on free tiers that can change.

## 8. Strengths

- Failover for ordinary errors (429, 401, 5xx, timeouts, refused connections, empty replies) is quick and correct, and `retry-after` is followed exactly.
- Quota use is tracked per provider before asking and survives restarts.
- Racing never runs a tool twice.
- A second model checks finished work, and plain code checks for false claims, invented prices and unverified code.
- Interrupted jobs can be continued; stopping is reported honestly.
- The memory vault is encrypted and authenticated, survives a power cut with one record lost, and never overwrites a damaged file.
- Secrets are masked before being sent to models or written to disk.
- Ambiguous bare times are asked about instead of guessed.

## 9. Suggested order of work

1. Findings 1, 2 and 3: small changes, and they decide a customer's first hour.
2. Findings 4, 5, 6 and 16: reminders must be trustworthy.
3. Findings 7 and 8 before promoting email or message sending.
4. Findings 11 to 15 for memory quality.
5. Keep the fake-server scenarios and the time phrases as automated regression tests; neither needs the desktop, a key or the internet.
