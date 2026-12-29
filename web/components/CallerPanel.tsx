"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import { ApiError, post, useCountdown } from "@/lib/api";
import type { Call, Incident } from "@/lib/types";
import { ModelPanel } from "./ModelPanel";
import type { Levels } from "./Dial";

type Started = { call_id: string; url: string; token: string; limit_seconds: number };

/** A recorded "please stay on the line", for when Asha needs more than a moment to join. */
const HOLD_AFTER_MS = 2500;

const isPerson = (p: { identity: string }) => p.identity.startsWith("staff-");

function line(call: Call | undefined, speaking: boolean, staffOn: boolean, incident?: Incident) {
  if (!call || call.state === "ended") return "";
  if (call.agent_state === "starting") return "Asha is getting ready. This can take up to a minute, so stay on the line.";
  if (staffOn) return "You are talking to a staff member.";
  if (call.agent_state === "lost") return "Asha has stopped. Staff have been told, so stay on the line.";
  if (call.agent_state === "quiet") return "You are talking to a staff member.";
  if (incident?.alert_state === "unanswered") return "No staff answered. In a real emergency, ring 112.";
  return speaking ? "Asha is speaking. You can interrupt her." : "Asha is listening.";
}

export function CallerPanel({ token, wait, call, incident, staffOn, skew, levels, onWatch }: {
  token?: string; wait: string; call?: Call; incident?: Incident; staffOn: boolean; skew: { current: number };
  levels: Levels; onWatch: () => void;
}) {
  const room = useRef<Room | null>(null);
  const speakers = useRef<HTMLDivElement>(null);
  const stopHold = useRef<() => void>(() => {});
  const [phase, setPhase] = useState<"idle" | "connecting" | "on">("idle");
  const [speaking, setSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState("");
  const [keyId, setKeyId] = useState<string | null>(null);
  const [ends, setEnds] = useState<string>();
  const left = useCountdown(ends, skew);

  const cleanUp = useCallback(() => {
    room.current = null;
    stopHold.current();
    levels.current = () => [0, 0];
    speakers.current?.replaceChildren();
    setPhase("idle"); setSpeaking(false); setMuted(false); setEnds(undefined);
  }, [levels]);
  useEffect(() => () => { stopHold.current(); void room.current?.disconnect(); }, []);

  const start = async () => {
    if (!token) return;
    setError(""); setPhase("connecting");
    let started: Started | undefined;
    try {
      // Ask for the microphone first, so a refusal does not use up a call.
      (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop());
      started = await post<Started>("/calls", token, { key_id: keyId });
      setKeyId(null);
      const r = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      room.current = r;
      r.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind !== Track.Kind.Audio) return;
        stopHold.current();
        // Keep a fifth of a second in hand, so a busy computer does not chop her voice.
        (track as RemoteTrack).setPlayoutDelay(0.2);
        speakers.current?.append(track.attach());
      });
      r.on(RoomEvent.TrackUnsubscribed, (track) => track.detach().forEach((el) => el.remove()));
      r.on(RoomEvent.ActiveSpeakersChanged, (all) => setSpeaking(all.some((p) => !p.isLocal && !isPerson(p))));
      r.on(RoomEvent.Disconnected, cleanUp);
      const hold = new Audio("/please-hold.mp3");
      const timer = setTimeout(() => void hold.play().catch(() => {}), HOLD_AFTER_MS);
      stopHold.current = () => { clearTimeout(timer); hold.pause(); };
      await r.connect(started.url, started.token);
      await r.startAudio();
      await r.localParticipant.setMicrophoneEnabled(true);
      levels.current = () => [
        r.localParticipant.isMicrophoneEnabled ? r.localParticipant.audioLevel : 0,
        Math.max(0, ...[...r.remoteParticipants.values()].map((p) => p.audioLevel)),
      ];
      setEnds(new Date(Date.now() + skew.current + started.limit_seconds * 1000).toISOString());
      setPhase("on");
    } catch (e) {
      if (started) void post(`/calls/${started.call_id}/end`, token).catch(() => {});
      void room.current?.disconnect();
      cleanUp();
      const name = (e as Error).name;
      setError(
        e instanceof ApiError ? e.message
          : name === "NotAllowedError" ? "Your browser blocked the microphone. Allow it for this page, then press Call again."
          : name === "NotFoundError" ? "No microphone was found on this device."
          : "The call could not connect. Check your network and try again.");
    }
  };

  const hangUp = async () => {
    if (call) await post(`/calls/${call.id}/end`, token).catch(() => {});
    await room.current?.disconnect();
    cleanUp();
  };
  const live = call?.state === "live" ? call : undefined;
  const status = phase === "connecting" ? "Connecting…" : line(call, speaking, staffOn, incident);

  return (
    <section className="controls" aria-labelledby="caller-title">
      <h2 id="caller-title" className="sr">Call Asha</h2>
      <div className="buttons">
        {phase === "idle"
          ? <button className="solid big" onClick={start} disabled={!token}><Handset />Call Asha</button>
          : <button className="solid hang" onClick={hangUp} disabled={phase === "connecting"}><Handset />{phase === "connecting" ? "Calling…" : "Hang up"}</button>}
        {phase === "on" && (
          <button className="soft" aria-pressed={muted} onClick={() => { void room.current?.localParticipant.setMicrophoneEnabled(muted); setMuted(!muted); }}>
            {muted ? "Unmute" : "Mute"}
          </button>
        )}
        {live && ["live", "quiet"].includes(live.agent_state) && (
          <button className="soft" title="Kill Asha's process mid-call. The alert must still reach staff." onClick={() => post(`/calls/${live.id}/break`, token).catch((e: ApiError) => setError(e.message))}>Crash Asha</button>
        )}
      </div>
      {phase === "idle" && (
        <>
          <ol className="how"><li>Press Call Asha</li><li>Allow the mic</li><li>Say <q lang="hi-Latn">do log andar hain</q></li></ol>
        </>
      )}
      {(status || !token) && (
        <p role="status" className="status">{token ? status : wait}{phase === "on" && left !== null && ` ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} left.`}</p>
      )}
      {error && <p role="alert" className="error">{error}</p>}
      {phase === "idle" && (
        <div className="more">
          <button className="text" onClick={onWatch}>Watch a call</button>
          {token && <ModelPanel token={token} keyId={keyId} onKey={setKeyId} />}
        </div>
      )}
      <div ref={speakers} hidden />
    </section>
  );
}

export function Handset() {
  return <svg viewBox="0 0 24 24" aria-hidden><path d="M6.6 3.5 9 3l2 4.6-2 1.6a12 12 0 0 0 5.800 5.800l1.600-2L21 15l-.5 2.400A3.500 3.500 0 0 1 17 20.200C10 20 4 14 3.800 7a3.500 3.500 0 0 1 2.800-3.500z" fill="none" stroke="currentColor" strokeWidth="1.700" strokeLinejoin="round" /></svg>;
}
