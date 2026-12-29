"""One real call through LiveKit, the backend and the agent. Needs all three running.

    python tests/live_call.py            trapped call, staff join and leave
    python tests/live_call.py break      the agent is killed mid-call
    python tests/live_call.py alone      staff leave, then the agent is killed: someone new must be alerted
"""
import asyncio
import os
import sys
import time

import aiohttp
from livekit import rtc

API = os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")
began = time.monotonic()


def show(text):
    print(f"{time.monotonic() - began:5.1f}s  {text}", flush=True)


async def join(url, token, microphone=False):
    room = rtc.Room()
    await room.connect(url, token)
    if microphone:
        source = rtc.AudioSource(48000, 1)
        await room.local_participant.publish_track(
            rtc.LocalAudioTrack.create_audio_track("mic", source), rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))

        async def silence():
            while True:
                await source.capture_frame(rtc.AudioFrame(bytes(960), 48000, 1, 480))

        room.mic = asyncio.create_task(silence())
    return room


async def main(mode):
    async with aiohttp.ClientSession() as http:
        async def post(path, token=None, body=None):
            async with http.post(API + path, json=body or {}, headers={"Authorization": f"Bearer {token}"} if token else {}) as r:
                assert r.status == 200, (path, r.status, await r.text())
                return await r.json()

        session = await post("/sessions")
        me = session["token"]

        async def until(what, test, seconds=30):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                async with http.get(API + "/state", headers={"Authorization": f"Bearer {me}"}) as r:
                    state = await r.json()
                if test(state):
                    show(f"OK    {what}")
                    return state
                await asyncio.sleep(0.2)
            show(f"FAIL  {what}")
            for e in state["events"]:
                print("       ", e["type"], e["details"])
            sys.exit(1)

        def has(kind):
            return lambda s: any(e["type"] == kind for e in s["events"])

        call = await post("/calls", me)
        room = await join(call["url"], call["token"], microphone=True)
        await until("agent joined the room", has("agent_joined"))
        await until("Asha's greeting is in the transcript", lambda s: any(t["role"] == "asha" for t in s["turns"]))
        state = await until("trapped report raised a staff alert", has("staff_alerted"))
        if mode == "break":
            await post(f"/calls/{call['call_id']}/break", me)
            show("      Break it pressed")
            state = await until("backend noticed the agent is gone", has("agent_lost"))
            assert state["alerts"][0]["status"] == "open", state["alerts"]
            await until("alert went on to the next person", lambda s: len(s["alerts"]) > 1)
        else:
            state = await until("location saved and technician offered", has("technician_offered"))
            assert (state["incidents"][0]["building"], state["incidents"][0]["lift"]) == ("Lotus Tower", "1")
            alert = next(a for a in state["alerts"] if a["status"] == "open")
            await post(f"/alerts/{alert['id']}/accept", session["staff_token"])
            ticket = await post(f"/calls/{call['call_id']}/staff-token", session["staff_token"])
            staff = await join(ticket["url"], ticket["token"])
            await until("LiveKit's webhook reported that staff joined", has("staff_joined"))
            await until("Asha went quiet", lambda s: s["calls"][0]["agent_state"] == "quiet")
            await staff.disconnect()
            await until("Asha came back after staff left", lambda s: s["calls"][0]["agent_state"] == "live")
            await until("reply delay was measured", has("reply_delay"))
            if mode == "alone":
                await post(f"/calls/{call['call_id']}/break", me)
                show("      Break it pressed")
                await until("someone new was alerted for the lone caller", lambda s: has("caller_alone")(s) and any(a["status"] == "open" for a in s["alerts"]))
        room.mic.cancel()
        await room.disconnect()
        state = await until("call ended when the caller left", lambda s: s["calls"][0]["state"] == "ended")
        print("       summary:", state["calls"][0]["summary"])


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "handover"))
