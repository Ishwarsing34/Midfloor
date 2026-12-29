export type Call = {
  id: string; incident_id: string | null; provider: string; model: string; own_key: boolean;
  state: "live" | "ended"; safety: "unknown" | "trapped" | "clear";
  agent_state: "starting" | "live" | "quiet" | "lost" | "done";
  end_reason: string | null; summary: string | null; created_at: string; ended_at: string | null;
};
export type Turn = { id: number; call_id: string; role: "caller" | "asha"; text: string; created_at: string };
export type Incident = {
  id: string; kind: "trapped" | "fault"; state: "active" | "resolved"; priority: number;
  alert_state: "none" | "alerting" | "accepted" | "unanswered"; people: number | null; injured: string | null;
  fault: string | null; created_at: string; building: string | null; area: string | null; lift: string | null;
  maybe_place?: string | null;
};
export type Alert = {
  id: string; incident_id: string; status: "open" | "overdue" | "accepted" | "closed" | "lapsed";
  attempt: number; expires_at: string; joined_at: string | null; name: string; title: string;
};
export type Offer = {
  id: string; incident_id: string; status: "open" | "accepted" | "declined" | "expired" | "cancelled";
  expires_at: string; name: string; area: string;
};
export type Event = {
  id: number; call_id: string | null; incident_id: string | null; type: string;
  details: Record<string, string | number | boolean | null>; created_at: string;
};
export type State = {
  now: string; calls: Call[]; turns: Turn[]; incidents: Incident[]; alerts: Alert[]; offers: Offer[]; events: Event[];
};
export type Session = { id: string; token: string; staff_token: string; expires_at: string };
