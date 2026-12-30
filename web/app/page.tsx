"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { Bar, Ground } from "@/components/Bar";
import { CallerPanel } from "@/components/CallerPanel";
import { Dial, moodOf } from "@/components/Dial";
import { Sample } from "@/components/Sample";
import { Speed } from "@/components/Speed";
import { StaffPanel } from "@/components/StaffPanel";
import { SystemView } from "@/components/SystemView";
import { useLive, useSession } from "@/lib/api";
import { useReplay } from "@/lib/replay";
import results from "@/lib/results.json";
import speed from "@/lib/speed.json";
import type { Call, State } from "@/lib/types";
import { describe, ms } from "@/lib/words";

/** The test run where a stand-in AI says "nobody is inside" on every call, so only the backend can catch an emergency. */
const alone = results.runs.careless;

const TRY = [
  ["Do log lift mein phase hain", "Staff are alerted at once, before Asha asks for the address."],
  ["Lift ka darwaza band nahi ho raha", "Asha checks nobody is inside, then offers the job to a technician who fixes doors."],
  ["Pata nahi, shayad koi hai", "She asks once more. If it’s still unclear, staff are alerted anyway."],
  ["Say nothing, and press Crash Asha", "Her process is killed mid-call. The alert still reaches a person."],
];

const FAILURES = [
  ["Asha crashes", "The backend notices when she goes silent. The alert keeps moving from person to person."],
  ["She misses “do log andar hain”", "The backend reads every caller sentence too, and alerts staff itself."],
  ["She wrongly decides nobody is inside", "She must ask again. Unless the caller clearly says no, staff are alerted."],
  ["Nobody picks up", "Each person gets 20 seconds. After two rounds, the caller is told to ring 112."],
  ["Two people accept at once", "The first one wins, and the other sees who."],
  ["Two callers report the same lift", "Their reports become one incident, so one technician goes."],
];

/** The newest saved event, in one line. */
function Now({ state }: { state: State }) {
  const event = state.events.at(-1)!, d = describe(event);
  return <p className={`now ${d.tone}`} key={event.id}>{d.text}</p>;
}

/** The last thing said, large enough to read from across a room. */
function Captions({ state, call }: { state: State; call: Call }) {
  const last = state.turns.filter((t) => t.call_id === call.id).at(-1);
  if (!last) return <p className="said">{call.agent_state === "starting" ? "Ringing Asha…" : "Asha is on the line."}</p>;
  return (
    <p className={`said by-${last.role} ${last.text.length > 90 ? "long" : ""}`} key={last.id}>
      <b>{last.role === "asha" ? "Asha" : "Caller"}</b>{last.text}
    </p>
  );
}

export default function Home() {
  const { session, error } = useSession();
  const { state: real, link, skew } = useLive(session?.token);
  const replay = useReplay();
  const noSkew = useRef(0);
  const mic = useRef<() => [number, number]>(() => [0, 0]);
  const watched = useRef(replay.levels);
  const [copied, setCopied] = useState(false);

  const watching = !!replay.state;
  const state = replay.state ?? real;
  // An old call stays in the system view, but only a live one takes over the scene.
  const call = state?.calls[0];
  const scene = call && (watching || call.state === "live") ? call : undefined;
  const incident = state?.incidents.find((i) => i.id === call?.incident_id);
  const staffOn = !!state?.alerts.some((a) => a.incident_id === call?.incident_id && a.status === "accepted" && a.joined_at);
  // An open incident outlives its call, so the desk stays until staff close it.
  const desk = !!scene || !!state?.incidents.some((i) => i.state === "active");
  const freed = !!scene && incident?.kind === "trapped" && incident.state === "resolved";

  // The token goes after #, which browsers never send to a server.
  const share = async () => {
    await navigator.clipboard.writeText(`${location.origin}/staff#${session!.staff_token}`);
    setCopied(true); setTimeout(() => setCopied(false), 2500);
  };
  return (
    <>
      <Bar link={session ? link : undefined} />
      <main>
        <div className={`stage ${desk ? "with-desk" : ""} ${scene ? "on-call" : ""}`}>
          <div className="talk">
            {scene ? <Captions state={state!} call={scene} /> : (
              <div className="headline">
                <h1>Stuck between floors? <span>Asha picks up.</span></h1>
                <p>A voice agent for lift emergencies, in Hindi and English. If she fails, a person still gets the call.</p>
                <p className="proof">
                  <Link href="/results"><strong>{alone.reached} of {alone.emergencies}</strong> test emergencies reached staff</Link>, even when the AI got every one wrong. Alerts go out in <a href="#latency"><strong>{ms(speed.alert)}</strong></a>.
                </p>
              </div>
            )}
            {watching ? (
              <section className="controls" aria-label="Replay">
                {call?.state === "ended" ? <p className="now">Asha was killed halfway, and Imran still picked up.</p> : <Now state={state!} />}
                <p role="status" className="status">A replay of a written call, with shorter waits and no voices.</p>
                <div className="buttons">
                  <button className="solid" onClick={replay.stop}>{call?.state === "ended" ? "Try it yourself" : "Stop replay"}</button>
                  {call?.state === "ended" && <button className="soft" onClick={replay.start}>Watch again</button>}
                </div>
              </section>
            ) : (
              <CallerPanel token={session?.token} wait={error || "Getting the line ready…"} call={call} incident={incident} staffOn={staffOn}
                skew={skew} levels={mic} onWatch={replay.start}
                invite={session && (
                  <div className="invite">
                    <p><b>Be the staff too.</b> Open this link on a second device and press Go on duty. It rings when someone is trapped.</p>
                    <div className="buttons">
                      <button className="soft" onClick={share}>{copied ? "Link copied" : "Copy staff link"}</button>
                      <a href={`/staff#${session.staff_token}`} target="_blank" rel="noopener">Open in a new tab</a>
                    </div>
                  </div>
                )} />
            )}
          </div>
          <div className="desk" hidden={!desk}>
            <StaffPanel key={watching ? "replay" : "real"} token={session?.token ?? ""} state={state} skew={watching ? noSkew : skew} sameDevice replay={watching}
              share={session && !watching && <button className="text share" onClick={share}>{copied ? "Link copied" : "Copy a staff link for a second device"}</button>} />
          </div>
          <Dial levels={watching ? watched : mic} mood={moodOf(scene, incident, staffOn)} freed={freed} talking={!!scene} />
        </div>
        <SystemView state={state} call={call} />
        <section className="once" aria-labelledby="once-title">
          <div>
            <h2 id="once-title">Say it once. <em>Someone comes.</em></h2>
            <p>Asha asks one question first: is anyone inside? The moment the answer is yes, phones start ringing, and they keep ringing until a person joins the call.</p>
            <button className="solid" onClick={() => { replay.start(); scrollTo({ top: 0 }); }}>Watch the whole call</button>
          </div>
          <Sample />
        </section>
        <Speed />
        <section className="try" aria-labelledby="try-title">
          <h2 id="try-title">Four calls worth trying</h2>
          <ul>{TRY.map(([say, then], i) => <li key={say}><h3>{i < 3 ? <q lang="hi-Latn">{say}</q> : say}</h3><p>{then}</p></li>)}</ul>
        </section>
        <section className="failures" aria-labelledby="failures-title">
          <div><h2 id="failures-title">When something goes wrong</h2><Link href="/results">See the 20 test calls</Link></div>
          <dl>{FAILURES.map(([what, then]) => <div key={what}><dt>{what}</dt><dd>{then}</dd></div>)}</dl>
        </section>
      </main>
      <Ground />
    </>
  );
}
