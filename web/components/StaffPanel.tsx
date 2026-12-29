"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Room, RoomEvent, Track } from "livekit-client";
import { ApiError, post, useCountdown } from "@/lib/api";
import type { Alert, Incident, Offer, State } from "@/lib/types";

type Skew = { current: number };

/** Two-tone alarm. Browsers allow sound only after a click, which is why staff press "Go on duty". */
function useAlarm(on: boolean) {
  const audio = useRef<AudioContext | null>(null);
  const [ready, setReady] = useState(false);
  const enable = () => { audio.current ??= new AudioContext(); void audio.current.resume(); setReady(true); };
  useEffect(() => {
    if (!on || !ready) return;
    const beep = () => {
      const ctx = audio.current!;
      [880, 660].forEach((hz, i) => {
        const tone = ctx.createOscillator(), volume = ctx.createGain(), at = ctx.currentTime + i * 0.22;
        tone.frequency.value = hz;
        volume.gain.setValueAtTime(0.12, at);
        volume.gain.exponentialRampToValueAtTime(0.001, at + 0.2);
        tone.connect(volume).connect(ctx.destination);
        tone.start(at); tone.stop(at + 0.2);
      });
    };
    beep();
    const t = setInterval(beep, 1300);
    return () => clearInterval(t);
  }, [on, ready]);
  return { ready, enable };
}

function Countdown({ until, skew, after }: { until: string; skew: Skew; after: string }) {
  const left = useCountdown(until, skew);
  return <span className="count">{left ? `${left} s` : after}</span>;
}

/** During a replay the buttons are hidden, so nothing reaches the backend. */
export function StaffPanel({ token, state, skew, sameDevice, replay, share }: {
  token: string; state: State | null; skew: Skew; sameDevice: boolean; replay?: boolean; share?: React.ReactNode;
}) {
  const room = useRef<Room | null>(null);
  const speakers = useRef<HTMLDivElement>(null);
  const [joined, setJoined] = useState<string | null>(null);
  const [error, setError] = useState("");
  const active = state?.incidents.filter((i) => i.state === "active") ?? [];
  const ringing = active.some((i) => i.alert_state === "alerting" || i.alert_state === "unanswered");
  const alarm = useAlarm(ringing);

  const leave = useCallback(() => { void room.current?.disconnect(); room.current = null; speakers.current?.replaceChildren(); setJoined(null); }, []);
  useEffect(() => () => { void room.current?.disconnect(); }, []);

  const run = async (work: () => Promise<unknown>) => {
    setError("");
    try { await work(); } catch (e) { setError(e instanceof ApiError ? e.message : "Could not join the call. Check the microphone and network."); }
  };

  const join = (callId: string) => run(async () => {
    const ticket = await post<{ url: string; token: string }>(`/calls/${callId}/staff-token`, token);
    const r = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true } });
    room.current = r;
    if (!sameDevice) {
      r.on(RoomEvent.TrackSubscribed, (t) => { if (t.kind === Track.Kind.Audio) speakers.current?.append(t.attach()); });
      r.on(RoomEvent.TrackUnsubscribed, (t) => t.detach().forEach((el) => el.remove()));
    }
    r.on(RoomEvent.Disconnected, () => { if (room.current === r) leave(); });
    try {
      await r.connect(ticket.url, ticket.token, { autoSubscribe: !sameDevice });
      if (!sameDevice) { await r.startAudio(); await r.localParticipant.setMicrophoneEnabled(true); }
    } catch (e) { leave(); throw e; }
    setJoined(callId);
    await post(`/calls/${callId}/staff-joined`, token);
  });

  const accept = (alert: Alert, callId?: string) => run(async () => {
    const r = await post<{ accepted: boolean; by: string | null }>(`/alerts/${alert.id}/accept`, token);
    if (!r.accepted) throw new ApiError(409, r.by ? `${r.by} accepted first.` : "This alert is closed.");
    if (callId) await join(callId);
  });

  return (
    <section className={`staff ${ringing ? "ringing" : ""}`} aria-labelledby="staff-title">
      <header>
        <h2 id="staff-title">Staff desk</h2>
        {alarm.ready ? <span className="duty">On duty</span> : <button className="soft" onClick={alarm.enable}>Go on duty</button>}
      </header>
      <div aria-live="assertive" className="incidents">
        {active.length === 0 && (
          <p className="empty">All quiet. If someone is trapped, this desk turns red{alarm.ready ? " and rings." : ". Go on duty to hear it ring."}</p>
        )}
        {active.map((i) => (
          <IncidentCard key={i.id} incident={i} state={state!} skew={skew} joined={joined} sameDevice={sameDevice} replay={replay}
            onAccept={accept} onJoin={join} onLeave={leave}
            onOffer={(o, answer) => run(() => post(`/offers/${o.id}/${answer}`, token))}
            onResolve={() => run(() => post(`/incidents/${i.id}/resolve`, token))} />
        ))}
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      {share}
      <div ref={speakers} hidden />
    </section>
  );
}

