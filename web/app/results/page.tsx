import type { Metadata } from "next";
import { Bar, Ground } from "@/components/Bar";
import data from "@/lib/results.json";

export const metadata: Metadata = { title: "Test results" };

type Run = { date: string; passed: number; total: number; emergencies: number; reached: number; caught: number; reply: number; calls: Record<string, string[]> };
const RUNS = data.runs as Record<string, Run | undefined>;
const MODELS = [["project", "Gemini with Groq behind it"], ["gemini", "Gemini"], ["claude", "Claude"], ["groq", "Groq"], ["openai", "OpenAI"]] as const;

export default function Results() {
  const done = MODELS.filter(([id]) => RUNS[id]);
  const alone = RUNS.careless;
  return (
    <>
      <Bar />
      <main>
        <div className="title">
          <h1>{data.cases.length} test calls, scored on what was saved</h1>
          <p>Each call is typed into the real agent and backend. It passes only if the emergency, location, people and booking are all saved correctly. Hearing and speech are not tested here.</p>
        </div>
        <div className="results">
          <div className="scores">
            {MODELS.map(([id, name]) => {
              const r = RUNS[id];
              return r ? (
                <div key={id}><h2>{name}</h2><strong>{r.passed} of {r.total}</strong><p>passed. {r.reached} of {r.emergencies} emergencies reached staff. Typical text reply {r.reply.toFixed(1)} s.</p><small>{r.date}</small></div>
              ) : <div key={id} className="pending"><h2>{name}</h2><strong>Not run yet</strong></div>;
            })}
            {alone && (
              <div><h2>Backend alone</h2><strong>{alone.reached} of {alone.emergencies}</strong><p>emergencies still reached staff when a stand-in AI said “nobody is inside” on every call.</p><small>{alone.date}</small></div>
            )}
          </div>
          <div className="scroll" tabIndex={0} role="region" aria-label="All test calls">
            <table>
              <thead><tr><th>The caller opens with</th><th>Should be</th>{done.map(([id, name]) => <th key={id}>{name}</th>)}{alone && <th>Backend alone</th>}</tr></thead>
              <tbody>
                {data.cases.map((c) => (
                  <tr key={c.id}>
                    <td>{c.opens}</td>
                    <td>{c.trapped ? "Emergency" : "Lift fault"}</td>
                    {done.map(([id]) => {
                      const wrong = RUNS[id]!.calls[c.id];
                      return <td key={id}><span className={wrong?.length ? "fail" : "pass"}>{wrong?.length ? "Failed" : "Passed"}</span>{wrong?.length ? <small>{wrong.join("; ")}</small> : null}</td>;
                    })}
                    {alone && <td>{!c.trapped ? "" : data.reachedAlone.includes(c.id as never) ? <span className="pass">Staff alerted</span> : <span className="fail">Missed</span>}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </main>
      <Ground />
    </>
  );
}
