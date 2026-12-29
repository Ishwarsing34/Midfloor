import type { Metadata, Viewport } from "next";
import { Anek_Devanagari } from "next/font/google";
import "./globals.css";

// One Indian variable family for both scripts. Its width axis does the work a second typeface would.
const anek = Anek_Devanagari({ subsets: ["latin", "devanagari"], axes: ["wdth"], variable: "--font" });
const description = "Talk to Asha, a Hindi-English voice agent for lift emergencies. If she crashes mid-call, the alert still reaches a person.";
export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3010"),
  title: { default: "Midfloor: the lift line that keeps ringing", template: "%s | Midfloor" },
  description,
  openGraph: { title: "Stuck between floors? Asha picks up.", description, type: "website" },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#fcfcfe" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en" className={anek.variable}><body>{children}</body></html>;
}
