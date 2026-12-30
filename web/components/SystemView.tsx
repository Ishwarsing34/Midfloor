"use client";
import { useEffect, useRef } from "react";
import type { Call, State } from "@/lib/types";
import { describe, ms, time } from "@/lib/words";

const STEPS = ["Safety check", "Details", "Alert or booking", "Person on the call", "Closed"];

function step(call: Call, state: State) {
  if (call.state === "ended") return 4;
  if (call.agent_state === "quiet" || state.alerts.some((a) => a.incident_id === call.incident_id && a.status === "accepted" && a.joined_at)) return 3;
  if (call.safety === "unknown") return 0;
  const i = state.incidents.find((x) => x.id === call.incident_id);
  return i?.building ? 2 : 1;
}

const PARTS = [["listening", "Hearing the end"], ["thinking", "Thinking"], ["speaking", "Voice"]] as const;

export function Transcript({ state, call }: { state: State; call: Call }) {
  const box = useRef<HTMLOListElement>(null);
  const turns = state.turns.filter((t) => t.call_id === call.id);
  useEffect(() => { box.current?.scrollTo({ top: box.current.scrollHeight }); }, [turns.length]);
  return (
    <ol className="transcript" ref={box} tabIndex={0} aria-label="Transcript">
      {turns.length === 0 && <li className="empty">Nothing has been said yet.</li>}
      {turns.map((t) => <li key={t.id} className={`who-${t.role}`}><b>{t.role === "asha" ? "Asha" : "Caller"}</b><span>{t.text}</span></li>)}
    </ol>
  );
}

export function Events({ state, call }: { state: State; call: Call }) {
  const mine = state.events.filter((e) => e.type !== "reply_delay" && (e.call_id === call.id || (e.incident_id && e.incident_id === call.incident_id)));
  return (
    <ol className="events">
      {mine.map((e) => { const d = describe(e); return <li key={e.id} className={d.tone}><time>{time(e.created_at)}</time><span>{d.text}</span></li>; })}
    </ol>
  );
}

export function Delays({ state, call }: { state: State; call: Call }) {
  const replies = state.events.filter((e) => e.type === "reply_delay" && e.call_id === call.id).map((e) => e.details as Record<string, number>);
  if (call.provider === "replay") return <p className="empty">A replay has no real delays to show. Make a call to measure them.</p>;
  if (!replies.length) return <p className="empty">Each reply&apos;s delay appears here, split by part.</p>;
  const sorted = replies.map((r) => r.total).sort((a, b) => a - b);
  const median = sorted[Math.floor((sorted.length - 1) / 2)];
  const widest = Math.max(1.5, ...sorted);
  return (
    <div className="delays">
      <p><strong>{ms(median * 1000)}</strong> typical reply, against a goal of 1,500 ms</p>
      <div className="key-row">{PARTS.map(([id, name]) => <span key={id} className={id}>{name}</span>)}</div>
      {replies.slice(-6).map((r, i) => (
        <div className="delay" key={i}>
          <div>{PARTS.map(([id, name]) => r[id] ? <i key={id} className={id} title={`${name}: ${ms(r[id] * 1000)}`} style={{ width: `${(r[id] / widest) * 100}%` }} /> : null)}</div>
          <span>{ms(r.total * 1000)}</span>
        </div>
      ))}
      <small>Measured in the voice agent. Network travel to your browser is not included.</small>
    </div>
  );
}

export function SystemView({ state, call }: { state: State | null; call?: Call }) {
  if (!state || !call) return null;
  const at = step(call, state);
  return (
    <section className="system" aria-labelledby="system-title">
      <h2 id="system-title">What the system is doing</h2>
      <ol className="steps">{STEPS.map((s, i) => <li key={s} aria-current={i === at ? "step" : undefined} className={i < at ? "past" : ""}>{s}</li>)}</ol>
      <div className="columns">
        <div><h3>What was said</h3><Transcript state={state} call={call} /></div>
        <div><h3>What the backend saved</h3><Events state={state} call={call} /></div>
        <div><h3>Reply delay</h3><Delays state={state} call={call} /></div>
      </div>
    </section>
  );
}
