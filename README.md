# Midfloor

A voice agent for lift emergencies, in Hindi, English and the everyday mix of both. You call from the browser, Asha answers, and if someone is trapped a staff desk rings until a person joins the call.

This is a portfolio demo with made-up buildings and staff. **Never connect it to a real emergency line.**

## The idea

Asha talks. The backend decides. She can mishear, reply slowly or crash in the middle of a call, and the alert still reaches a person.

```mermaid
flowchart LR
  Caller[Caller's browser] <-- audio --> LK[LiveKit room]
  Staff[Staff desk] <-- audio --> LK
  LK <-- audio --> Asha[Asha: one process per call]
  Asha <--> AI[Deepgram, Gemini and Sarvam]
  Asha -- what was said, what to save --> API[Backend]
  LK -- joined, left --> API
  API <--> DB[(PostgreSQL: incidents, alerts, timers)]
  API -- live updates --> Caller
  API -- live updates --> Staff
```

## The page

One call button sits over a large lift floor dial, its needle stuck between 3 and 4. The left side of the dial moves with the caller's voice and the right side with Asha's. It turns red in an emergency, half grey if Asha stops, and green once a staff member joins. During a call the staff desk opens beside it.

**Watch a call** plays a written call through the same screens. It needs no microphone, backend or API keys, so the site still shows something if the servers are asleep.

## What it handles

| If this happens | Then |
|---|---|
| The AI misses "do log andar hain" | The backend also reads every caller sentence, and alerts staff itself |
| The AI says nobody is inside, but the caller said otherwise | Asha asks once more. Unless the caller clearly says no, staff are alerted |
| The AI says nobody is inside, but the caller never said so | It does not count. Asha asks again, and a second unclear answer alerts staff |
| A building name is misheard | Asha asks "Lotus Tower, right?" before saving it. In an emergency, staff see "Probably Lotus Tower" at once |
| The AI makes up a building | A building that nobody on the call mentioned is never saved |
| Staff join before Asha has all the details | She stays silent but keeps saving what the caller says |
| Asha crashes | The backend notices after 8 seconds of silence. Alerts keep going |
| The backend restarts | Timers are saved in the database. Overdue ones run at once |
| Two staff accept together | One wins, and the other sees who |
| Staff accept but never join, or leave a caller alone | The next person is alerted |
| Nobody answers | After two rounds, Asha tells the caller to ring 112 |
| Two people report the same lift | The reports are merged, and only one technician goes |

[docs/PLAN_REVIEW.md](docs/PLAN_REVIEW.md) explains why each rule exists.

## Run it on your computer

