import { ImageResponse } from "next/og";

export const alt = "A lift floor dial stuck between 3 and 4. Stuck between floors? Asha picks up.";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

const COLOURS = ["#ffb01f", "#ff9a1d", "#ff7a1a", "#f9591d", "#f2381f", "#e2263d", "#d3145a"];
const RAYS = 91;

export default function Image() {
  return new ImageResponse(
    <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", alignItems: "center", position: "relative", background: "#fcfcfe", color: "#17152e", paddingTop: 70 }}>
      <div style={{ display: "flex", fontSize: 92, letterSpacing: -4, lineHeight: 1 }}>Stuck between floors?</div>
      <div style={{ display: "flex", fontSize: 92, letterSpacing: -4, lineHeight: 1.1 }}>Asha picks up.</div>
      {Array.from({ length: RAYS }, (_, i) => {
        const p = i / (RAYS - 1), long = 120 + 22 * Math.sin(p * 19);
        return <div key={i} style={{ position: "absolute", display: "flex", left: p * 1192, top: 400 + 150 * (2 * p - 1) ** 2, width: 6, height: long, borderRadius: 3, background: COLOURS[Math.floor(p * 6.99)] }} />;
      })}
      <div style={{ position: "absolute", display: "flex", left: 594, top: 350, width: 12, height: 280, borderRadius: 6, background: "#17152e" }} />
    </div>, size);
}
