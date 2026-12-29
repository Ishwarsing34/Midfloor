"use client";
import { useEffect, useState } from "react";
import { Bar, Ground } from "@/components/Bar";
import { StaffPanel } from "@/components/StaffPanel";
import { SystemView } from "@/components/SystemView";
import { useLive } from "@/lib/api";

export default function Staff() {
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => setToken(location.hash.slice(1)), []);
  const { state, link, skew } = useLive(token || undefined);
  if (token === "") {
    return <><Bar /><main><p className="loading">This page needs a staff link. Open the demo and press Copy staff link.</p></main></>;
  }
  if (link === "expired") {
    return <><Bar /><main><p className="loading">This staff link has expired. Copy a new one from the demo page.</p></main></>;
  }
  return (
    <>
      <Bar link={token ? link : undefined} />
      <main className="staff-only">
        {token && <StaffPanel token={token} state={state} skew={skew} sameDevice={false} />}
        <SystemView state={state} call={state?.calls[0]} />
      </main>
      <Ground />
    </>
  );
}
