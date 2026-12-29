"use client";
import { useEffect, useRef, useState } from "react";

const LINES: ["asha" | "caller" | "note", string][] = [
  ["asha", "नमस्ते, मैं Asha. क्या लिफ्ट के अंदर कोई फंसा हुआ है?"],
  ["caller", "Haan! Lift beech mein ruk gayi hai, do log andar hain!"],
  ["note", "Emergency saved. Meera’s phone is ringing."],
  ["asha", "घबराइए मत, staff को alert चला गया है. Building का नाम बताइए?"],
  ["caller", "Shanti Niwas, Dadar. Lift number one."],
  ["note", "Meera didn’t answer. Imran picked up."],
];

/** A short written call that plays once, when it scrolls into view. */
export function Sample() {
  const box = useRef<HTMLOListElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const watch = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setSeen(true); watch.disconnect(); } }, { threshold: 0.3 });
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);
  return (
    <ol ref={box} className={`sample ${seen ? "seen" : ""}`} aria-label="A sample call">
      {LINES.map(([who, text], i) => (
        <li key={i} className={who} style={{ transitionDelay: `${i * 0.75}s` }}>
          {who !== "note" && <b className="sr">{who === "asha" ? "Asha: " : "Caller: "}</b>}{text}
        </li>
      ))}
    </ol>
  );
}
