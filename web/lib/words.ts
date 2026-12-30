import type { Event } from "./types";

const REASON: Record<string, string> = {
  asha: "Asha reported it", transcript_check: "the transcript check caught it", unclear_answer: "the caller was unclear twice",
  no_clear_answer: "there was no clear answer in time", agent_lost: "Asha was lost before the caller answered",
  call_dropped: "the call dropped before a clear answer", llm_failed: "the AI model failed",
  never_joined: "she never joined", stopped_responding: "she stopped responding", left_the_call: "she left the call",
  caller_hung_up: "the caller hung up", caller_left: "the caller left", time_limit: "the time limit was reached",
  solved: "the caller said the problem is solved", asha_said_goodbye: "Asha said goodbye",
  could_not_connect: "the call could not connect", room_closed: "the room closed",
};
const why = (v: unknown) => REASON[String(v)] ?? String(v);

export type Tone = "red" | "good" | "plain";

/** Plain words for each saved event. */
export function describe(e: Event): { text: string; tone: Tone } {
  const d = e.details;
  const say = (text: string, tone: Tone = "plain") => ({ text, tone });
  switch (e.type) {
    case "call_started": return say(`Call started with ${d.model}${d.own_key ? ", your key" : ""}`);
    case "agent_joined": return say("Asha joined");
    case "safety_words_heard": return say("Transcript check heard trapped-person words", "red");
    case "trapped_reported": return say(`Emergency saved: ${why(d.source)}`, "red");
    case "answers_disagree": return say("The AI and the transcript disagree, so Asha asks again");
    case "answer_unclear": return say("Unclear answer, so Asha asks once more");
    case "nobody_inside": return say("Caller confirmed nobody is inside", "good");
    case "caller_says_nobody_inside": return say("Caller now says nobody is inside. Staff decide.");
    case "asked_if_out": return say("Asha asks if everyone is out before ending the call");
    case "caller_says_solved": return say(e.incident_id ? "Caller says the problem is solved. Staff decide." : "Caller says the problem is solved", "good");
    case "incident_saved": return say("Incident saved");
    case "staff_alerted": return say(`Alert ${d.attempt} sent to ${d.name}, ${String(d.title).toLowerCase()}`, "red");
    case "alert_not_answered": return say(`Alert ${d.attempt} was not answered in time`);
    case "nobody_answered": return say("Nobody answered. Caller told to ring 112.", "red");
    case "alert_accepted": return say(`${d.name} accepted the alert`, "good");
    case "staff_joined": return say(`${d.name} joined the call`, "good");
    case "staff_did_not_join": return say("Accepted, but never joined. Alerting the next person.", "red");
    case "caller_alone": return say("The caller is alone on the line. Alerting the next person.", "red");
    case "location_set": return say(`Location: ${d.building}, lift ${d.lift}`);
    case "guess_refused": return say(`The AI guessed ${d.building}, which nobody had said, so it was not saved`);
    case "building_unsure": return say(`It only sounded like ${d.building}, so Asha asks before saving it`);
    case "location_unsure": return say(String(d.place));
    case "note_taken": return say(`Asha noted: ${[d.people && `${d.people} inside`, d.injured].filter(Boolean).join(", ")}`);
    case "reports_merged": return say("Same lift as an open incident, so the reports were merged");
    case "caller_split_off": return say("Caller corrected the lift, so they have their own incident");
    case "fault_saved": return say(`Fault: ${d.fault}`);
    case "technician_offered": return say(`Job offered to ${d.name}, ${d.area}`);
    case "technician_accepted": return say(`${d.name} took the job`, "good");
    case "technician_declined": return say(`${d.name} declined the job`);
    case "technician_expired": return say(`${d.name} did not answer the job offer`);
    case "no_technician_free": return say("No technician is free", "red");
    case "incident_resolved": return say("Incident closed by staff", "good");
    case "break_pressed": return say("Crash Asha pressed");
    case "agent_lost": return say(`Asha is lost: ${why(d.reason)}`, "red");
    case "asha_quiet": return say("Asha went quiet for the staff member");
    case "asha_back": return say("Staff left, so Asha is back");
    case "caller_interrupted": return say("Caller interrupted, and Asha stopped talking");
    case "visitor_key_failed": return say("Your key failed, so the call moved to the project's own model", "red");
    case "backup_model": return say("The AI model stopped answering, so the backup took over");
    case "call_ended": return say(`Call ended: ${why(d.reason)}`);
    default: return say(e.type.replaceAll("_", " "));
  }
}

/** 1810 becomes "1,810 ms". */
export const ms = (n: number) => `${Math.round(n).toLocaleString("en-US")} ms`;

export const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
