import Link from "next/link";
import type { Link as Status } from "@/lib/api";
import { forgetSession } from "@/lib/api";

export function Bar({ link, children }: { link?: Status; children?: React.ReactNode }) {
  return (
    <>
      <header className="bar">
        <Link href="/" className="brand">
          <svg viewBox="0 0 36 22" aria-hidden><path d="M3 20a15 15 0 0 1 30 0" fill="none" stroke="#f2381f" strokeWidth="4" strokeDasharray="1.8 2.6" /><path d="M18 3v17" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" /></svg>
          Midfloor
        </Link>
        <nav aria-label="Main">{children}<Link href="/history">Call history</Link><Link href="/results">Test results</Link></nav>
      </header>
      {link === "lost" && <p className="banner" role="status">Lost the live connection. Reconnecting…</p>}
      {link === "expired" && <p className="banner" role="alert">This demo session has expired. <button onClick={forgetSession}>Start a new one</button></p>}
    </>
  );
}

export function Ground() {
  return (
    <footer className="ground">
      <p><b>This is a portfolio demo with made-up buildings and staff.</b> In a real emergency, ring 112.</p>
      <p>LiveKit, Deepgram, Gemini, FastAPI, PostgreSQL and Next.js.</p>
    </footer>
  );
}
