import speed from "@/lib/speed.json";

const s = (n: number) => n.toFixed(1);

/** Delays measured on real spoken calls to the live site. The numbers live in lib/speed.json. */
export function Speed() {
  const { parts, reply } = speed;
  const whole = parts.reduce((sum, p) => sum + p.seconds, 0);
  return (
    <section className="speed" id="latency" aria-labelledby="speed-title">
      <div className="speed-lead">
        <h2 id="speed-title">Staff are alerted in <em>{s(speed.alert)} seconds.</em></h2>
        <p>Counted from the moment the caller&apos;s words are turned into text, over {speed.emergencies} live test emergencies. The alert doesn&apos;t wait for Asha to finish speaking.</p>
      </div>
      <div className="speed-reply">
        <h3>Reply latency: {s(reply)} s</h3>
        <div className="speed-bar" aria-hidden="true">
          {parts.map((p) => <i key={p.id} className={p.id} style={{ width: `${(p.seconds / whole) * 100}%` }} />)}
        </div>
        <ol>{parts.map((p) => <li key={p.id} className={p.id}><strong>{p.seconds.toFixed(2)} s</strong><span>{p.name}</span></li>)}</ol>
        <small>Medians from {speed.replies} replies in {speed.calls} spoken test calls to this site, in Hindi and English, on {speed.date}. The parts are medians too, so they don&apos;t add up exactly. With network travel, the caller heard her after about {s(speed.heard)} s. Make a call to see your own.</small>
      </div>
    </section>
  );
}
