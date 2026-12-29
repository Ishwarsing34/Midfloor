"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { State } from "./types";

const CALL = "replay-call", INCIDENT = "replay-incident";
const empty = (): State => ({ now: "", calls: [], turns: [], incidents: [], alerts: [], offers: [], events: [] });
const soon = (s: number) => new Date(Date.now() + s * 1000).toISOString();

function log(s: State, type: string, details: Record<string, string | number> = {}) {
  s.events.push({ id: s.events.length + 1, call_id: CALL, incident_id: INCIDENT, type, details, created_at: soon(0) });
}
function say(s: State, role: "caller" | "asha", text: string) {
  s.turns.push({ id: s.turns.length + 1, call_id: CALL, role, text, created_at: soon(0) });
}
function alert(s: State, attempt: number, name: string, title: string, seconds: number) {
  s.alerts.push({ id: `replay-${attempt}`, incident_id: INCIDENT, status: "open", attempt, expires_at: soon(seconds), joined_at: null, name, title });
  log(s, "staff_alerted", { attempt, name, title });
}

/** One written call, in the same shape the backend sends. [second, change] */
const SCRIPT: [number, (s: State) => void][] = [
  [0, (s) => {
    s.calls.push({ id: CALL, incident_id: null, provider: "replay", model: "a written script", own_key: false, state: "live", safety: "unknown", agent_state: "starting", end_reason: null, summary: null, created_at: soon(0), ended_at: null });
    log(s, "call_started", { model: "a written script" });
  }],
  [1.2, (s) => { s.calls[0].agent_state = "live"; log(s, "agent_joined"); }],
  [1.8, (s) => say(s, "asha", "नमस्ते, मैं Asha. सबसे पहले बताइए, क्या लिफ्ट के अंदर कोई फंसा हुआ है?")],
  [6.5, (s) => say(s, "caller", "Haan! Lift beech mein ruk gayi hai, do log andar hain!")],
  [9, (s) => {
    s.calls[0].safety = "trapped"; s.calls[0].incident_id = INCIDENT;
    s.incidents.push({ id: INCIDENT, kind: "trapped", state: "active", priority: 1, alert_state: "alerting", people: 2, injured: null, fault: null, created_at: soon(0), building: null, area: null, lift: null });
    log(s, "trapped_reported", { source: "asha" }); log(s, "incident_saved");
    alert(s, 1, "Meera Joshi", "Control room", 15);
  }],
  [10.5, (s) => say(s, "asha", "घबराइए मत, staff को alert चला गया है. Building और लिफ्ट का नाम बताइए?")],
  [15, (s) => say(s, "caller", "Shanti Niwas, Dadar. Lift number one.")],
  [17, (s) => { Object.assign(s.incidents[0], { building: "Shanti Niwas", area: "Dadar", lift: "1" }); log(s, "location_set", { building: "Shanti Niwas", lift: "1" }); }],
  [18, (s) => say(s, "asha", "ठीक है. दरवाज़े से दूर रहिए, मैं line पर ह…")],
  [20.5, (s) => { s.calls[0].agent_state = "lost"; log(s, "break_pressed"); log(s, "agent_lost", { reason: "stopped_responding" }); }],
  [24, (s) => { s.alerts[0].status = "overdue"; log(s, "alert_not_answered", { attempt: 1 }); alert(s, 2, "Imran Shaikh", "Shift supervisor", 15); }],
  [30, (s) => {
    s.alerts[0].status = "closed"; s.alerts[1].status = "accepted"; s.incidents[0].alert_state = "accepted";
    log(s, "alert_accepted", { name: "Imran Shaikh" });
  }],
  [32, (s) => { s.alerts[1].joined_at = soon(0); log(s, "staff_joined", { name: "Imran Shaikh" }); }],
  [35, (s) => say(s, "caller", "Haan Imran ji, dono theek hain. Hum wait kar rahe hain.")],
  [41, (s) => {
    s.incidents[0].state = "resolved"; log(s, "incident_resolved");
    Object.assign(s.calls[0], { state: "ended", ended_at: soon(0), end_reason: "caller_hung_up" });
    log(s, "call_ended", { reason: "caller_hung_up" });
  }],
];

/** Plays the written call through the real screens. Needs no microphone, backend or keys. */
export function useReplay() {
  const [state, setState] = useState<State | null>(null);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const talk = useRef<{ who: "caller" | "asha"; from: number; to: number }>({ who: "asha", from: 0, to: 0 });
  const stop = useCallback(() => { timers.current.forEach(clearTimeout); timers.current = []; talk.current.to = 0; setState(null); }, []);
  const start = useCallback(() => {
    stop();
    let now = empty();
    timers.current = SCRIPT.map(([at, change]) => setTimeout(() => {
      const next = structuredClone(now);
      change(next);
      next.now = soon(0);
      const said = next.turns.length > now.turns.length ? next.turns.at(-1)! : null;
      if (said) talk.current = { who: said.role, from: performance.now(), to: performance.now() + said.text.length * 55 };
      if (next.calls[0].agent_state === "lost" && talk.current.who === "asha") talk.current.to = 0;
      now = next;
      setState(next);
    }, at * 1000));
  }, [stop]);
  useEffect(() => stop, [stop]);
  /** A speech-like loudness while a line is being said. */
  const levels = useCallback((): [number, number] => {
    const { who, from, to } = talk.current, t = performance.now();
    if (t > to) return [0, 0];
    const s = (t - from) / 1000, loud = 0.25 + 0.45 * Math.abs(Math.sin(s * 7.3) * Math.sin(s * 2.1 + 0.6));
    return who === "caller" ? [loud, 0] : [0, loud];
  }, []);
  return { state, start, stop, levels };
}
