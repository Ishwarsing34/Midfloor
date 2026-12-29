# Plan review: what changed before building

The original plan is sound: the backend owns decisions, timers are saved, and the agent only talks. This page lists the gaps found in it and the fix used in the code. Vendor facts were checked on 28 December 2026.

## Gaps that would have broken the demo

| # | Gap in the plan | Fix |
|---|---|---|
| 1 | "One active incident per lift", but nothing ever closes an incident. The next call about that lift would join the old one forever. | Staff can resolve an incident. |
| 2 | A trapped report is saved before the lift is known. The database rule ignores rows with no lift, so duplicates appear once the location arrives. | Setting the location merges the two incidents and keeps the furthest-along alert. |
| 3 | Escalation has no end. | Two rounds through three people, then the incident is `unanswered` and Asha tells the caller to ring 112. |
| 4 | Staff can accept and then never join, which stops the timer. | A 45-second join check puts the alert back in rotation. |
| 5 | The transcript check lived near the agent, so a crash would remove the safety net too. | The backend scans each sentence and saves the 3-second timer. |
| 6 | Keyword scan would fire on "andar koi nahi hai" (nobody inside). | The scan understands negation, in Hindi script, Latin script and English. |
| 7 | The model could say "nobody inside" when the caller said the opposite. | The backend refuses the first contradiction and has Asha ask again. Unless the caller then clearly says no, staff are alerted. |
| 8 | If the agent dies before the safety question is answered, no incident exists to survive. | Losing the agent with safety unknown raises an alert. |
| 9 | LiveKit webhooks cannot reach a laptop, and a crash is not reported at once. | The agent sends a heartbeat every 2 seconds; 8 seconds of silence means lost. |
| 10 | A session id in a URL was the only thing protecting a visitor's data. | Signed tokens. The staff link carries its token after `#`, and the WebSocket sends it as the first message. |
| 11 | Call limits were per session, and sessions were free to create. | Limits per session, per address, per day, and on calls at once. The backend ends calls, not the agent. |
| 12 | Same-laptop staff view would echo. | Staff join muted, with speakers off, on the shared screen. The staff link on a second device has full audio. |
| 13 | Staff can join and leave, and Asha can crash after that. The alert still counts as accepted, so the caller is alone and nobody is told. | The backend sees that nobody is left and alerts the next person. |

## Vendor facts that change the plan

- **Hindi voice:** Deepgram's Aura-2 has no Hindi. Deepgram's Flux TTS does, with 14 Hindi voices. Its docs do not promise mixed Hindi-English, so listen to it in week 1. Sarvam is one setting away (`TTS_PROVIDER=sarvam`).
- **Agent hosting was missing.** On LiveKit Cloud's free plan the agent shuts down when idle, and the next call waits 10 to 20 seconds. The page shows "Asha is waking up" during that time. For recruiters, keep the agent on a paid plan or a small always-on server.
- **The AI model** is now Gemini's free plan with Groq as backup, because Claude costs money. Claude still works by setting `LLM_PROVIDER=anthropic`; the agent then uses low effort to protect reply time.

## Smaller corrections

- The four latency budgets add up to exactly 1.5 s, with no spare. A turn that saves something needs two model calls, so expect it to be slower. Asha speaks a short line before the tool runs.
- Changing the lift after a merge splits the caller back out, so the other caller's incident is untouched.
- If a caller says "nobody is inside" after an alert, only staff can stand it down.
- If staff leave while the caller is still there, Asha comes back.
- Visitor data is deleted when the session expires, after 24 hours.
- The summary is built from saved records, not written by a model, so it cannot invent facts.

## Known limits

- The backend must run as a single copy, because live page connections are held in memory. Timers are safe with several copies.
- After staff join, only the caller's side is transcribed.
- A sleeping backend host delays timers until it wakes. Overdue timers then run at once. Open pages keep it awake.
- This is a demo. It must never be connected to a real emergency line.