You need Docker, [uv](https://docs.astral.sh/uv/), Node 20 or newer, and API keys for Deepgram, Sarvam and Google Gemini. All start free.

1. Create `.env`: `python scripts/make_env.py`. Then fill in `DEEPGRAM_API_KEY` and `GOOGLE_API_KEY`.
2. Start everything: `python scripts/run_local.py`. Open http://localhost:3010 after about a minute. Add `--dev` while changing the website, so edits show at once (this uses more memory).

That command always uses the local LiveKit server, even if `.env` holds LiveKit Cloud keys. To start the parts yourself instead, keep the local LiveKit values from `.env.example` and:

1. On Windows, set `LIVEKIT_NODE_IP` in `.env` to the "vEthernet (WSL)" address from `ipconfig`. It can change after a restart. Without it, calls connect but carry no sound.
2. Start the database and a local LiveKit server: `docker compose up -d`
3. Start each part in its own terminal:

| Part | Folder | Command |
|---|---|---|
| Backend | `backend` | `uv run uvicorn app.main:app --port 8010 --host 0.0.0.0` |
| Asha | `agent` | `uv run python -m livekit.agents start main.py` |
| Web | `web` | `npm install`, then `npm run dev` |

Open http://localhost:3010. To talk as staff, press **Copy staff link** and open it on a second device or in another browser.

If you see "Too many demo sessions" while developing, raise `SESSIONS_PER_NETWORK_PER_DAY` and `DAILY_CALL_CAP` in `.env`.

LiveKit Cloud is for the live site. It reports who joined and left by calling your backend, and it cannot reach one on a home computer.

If replies stall for many seconds, your network may have broken IPv6. Set `FORCE_IPV4=true` in `.env`.

## Settings

| Variable | Needed | What it is |
|---|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | yes | Call rooms. The defaults match the local server |
| `DEEPGRAM_API_KEY` | yes | Listening, and the backup voice |
| `SARVAM_API_KEY` | yes | Asha's voice in Hindi and English. Not needed with `TTS_PROVIDER=deepgram` |
| `GOOGLE_API_KEY` | yes | Asha's thinking, on Gemini's free plan |
| `GROQ_API_KEY` | no | Free backup, used when Gemini fails or reaches its limit |
| `LLM_PROVIDER`, `LLM_BACKUP` | no | Change the model: `google`, `groq`, `anthropic` or `openai`. Each needs its own key |
| `GEMINI_MODEL`, `GEMINI_BACKUP_MODEL` | no | Gemini's first and second model |
| `SESSION_SECRET`, `AGENT_SERVICE_TOKEN`, `KEY_ENCRYPTION_KEY` | yes | Internal secrets, made by `make_env.py` |
| `DATABASE_URL` | yes | PostgreSQL. The default matches Docker |
| `TTS_PROVIDER` | no | `sarvam` (default) or `deepgram` for her voice |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | no | Paid models, used only if you choose them |

`.env.example` lists the limits and timer lengths too.

## Tests

| What | Folder | Command |
|---|---|---|
| Backend rules, access and the transcript check | `backend` | Once: `docker compose exec db createdb -U midfloor midfloor_test`. Then `uv run pytest` |
| Asha's behaviour | `agent` | `uv run pytest` |
| A full call through LiveKit, with free scripted AI | `agent` | Start `uv run python -m livekit.agents start tests/fake_worker.py`, then `uv run python tests/live_call.py`. Add `break` to kill Asha mid-call |
| A spoken call with the real speech and AI services | `agent` | With everything running: `uv run python tests/real_call.py`. Add `fault` for a call where nobody is trapped, `handover` for one where staff join early, or `english` for one where Asha hangs up once it is solved |
| 20 scripted calls with a real model | `agent` | `uv run python ../evals/run.py project --at-once 1 --pause 8` for the models Asha uses now, backups included (or `gemini`, `groq`, `claude`, `openai` for one alone) |
| Deepgram against Sarvam on 10 Hinglish sentences (needs both keys) | `agent` | `uv run python ../evals/voices.py speak`, or `listen` to transcribe your own recordings |
| The same 20 calls, free | `agent` | `uv run python ../evals/run.py perfect`, or `careless` for an AI that always says nobody is inside |

Every run except `perfect` updates the site's **Test results** page through `web/lib/results.json`. Rebuild the site to show it.

With the `careless` brain, the backend alone still gets all 12 emergencies to staff.

**Live demo:** https://midfloor.vercel.app. `.github/workflows/keep-awake.yml` keeps the backend awake from about 7:30 am to 12:30 am in India. Each run visits it every ten minutes for five hours, because GitHub often starts scheduled jobs late or skips them. Outside those hours it sleeps after 15 quiet minutes, so the first visit can take about a minute. LiveKit's free plan also stops Asha when no call is running, so the backend wakes her when someone opens the page. GitHub switches the job off after 60 days without a commit; turn it back on in the repository's Actions tab.

## Put it online

1. **Database:** create a PostgreSQL database, on Neon for example, and copy its URL.
2. **Backend:** deploy `backend/Dockerfile`, on Render for example, as **one** copy. Set the three `LIVEKIT_` values, the three internal secrets, `DATABASE_URL`, `TRUST_PROXY=true` and `WEB_ORIGINS=https://your-site`.
3. **LiveKit Cloud:** under Settings > Webhooks, add `https://your-backend/webhooks/livekit`.
4. **Asha:** in `agent`, run `lk agent create`. Give it `BACKEND_URL`, `AGENT_SERVICE_TOKEN`, `DEEPGRAM_API_KEY`, `SARVAM_API_KEY` and `GOOGLE_API_KEY`, plus `GROQ_API_KEY` if you use the backup.
5. **Web:** deploy `web` on Vercel with `NEXT_PUBLIC_API_URL=https://your-backend` and `NEXT_PUBLIC_SITE_URL=https://your-site`.

Make new keys for the live site, and never reuse the development ones.

## Known limits

- Free Gemini sometimes stalls for several seconds. Asha waits 2 seconds, then uses Groq, whose free plan allows about 100 requests a day for each of the two models used.
- Free AI plans have small daily limits, and Google may use free-plan text to improve its products. The page tells visitors this.
- On free hosting, the first call of the day can wait 20 seconds or more while Asha starts.
- After staff join, only the caller's side is transcribed.
- The backend must run as one copy, because live page updates are held in its memory. Calls, alerts and timers are in the database, so they survive a restart.
- The limit of sessions per visitor trusts the first address in `X-Forwarded-For`. Check that your host overwrites that header, or a visitor can fake it. The daily call limit applies either way.
- The 20 test calls are typed. They check decisions, not hearing.
- For a real lift company this would need real phone numbers, staff logins, phone and SMS alerts, a second region, and a safety review.
