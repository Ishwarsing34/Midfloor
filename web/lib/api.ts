"use client";
import { useEffect, useRef, useState } from "react";
import type { Session, State } from "./types";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8010";
const STORE = "midfloor-session";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function post<T = unknown>(path: string, token?: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(API + path, {
      method: "POST", body: JSON.stringify(body ?? {}),
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
  } catch {
    throw new ApiError(0, "The server is not answering. It may be waking up, so try again in a moment.");
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new ApiError(r.status, typeof data?.detail === "string" ? data.detail : "Something went wrong. Try again.");
  return data as T;
}

let starting: Promise<Session> | null = null;

function openSession(): Promise<Session> {
  const saved = sessionStorage.getItem(STORE);
  if (saved) {
    const s: Session = JSON.parse(saved);
    if (new Date(s.expires_at).getTime() > Date.now()) return Promise.resolve(s);
  }
  // React runs effects twice in development. Sharing the request avoids two sessions.
  starting ??= post<Session>("/sessions").then((s) => {
    sessionStorage.setItem(STORE, JSON.stringify(s));
    return s;
  }).finally(() => { starting = null; });
  return starting;
}

export function forgetSession() {
  sessionStorage.removeItem(STORE);
  location.reload();
}

export function useSession() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout>;
    const go = () => openSession().then((s) => { if (alive) { setSession(s); setError(""); } })
      .catch((e: ApiError) => {
        if (!alive) return;
        setError(e.message);
        if (e.status === 0) timer = setTimeout(go, 3000);
      });
    go();
    return () => { alive = false; clearTimeout(timer); };
  }, []);
  return { session, error };
}

export type Link = "connecting" | "live" | "lost" | "expired";

/** Full session state, pushed by the backend after every saved change. */
export function useLive(token: string | undefined) {
  const [state, setState] = useState<State | null>(null);
  const [link, setLink] = useState<Link>("connecting");
  const skew = useRef(0);
  useEffect(() => {
    if (!token) return;
    let ws: WebSocket, alive = true, wait = 500, retry: ReturnType<typeof setTimeout>;
    const connect = () => {
      ws = new WebSocket(API.replace(/^http/, "ws") + "/live");
      ws.onopen = () => ws.send(token);
      ws.onmessage = (m) => {
        const next: State = JSON.parse(m.data);
        skew.current = new Date(next.now).getTime() - Date.now();
        setState(next); setLink("live"); wait = 500;
      };
      ws.onclose = (e) => {
        if (!alive) return;
        if (e.code === 4401) return setLink("expired");
        setLink("lost");
        retry = setTimeout(connect, wait);
        wait = Math.min(wait * 2, 8000);
      };
    };
    connect();
    const ping = setInterval(() => { if (ws.readyState === WebSocket.OPEN) ws.send("ping"); }, 25000);
    return () => { alive = false; clearInterval(ping); clearTimeout(retry); ws.close(); };
  }, [token]);
  return { state, link, skew };
}

/** Seconds left on the server's clock, so a wrong clock on this device does not matter. */
export function useCountdown(until: string | undefined, skew: { current: number }) {
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!until) { setLeft(null); return; }
    const tick = () => setLeft(Math.max(0, Math.ceil((new Date(until).getTime() - Date.now() - skew.current) / 1000)));
    tick();
    const t = setInterval(tick, 250);
    return () => clearInterval(t);
  }, [until, skew]);
  return left;
}
