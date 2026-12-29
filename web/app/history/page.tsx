"use client";
import Link from "next/link";
import { useState } from "react";
import { Bar, Ground } from "@/components/Bar";
import { Delays, Events, Transcript } from "@/components/SystemView";
import { useLive, useSession } from "@/lib/api";

export default function History() {
  const { session, error } = useSession();
  const { state, link } = useLive(session?.token);
  const [open, setOpen] = useState<string | null>(null);
  const call = state?.calls.find((c) => c.id === open) ?? state?.calls[0];
  return (
    <>
      <Bar link={session ? link : undefined} />
      <main>
        <div className="title"><h1>Call history</h1><p>Only you can see these calls. They are deleted 24 hours after you opened the demo.</p></div>
        {!state && <p className="loading" role="status">{error || "Loading your calls…"}</p>}
        {state && !call && <p className="loading">You have not made a call yet. <Link href="/">Call Asha</Link></p>}
        {state && call && (
          <div className="history">
            <ul className="calls">
              {state.calls.map((c) => (
                <li key={c.id}>
                  <button aria-current={c.id === call.id} className={c.safety} onClick={() => setOpen(c.id)}>
                    <time>{new Date(c.created_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</time>
                    <b>{c.safety === "trapped" ? "Emergency" : c.safety === "clear" ? "Lift fault" : "No answer"}</b>
                    <small>{c.model}{c.state === "live" ? ", in progress" : ""}</small>
                  </button>
                </li>
              ))}
            </ul>
            <section className="system">
              <h2>{call.summary ?? "This call is still in progress."}</h2>
              <div className="columns">
                <div><h3>What was said</h3><Transcript state={state} call={call} /></div>
                <div><h3>What the system did</h3><Events state={state} call={call} /></div>
                <div><h3>Reply delay</h3><Delays state={state} call={call} /></div>
              </div>
            </section>
          </div>
        )}
      </main>
      <Ground />
    </>
  );
}