function IncidentCard({ incident: i, state, skew, joined, sameDevice, replay, onAccept, onJoin, onLeave, onOffer, onResolve }: {
  incident: Incident; state: State; skew: Skew; joined: string | null; sameDevice: boolean; replay?: boolean;
  onAccept: (a: Alert, callId?: string) => void; onJoin: (callId: string) => void; onLeave: () => void;
  onOffer: (o: Offer, answer: "accept" | "decline") => void; onResolve: () => void;
}) {
  const alerts = state.alerts.filter((a) => a.incident_id === i.id);
  const waiting = alerts.filter((a) => a.status === "open" || a.status === "overdue").reverse();
  const accepted = alerts.find((a) => a.status === "accepted");
  const offer = state.offers.filter((o) => o.incident_id === i.id && (o.status === "open" || o.status === "accepted")).at(-1);
  const call = state.calls.find((c) => c.incident_id === i.id && c.state === "live");
  const here = !!call && joined === call.id;
  return (
    <article className={i.kind}>
      <h3>{i.kind === "trapped" ? (i.people ? `${i.people} ${i.people === 1 ? "person" : "people"} trapped` : "Someone may be trapped") : i.fault ?? "Lift fault"}</h3>
      <p className="where">{i.building ? `${i.building}, lift ${i.lift}. ${i.area}.` : i.maybe_place ? i.maybe_place : call?.agent_state === "live" ? "Asha is asking for the location." : "Location not known yet."}</p>
      {i.injured && <p><b>Injuries:</b> {i.injured}</p>}
      {call?.agent_state === "lost" && !accepted?.joined_at && <p className="lost">Asha has stopped. The caller is alone on the line.</p>}
      {i.alert_state === "unanswered" && <p className="lost">Nobody answered. The caller was told to ring 112.</p>}
      {waiting.length > 0 && (
        <ul className="alerts">
          {waiting.slice(0, 3).map((a) => (
            <li key={a.id}>
              <span><b>{a.name}</b> {a.title}</span>
              {a.status === "open" ? <Countdown until={a.expires_at} skew={skew} after="moving on" /> : <span className="count">missed</span>}
              {!replay && <button className="accept" onClick={() => onAccept(a, call?.id)}>Accept</button>}
            </li>
          ))}
        </ul>
      )}
      {accepted && (
        <p className="taken">
          <span><b>{accepted.name}</b> accepted{accepted.joined_at ? " and joined." : "."}</span>
          {call && !here && !replay && <button className="accept" onClick={() => onJoin(call.id)}>Join call</button>}
          {here && <button className="soft" onClick={onLeave}>Leave call</button>}
        </p>
      )}
      {here && sameDevice && <p className="hint">Joined with sound off, because the caller is on this device too. Open the staff link on a second device to talk.</p>}
      {offer && (
        <p className="taken">
          <span>Technician <b>{offer.name}</b>, {offer.area}{offer.status === "accepted" ? ", is on the job." : ""}</span>
          {offer.status === "open" && <>
            <Countdown until={offer.expires_at} skew={skew} after="moving on" />
            <button className="soft" onClick={() => onOffer(offer, "accept")}>Take job</button>
            <button className="soft" onClick={() => onOffer(offer, "decline")}>Decline</button>
          </>}
        </p>
      )}
      {!replay && <button className="resolve" onClick={onResolve}>Close incident</button>}
    </article>
  );
}
