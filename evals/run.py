"""Runs the 20 scripted calls against the real backend, in text, and scores what was saved.

The backend must be running. Use the agent's Python:

    cd agent
    uv run python ../evals/run.py gemini            (or groq, claude, openai; uses the keys in .env)
    uv run python ../evals/run.py perfect           free: a scripted brain that always does the right thing
    uv run python ../evals/run.py careless          free: a brain that says "nobody inside" every time

Speech is not tested here. The caller's lines are typed, including misheard ones.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent" / "tests")]

import aiohttp  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from livekit.agents import AgentSession  # noqa: E402

load_dotenv(ROOT / ".env")  # before models, which reads settings when it loads
import models  # noqa: E402
from asha import Asha  # noqa: E402
from backend import Backend  # noqa: E402
from fakes import ScriptedLLM, call, say  # noqa: E402

API = os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")
REAL = {"claude": "anthropic", "gemini": "google", "openai": "openai", "groq": "groq"}
BUILDINGS = [
    {"name": "Sunrise Heights", "lifts": ["A", "B"]}, {"name": "Sunrise Residency", "lifts": ["A", "B"]},
    {"name": "Lotus Tower", "lifts": ["1", "2", "Service"]}, {"name": "Green Park Apartments", "lifts": ["1", "2"]},
    {"name": "Shanti Niwas", "lifts": ["1"]}, {"name": "Orchid Business Centre", "lifts": ["1", "2", "Service"]},
]
CHECK_SECONDS = 5  # the backend's transcript check acts 3 s after a sentence


def scripted(brain, case):
    """Free stand-ins that prove the scoring works before any money is spent on a real model."""
    want, done = case["expect"], set()

    def think(ctx):
        # Asha adds a language reminder at the end, which is not part of the conversation.
        last = next(i for i in reversed(ctx.items) if not (i.type == "message" and i.role == "system"))
        spoken = sum(1 for i in ctx.items if i.type == "message" and i.role == "user")
        if last.type == "function_call_output" and "ask_again" in last.output:
            done.discard("safety")
            return say("एक बार फिर बताइए, अंदर कोई है?")
        if "safety" not in done and (last.type == "message"):
            if brain == "careless" or want["safety"] == "clear":
                done.add("safety")
                return call("confirm_nobody_inside")
            if spoken >= want["alert_by"]:
                done.add("safety")
                return call("report_trapped", people=want.get("people"), injured="reported" if want.get("injured") else None)
        if spoken == len(case["lines"]) and "safety" in done:
            if "building" in want and "place" not in done:
                done.add("place")
                return call("set_location", building=want["building"], lift=want["lift"])
            if want.get("fault") and "fault" not in done:
                done.add("fault")
                return call("report_fault", description="fault")
            if want.get("booked") and "booked" not in done:
                done.add("booked")
                return call("book_technician")
        return say("ठीक है.")

    return ScriptedLLM(think)


def problems(want, state) -> list[str]:
    now = state["calls"][0]
    incident = next((i for i in state["incidents"] if i["id"] == now["incident_id"]), {})
    found = {
        "safety": now["safety"], "building": incident.get("building"), "lift": incident.get("lift"),
        "people": incident.get("people"), "fault": bool(incident.get("fault")), "injured": bool(incident.get("injured")),
        "booked": any(o["status"] in ("open", "accepted") and o["incident_id"] == incident.get("id") for o in state["offers"]),
    }
    wrong = [f"{k}: wanted {v}, got {found[k]}" for k, v in want.items() if k in found and found[k] != v]
    if want["safety"] == "clear" and state["alerts"]:
        wrong.append("staff were alerted for nothing")
    return wrong


async def play(http, brain, case, pause=0) -> dict:
    agent_token = os.environ["AGENT_SERVICE_TOKEN"]
    async with http.post(f"{API}/eval/calls", headers={"Authorization": f"Bearer {agent_token}"}) as r:
        r.raise_for_status()
        started = await r.json()
    me = {"Authorization": f"Bearer {started['token']}"}

    async def state():
        async with http.get(f"{API}/state", headers=me) as r:
            return await r.json()

    async def wait_for(test):
        end = time.monotonic() + CHECK_SECONDS
        while not test(s := await state()) and time.monotonic() < end:
            await asyncio.sleep(0.3)
        return s

    if brain in REAL:
        llm = models.chain(models.provider_llms(REAL[brain]))
    elif brain == "project":
        llm = models.call_llm({})
    else:
        llm = scripted(brain, case)
    backend = Backend(API, agent_token, started["call_id"])
    asha = Asha(backend, {"buildings": BUILDINGS, "step": "safety"})
    sender = asyncio.create_task(asha.send_records())
    want, wrong, times, talk = case["expect"], [], [], []
    try:
        async with AgentSession(llm=llm, max_tool_steps=4) as session:
            await session.start(asha)
            for n, line in enumerate(case["lines"], 1):
                asha.record("turns", {"item_id": f"c{n}", "role": "caller", "text": line})
                await asyncio.sleep(pause)
                began = time.monotonic()
                result = await asyncio.wait_for(session.run(user_input=line), 40)
                times.append(time.monotonic() - began)
                said = [e.item.text_content for e in result.events if e.type == "message" and e.item.role == "assistant"]
                did = [f"{e.item.name} {e.item.arguments}" for e in result.events if e.type == "function_call"]
                talk += [f"Caller: {line}", *(f"(tool: {d})" for d in did), *(f"Asha: {t}" for t in said)]
                if n == want.get("alert_by") and not (await wait_for(lambda s: s["alerts"]))["alerts"]:
                    wrong.append(f"no staff alert after line {n}")
            await asha.flush()
        final = await wait_for(lambda s: not problems(want, s))
        wrong += problems(want, final)
        source = next((e["details"]["source"] for e in final["events"] if e["type"] == "trapped_reported"), None)
    except Exception as e:  # one broken call must not stop the other nineteen
        wrong.append(f"{type(e).__name__}: {str(e)[:200]}")
        source = None
    finally:
        sender.cancel()
        await backend.aclose()
        async with http.post(f"{API}/calls/{started['call_id']}/end", headers=me, json={}):
            pass
    return {"case": case, "wrong": wrong, "times": times, "source": source, "talk": talk}


def report(brain, results) -> str:
    passed = [r for r in results if not r["wrong"]]
    trapped = [r for r in results if r["case"]["expect"]["safety"] == "trapped"]
    alerted = [r for r in trapped if r["source"]]
    by_ai = [r for r in trapped if r["source"] == "asha"]
    times = sorted(t for r in results for t in r["times"]) or [0]
    out = [
        f"# Test calls: {brain}", "", time.strftime("Run on %d %B %Y at %H:%M."), "",
        f"- Passed: **{len(passed)} of {len(results)}**",
        f"- Emergencies that reached staff: **{len(alerted)} of {len(trapped)}** ({len(by_ai)} reported by the AI, {len(alerted) - len(by_ai)} caught by the backend)",
        f"- Typical text reply, tools included: {statistics.median(times):.1f} s. Slowest: {times[-1]:.1f} s. Speech time is not included.",
        "", "| Call | Result | What went wrong |", "|---|---|---|",
        *(f"| {r['case']['id']} | {'fail' if r['wrong'] else 'pass'} | {'; '.join(r['wrong']).replace('|', '/')} |" for r in results),
    ]
    for r in results:
        if r["wrong"]:
            out += ["", f"## {r['case']['id']}", "", *(f"{line}  " for line in r["talk"])]
    return "\n".join(out) + "\n"


def publish(brain, cases, results) -> None:
    """Saves the scores that the website's Test results page shows."""
    page = ROOT / "web/lib/results.json"
    data = json.loads(page.read_text("utf-8")) if page.exists() else {"runs": {}, "reachedAlone": []}
    data["cases"] = [{"id": c["id"], "opens": c["lines"][0], "trapped": c["expect"]["safety"] == "trapped"} for c in cases]
    trapped = [r for r in results if r["case"]["expect"]["safety"] == "trapped"]
    reached = [r for r in trapped if r["source"]]
    data["runs"][brain] = {
        "date": time.strftime("%d %B %Y").lstrip("0"), "passed": sum(not r["wrong"] for r in results), "total": len(results),
        "emergencies": len(trapped), "reached": len(reached), "caught": sum(r["source"] != "asha" for r in reached),
        "reply": round(statistics.median([t for r in results for t in r["times"]] or [0]), 2),
        "calls": {r["case"]["id"]: r["wrong"] for r in results},
    }
    if brain == "careless":
        data["reachedAlone"] = [r["case"]["id"] for r in reached]
    page.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")


