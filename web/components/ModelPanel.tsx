"use client";
import { useState } from "react";
import { ApiError, post } from "@/lib/api";

const PROVIDERS = [
  ["free", "Free demo"], ["anthropic", "Claude"], ["google", "Gemini"], ["openai", "OpenAI"], ["groq", "Groq"],
] as const;
type Checked = { status: string; message: string; key_id?: string; model?: string };

/** Choose the AI model. A typed key lives in this form only until it is checked, then it is cleared. */
export function ModelPanel({ token, keyId, onKey }: {
  token: string; keyId: string | null; onKey: (id: string | null) => void;
}) {
  const [choice, setChoice] = useState<string>("free");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  const check = async () => {
    setBusy(true); setNote("");
    try {
      const r = await post<Checked>("/keys/check", token, { provider: choice, key });
      onKey(r.key_id ?? null);
      setNote(r.status === "ok" ? `${r.message} Your next call uses ${r.model}.` : r.message);
      if (r.status === "ok") setKey("");
    } catch (e) { setNote((e as ApiError).message); }
    setBusy(false);
  };

  return (
    <details className="models">
      <summary>AI model: <b>{PROVIDERS.find(([id]) => id === choice)![1]}{choice !== "free" && keyId ? ", key ready" : ""}</b></summary>
      <fieldset>
      <legend className="sr">AI model</legend>
      <div className="choices">
        {PROVIDERS.map(([id, name]) => (
          <label key={id}>
            <input type="radio" name="model" checked={choice === id}
              onChange={() => { setChoice(id); setKey(""); setNote(""); onKey(null); }} />
            <span>{name}</span>
          </label>
        ))}
      </div>
      {choice === "free" && <small className="note">The free AI plan may use what is said to improve its products, so don&apos;t share real personal details.</small>}
      {choice !== "free" && !keyId && (
        <form className="key" onSubmit={(e) => { e.preventDefault(); void check(); }}>
          <label htmlFor="api-key">Your API key</label>
          <div>
            <input id="api-key" type="password" autoComplete="off" spellCheck={false} value={key} onChange={(e) => setKey(e.target.value)} />
            <button className="soft" disabled={busy || key.trim().length < 10}>{busy ? "Checking…" : "Check key"}</button>
          </div>
          <small>Encrypted, used for one call, then deleted. Unused keys go after 30 minutes.</small>
        </form>
      )}
      <p role="status" className="note">{note}</p>
      </fieldset>
    </details>
  );
}
