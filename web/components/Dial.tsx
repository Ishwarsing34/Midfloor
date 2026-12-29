"use client";
import { useEffect, useRef } from "react";
import type { Call, Incident } from "@/lib/types";

/** Reads how loud each side is right now: [caller, Asha], 0 to 1. */
export type Levels = { current: () => [number, number] };
export type Mood = "calm" | "trapped" | "alone" | "helped";

export function moodOf(call?: Call, incident?: Incident, staffOn?: boolean): Mood {
  if (!call) return "calm";
  if (staffOn || (incident?.kind === "trapped" && incident.state === "resolved")) return "helped";
  if (call.state === "live" && call.agent_state === "lost") return "alone";
  return call.safety === "trapped" ? "trapped" : "calm";
}

const CALM = ["#ffb01f", "#ff7a1a", "#f2381f", "#d3145a"], RED = ["#ff5a3c", "#e3170a", "#e3170a", "#b30d1e"];
const GREEN = ["#2cc295", "#0f9d76", "#0b8a6c", "#07705d"], DEAD = "#c9cbd6", INK = "#17152e";
const LABEL: Record<Mood, string> = {
  calm: "A lift floor dial with its needle stuck between 3 and 4",
  trapped: "The floor dial in red, with its needle stuck between 3 and 4",
  alone: "The floor dial, with Asha's half grey because she has stopped",
  helped: "The floor dial in green",
};

/** The floor dial above a lift door. The left rays follow the caller's voice, the right rays Asha's. */
export function Dial({ levels, mood, freed, talking }: { levels: Levels; mood: Mood; freed: boolean; talking: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const now = useRef({ mood, freed, talking });
  now.current = { mood, freed, talking };
  useEffect(() => {
    const el = canvas.current!, ctx = el.getContext("2d")!;
    const still = matchMedia("(prefers-reduced-motion: reduce)");
    const font = getComputedStyle(el).fontFamily;
    let w = 0, h = 0, frame = 0, seen = false, caller = 0, asha = 0, floor = 3.5, left = 1, right = 1, last = 0;
    const fit = new ResizeObserver(() => {
      const dpr = Math.min(devicePixelRatio, 2);
      w = el.clientWidth; h = el.clientHeight;
      el.width = w * dpr; el.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    });
    const draw = (ms: number) => {
      frame = seen ? requestAnimationFrame(draw) : 0;
      // 30 pictures a second look the same here, and leave the processor to the voices.
      if (!w || !h || ms - last < 30) return;
      last = ms;
      const { mood, freed, talking } = now.current;
      const [c, a] = levels.current();
      caller += (Math.min(1, c * 1.7) - caller) * 0.3;
      asha += (Math.min(1, a * 1.7) - asha) * 0.3;
      // A side with nobody on it lies flat.
      left += (1 - left) * 0.1;
      right += ((mood === "alone" ? 0 : 1) - right) * 0.1;
      floor += ((freed ? 4 : 3.5) - floor) * 0.06;
      const t = still.matches ? 0 : ms / 1000;

      // A circle through both bottom corners, so the dial spans any screen.
      const small = w < 700, rise = Math.min(h - (small ? 54 : 74), w / 2), R = ((w / 2) ** 2 + rise ** 2) / (2 * rise);
      const cx = w / 2, cy = h - rise + R, deep = Math.min(small ? 104 : 190, h * 0.5);
      const span = Math.min(Math.PI / 2, Math.asin(Math.min(1, w / 2 / R)) + 0.06);
      const count = Math.round((2 * span * R) / (small ? 4.6 : 6));
      ctx.clearRect(0, 0, w, h);
      ctx.beginPath();
      for (let i = 0; i <= count; i++) {
        const p = (i / count) * 2 - 1, at = p * span, side = p < 0 ? caller : asha, alive = p < 0 ? left : right;
        const middle = 1 - Math.abs(Math.abs(p) - 0.42) / 0.62;
        const idle = 9 + 15 * Math.sin(p * 9 + t * 0.7) + 9 * Math.sin(p * 21 - t * 0.9);
        const voice = side * Math.max(0, middle) * (small ? 44 : 78) * (0.55 + 0.45 * Math.sin(p * 47 + t * 11) * Math.sin(p * 13 - t * 6));
        const out = R - 26 + (small ? 0.55 : 1) * idle * alive * (talking ? 0.45 : 1) + voice, sin = Math.sin(at), cos = Math.cos(at);
        ctx.moveTo(cx + sin * (R - deep), cy - cos * (R - deep));
        ctx.lineTo(cx + sin * out, cy - cos * out);
      }
      const fade = ctx.createRadialGradient(cx, cy, R - deep, cx, cy, R);
      fade.addColorStop(0, "rgb(0 0 0 / 0)"); fade.addColorStop(0.75, "#000");
      ctx.strokeStyle = fade; ctx.lineWidth = small ? 2 : 2.6; ctx.lineCap = "round"; ctx.stroke();

      const paint = ctx.createLinearGradient(0, 0, w, 0), set = mood === "helped" ? GREEN : mood === "calm" ? CALM : RED;
      if (mood === "alone") { paint.addColorStop(0, set[0]); paint.addColorStop(0.49, set[1]); paint.addColorStop(0.5, DEAD); paint.addColorStop(1, DEAD); }
      else set.forEach((colour, i) => paint.addColorStop(i / 3, colour));
      ctx.globalCompositeOperation = "source-in"; ctx.fillStyle = paint; ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = "source-over";

      const angle = (n: number) => ((n - 3.5) / 2.5) * span * 0.8;
      ctx.fillStyle = INK; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.font = `500 ${small ? 21 : 34}px ${font}`;
      for (let n = 1; n <= 6; n++) {
        const at = angle(n), r = R - deep - (small ? 12 : 16);
        ctx.fillText(String(n), cx + Math.sin(at) * r, cy - Math.cos(at) * r);
      }
      const shake = still.matches || freed ? 0 : Math.sin(t * 17) * (0.0016 + (caller + asha) * 0.005) + Math.sin(t * 1.3) * 0.004;
      ctx.save();
      ctx.translate(cx, cy); ctx.rotate(angle(floor) + shake);
      const tip = -(R + 2), tail = -(R - deep - (small ? 26 : 44)), wide = small ? 3.5 : 5;
      ctx.beginPath(); ctx.moveTo(0, tip); ctx.lineTo(wide, tail); ctx.arc(0, tail, wide, 0, Math.PI); ctx.closePath();
      ctx.lineWidth = 5; ctx.strokeStyle = "#fcfcfe"; ctx.stroke(); ctx.fill();
      ctx.restore();
    };
    const watch = new IntersectionObserver(([e]) => { seen = e.isIntersecting; if (seen && !frame) frame = requestAnimationFrame(draw); });
    fit.observe(el); watch.observe(el);
    return () => { seen = false; cancelAnimationFrame(frame); fit.disconnect(); watch.disconnect(); };
  }, [levels]);
  return (
    <div className="dial">
      <canvas ref={canvas} role="img" aria-label={LABEL[mood]} />
      {talking && <p className="sides" aria-hidden><span>Caller</span><span>{mood === "alone" ? "Asha has stopped" : mood === "helped" && !freed ? "Staff" : "Asha"}</span></p>}
    </div>
  );
}