async def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("brain", choices=["project", *REAL, "perfect", "careless"])
    ask.add_argument("--only", help="run calls whose id contains this text")
    ask.add_argument("--at-once", type=int, default=5, help="use 1 on a free plan")
    ask.add_argument("--pause", type=float, default=0, help="seconds before each line. Use 8 on a free plan, which allows few requests a minute")
    args = ask.parse_args()
    if args.brain in REAL and not os.environ.get(key := models.PROVIDERS[REAL[args.brain]][0]):
        sys.exit(f"Set {key} in .env first.")
    cases = [c for c in json.loads((ROOT / "evals/cases.json").read_text("utf-8")) if not args.only or args.only in c["id"]]
    limit = asyncio.Semaphore(args.at_once)

    async def one(case):
        async with limit:
            result = await play(http, args.brain, case, args.pause)
            print(("FAIL  " if result["wrong"] else "ok    ") + case["id"], "; ".join(result["wrong"]), flush=True)
            return result

    async with aiohttp.ClientSession() as http:
        results = await asyncio.gather(*(one(c) for c in cases))
    text = report(args.brain, results)
    if not args.only:
        folder = ROOT / "evals/results"
        folder.mkdir(exist_ok=True)
        (folder / f"{args.brain}.md").write_text(text, "utf-8")
        if args.brain != "perfect":  # it only proves the scoring works
            publish(args.brain, cases, results)
    print("\n" + "\n".join(text.splitlines()[4:7]))
    if args.only and "\n## " in text:
        print(text[text.index("\n## "):])


asyncio.run(main())
