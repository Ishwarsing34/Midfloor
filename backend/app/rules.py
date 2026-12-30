"""Every decision about incidents, alerts and technicians. Each function runs inside a Tx."""
from uuid import UUID, uuid4

from .config import settings
from .db import NotFound, Tx
from .match import clearly_named, match_building, match_lift, was_mentioned
from .safety import denies, is_plain_no, says_nobody, scan

_RANK = {"none": 0, "unanswered": 1, "alerting": 2, "accepted": 3}


async def get_call(t: Tx, call_id: UUID):
    call = await t.conn.fetchrow("SELECT * FROM calls WHERE id = $1 AND session_id = $2", call_id, t.session_id)
    if not call:
        raise NotFound("call")
    return call


async def get_incident(t: Tx, incident_id: UUID):
    row = await t.conn.fetchrow(
        "SELECT * FROM incidents WHERE id = $1 AND session_id = $2", incident_id, t.session_id
    )
    if not row:
        raise NotFound("incident")
    return row


async def _new_incident(t: Tx, call_id: UUID, kind: str, lift_id=None, people=None, injured=None, fault=None) -> UUID:
    incident_id = uuid4()
    await t.conn.execute(
        """INSERT INTO incidents (id, session_id, lift_id, kind, priority, people, injured, fault)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
        incident_id, t.session_id, lift_id, kind, 1 if kind == "trapped" else 3, people, injured, fault,
    )
    await t.conn.execute("UPDATE calls SET incident_id = $2 WHERE id = $1", call_id, incident_id)
    await t.event("incident_saved", call=call_id, incident=incident_id, kind=kind)
    return incident_id


async def _incident_for(t: Tx, call, kind: str) -> UUID:
    if call["incident_id"]:
        incident = await get_incident(t, call["incident_id"])
        if incident["state"] == "active":
            return incident["id"]
    return await _new_incident(t, call["id"], kind)


# --- Trapped path ---------------------------------------------------------------------------

async def raise_trapped(t: Tx, call_id: UUID, source: str, people: int | None = None, injured: str | None = None) -> UUID:
    """Mark the call as an emergency and make sure someone is being alerted. Safe to repeat."""
    call = await get_call(t, call_id)
    incident_id = await _incident_for(t, call, "trapped")
    first = call["safety"] != "trapped"
    await t.conn.execute("UPDATE calls SET safety = 'trapped' WHERE id = $1", call_id)
    await t.conn.execute(
        """UPDATE incidents SET kind = 'trapped', priority = 1,
             people = coalesce($2, people), injured = coalesce($3, injured) WHERE id = $1""",
        incident_id, people, injured,
    )
    await t.unschedule(call_id, "safety_check", "safety_deadline")
    if first:
        await t.event("trapped_reported", call=call_id, incident=incident_id, source=source, people=people, injured=injured)
    incident = await get_incident(t, incident_id)
    if incident["alert_state"] in ("none", "unanswered"):
        await _alert_next(t, incident_id)
    await _send_technician(t, incident_id)
    return incident_id


async def _alert_next(t: Tx, incident_id: UUID) -> None:
    staff = await t.conn.fetch("SELECT * FROM staff ORDER BY call_order")
    attempt = 1 + await t.conn.fetchval("SELECT coalesce(max(attempt), 0) FROM alerts WHERE incident_id = $1", incident_id)
    person = staff[(attempt - 1) % len(staff)]
    alert_id = uuid4()
    await t.conn.execute(
        """INSERT INTO alerts (id, incident_id, staff_id, attempt, expires_at)
           VALUES ($1,$2,$3,$4, clock_timestamp() + make_interval(secs => $5))""",
        alert_id, incident_id, person["id"], attempt, float(settings.alert_seconds),
    )
    await t.conn.execute("UPDATE incidents SET alert_state = 'alerting' WHERE id = $1", incident_id)
    await t.schedule("escalate", alert_id, settings.alert_seconds)
    await t.event("staff_alerted", incident=incident_id, name=person["name"], title=person["title"], attempt=attempt)


async def escalate(t: Tx, alert_id: UUID) -> None:
    alert = await t.conn.fetchrow("SELECT * FROM alerts WHERE id = $1", alert_id)
    if not alert or alert["status"] != "open":
        return
    incident = await get_incident(t, alert["incident_id"])
    if incident["state"] != "active" or incident["alert_state"] != "alerting":
        return
    await t.conn.execute("UPDATE alerts SET status = 'overdue' WHERE id = $1", alert_id)
    await t.event("alert_not_answered", incident=incident["id"], attempt=alert["attempt"])
    people = await t.conn.fetchval("SELECT count(*) FROM staff")
    if alert["attempt"] % (people * settings.alert_rounds) == 0:
        await t.conn.execute("UPDATE incidents SET alert_state = 'unanswered' WHERE id = $1", incident["id"])
        await t.event("nobody_answered", incident=incident["id"], alerts_sent=alert["attempt"])
    else:
        await _alert_next(t, incident["id"])


async def accept_alert(t: Tx, alert_id: UUID) -> dict:
    alert = await t.conn.fetchrow(
        """SELECT a.*, s.name FROM alerts a JOIN staff s ON s.id = a.staff_id
           JOIN incidents i ON i.id = a.incident_id WHERE a.id = $1 AND i.session_id = $2""",
        alert_id, t.session_id,
    )
    if not alert:
        raise NotFound("alert")
    if alert["status"] == "accepted":
        return {"accepted": True, "by": alert["name"], "incident_id": alert["incident_id"]}
    incident = await get_incident(t, alert["incident_id"])
    if alert["status"] not in ("open", "overdue") or incident["state"] != "active":
        winner = await t.conn.fetchval(
            "SELECT s.name FROM alerts a JOIN staff s ON s.id = a.staff_id WHERE a.incident_id = $1 AND a.status = 'accepted'",
            incident["id"],
        )
        return {"accepted": False, "by": winner, "incident_id": incident["id"]}
    await t.conn.execute("UPDATE alerts SET status = 'accepted', accepted_at = clock_timestamp() WHERE id = $1", alert_id)
    await _close_open_alerts(t, incident["id"])
    await t.unschedule(alert_id, "escalate")
    await t.conn.execute("UPDATE incidents SET alert_state = 'accepted' WHERE id = $1", incident["id"])
    await t.schedule("join_check", alert_id, settings.join_seconds)
    await t.event("alert_accepted", incident=incident["id"], name=alert["name"])
    return {"accepted": True, "by": alert["name"], "incident_id": incident["id"]}


async def _close_open_alerts(t: Tx, incident_id: UUID) -> None:
    closed = await t.conn.fetch(
        "UPDATE alerts SET status = 'closed' WHERE incident_id = $1 AND status IN ('open','overdue') RETURNING id", incident_id
    )
    for row in closed:
        await t.unschedule(row["id"], "escalate")


async def staff_joined(t: Tx, call_id: UUID) -> None:
    call = await get_call(t, call_id)
    if not call["incident_id"]:
        return
    alert = await t.conn.fetchrow(
        """UPDATE alerts a SET joined_at = clock_timestamp() FROM staff s
           WHERE a.incident_id = $1 AND a.status = 'accepted' AND a.joined_at IS NULL AND s.id = a.staff_id
           RETURNING a.id, s.name""",
        call["incident_id"],
    )
    if alert:
        await t.unschedule(alert["id"], "join_check")
        await t.event("staff_joined", call=call_id, incident=call["incident_id"], name=alert["name"])


async def join_check(t: Tx, alert_id: UUID) -> None:
    """Accepting is a promise. If the caller is still waiting and nobody came, alert the next person."""
    alert = await t.conn.fetchrow("SELECT * FROM alerts WHERE id = $1", alert_id)
    if not alert or alert["status"] != "accepted" or alert["joined_at"]:
        return
    incident = await get_incident(t, alert["incident_id"])
    waiting = await t.conn.fetchval(
        "SELECT count(*) FROM calls WHERE incident_id = $1 AND state = 'live'", incident["id"]
    )
    if incident["state"] != "active" or not waiting:
        return
    await t.conn.execute("UPDATE alerts SET status = 'lapsed' WHERE id = $1", alert_id)
    await t.event("staff_did_not_join", incident=incident["id"])
    await _alert_next(t, incident["id"])


# --- Safety question ------------------------------------------------------------------------

async def add_turn(t: Tx, call_id: UUID, item_id: str, role: str, text: str, at: float | None = None) -> None:
    turn_id = await t.conn.fetchval(
        """INSERT INTO call_turns (call_id, item_id, role, text, spoken_at)
           VALUES ($1,$2,$3,$4, coalesce(to_timestamp($5), clock_timestamp())) ON CONFLICT DO NOTHING RETURNING id""",
        call_id, item_id, role, text, at,
    )
    if turn_id is None or role != "caller":
        return
    call = await get_call(t, call_id)
    if call["safety"] == "trapped" or call["state"] != "live":
        return
    verdict = scan(text)
    if verdict is None:
        # A pause can cut "andar meri / behen hai" in two, so read it with the sentence before.
        before = await t.conn.fetchval(
            "SELECT text FROM call_turns WHERE call_id = $1 AND role = 'caller' AND id < $2 ORDER BY id DESC LIMIT 1", call_id, turn_id
        )
        if before and scan(before) is None:
            verdict = scan(f"{before} {text}")
    if verdict != "trapped":
        return
    await t.conn.execute("UPDATE calls SET flagged_turn = $2 WHERE id = $1", call_id, turn_id)
    await t.event("safety_words_heard", call=call_id, text=text)
    if call["asked_again"]:
        await raise_trapped(t, call_id, "transcript_check")
    else:
        await t.schedule("safety_check", call_id, settings.safety_check_seconds)


async def confirm_nobody_inside(t: Tx, call_id: UUID) -> dict:
    call = await get_call(t, call_id)
    if call["safety"] == "trapped":
        # Only a person may stand down an alert.
        await t.event("caller_says_nobody_inside", call=call_id, incident=call["incident_id"])
        return {"status": "staff_decides"}
    if call["safety"] == "clear" and call["flagged_turn"] is None:
        return {"status": "ok"}
    if call["safety"] == "unknown" and call["flagged_turn"] is None and not await _caller_said_nobody(t, call_id):
        return await report_unclear(t, call_id)
    if call["flagged_turn"] is not None:
        newer = await t.conn.fetch(
            "SELECT text FROM call_turns WHERE call_id = $1 AND role = 'caller' AND id > $2 ORDER BY id", call_id, call["flagged_turn"]
        )
        if not (call["asked_again"] and newer):
            await t.conn.execute("UPDATE calls SET asked_again = true WHERE id = $1", call_id)
            await t.schedule("safety_check", call_id, settings.contradiction_seconds)
            await t.event("answers_disagree", call=call_id)
            return {"status": "ask_again"}
        if not denies(newer[-1]["text"]) and not any(scan(r["text"]) == "clear" for r in newer):
            # The LLM still says "nobody", but the caller never did.
            await raise_trapped(t, call_id, "transcript_check")
            return {"status": "staff_alerted"}
    await t.conn.execute("UPDATE calls SET safety = 'clear', flagged_turn = NULL WHERE id = $1", call_id)
    await t.unschedule(call_id, "safety_check", "safety_deadline")
    await t.event("nobody_inside", call=call_id)
    return {"status": "ok"}


async def _caller_said_nobody(t: Tx, call_id: UUID) -> bool:
    """Whether any of the caller's last three sentences backs up the AI's "nobody is inside"."""
    turns = await t.conn.fetch("SELECT role, text FROM call_turns WHERE call_id = $1 ORDER BY spoken_at, id", call_id)
    question, answers = "", []
    for turn in turns:
        if turn["role"] == "asha":
            question = turn["text"]
        else:
            answers.append((turn["text"], question))
    return any(says_nobody(text, asked) for text, asked in answers[-3:])


async def report_unclear(t: Tx, call_id: UUID) -> dict:
    call = await get_call(t, call_id)
    if call["safety"] != "unknown":
        return {"status": "ok"}
    count = await t.conn.fetchval("UPDATE calls SET unclear_count = unclear_count + 1 WHERE id = $1 RETURNING unclear_count", call_id)
    if count < 2:
        await t.event("answer_unclear", call=call_id)
        return {"status": "ask_again"}
    await raise_trapped(t, call_id, "unclear_answer")
    return {"status": "staff_alerted"}


async def answer_not_recorded(t: Tx, call_id: UUID) -> dict:
    """The LLM replied to the safety question without recording an answer, so plain code records one."""
    call = await get_call(t, call_id)
    if call["safety"] != "unknown" or call["flagged_turn"] is not None:
        return {"status": "ok"}  # already decided, or the check on the caller's words is about to decide
    said = await t.conn.fetchval("SELECT text FROM call_turns WHERE call_id = $1 AND role = 'caller' ORDER BY id DESC LIMIT 1", call_id)
    if scan(said or "") == "clear":
        return await confirm_nobody_inside(t, call_id)
    return await report_unclear(t, call_id)


async def may_end(t: Tx, call_id: UUID, solved: bool) -> dict:
    """The caller is done. Asha may hang up, unless someone could still be inside.

    `solved` means plain code heard the caller say so. The LLM's opinion alone is not enough.
    """
    call = await get_call(t, call_id)
    if call["safety"] == "unknown" or (call["safety"] == "clear" and call["flagged_turn"] is not None):
        return {"status": "ask_if_clear"}
    if call["safety"] == "trapped":
        last = await t.conn.fetchrow("SELECT text, created_at FROM call_turns WHERE call_id = $1 AND role = 'caller' ORDER BY id DESC LIMIT 1", call_id)
        said = last["text"] if last else ""
        asked = await t.conn.fetchval("SELECT max(created_at) FROM incident_events WHERE call_id = $1 AND type = 'asked_if_out'", call_id)
        answered = asked is not None and last is not None and last["created_at"] > asked
        if scan(said) == "trapped" or not (solved or (answered and not is_plain_no(said))):
            await t.event("asked_if_out", call=call_id, incident=call["incident_id"])
            return {"status": "ask_if_out"}
    if solved:
        # The alert and the incident stay open: only a person may stand them down.
        await t.event("caller_says_solved", call=call_id, incident=call["incident_id"])
    return {"status": "goodbye"}


async def safety_check(t: Tx, call_id: UUID) -> None:
    call = await get_call(t, call_id)
    if call["safety"] != "trapped" and call["flagged_turn"] is not None:
        await raise_trapped(t, call_id, "transcript_check")


async def safety_deadline(t: Tx, call_id: UUID) -> None:
    call = await get_call(t, call_id)
    if call["safety"] == "unknown" and call["state"] == "live":
        await raise_trapped(t, call_id, "no_clear_answer")


# --- Location -------------------------------------------------------------------------------

async def set_location(t: Tx, call_id: UUID, building: str, lift: str | None) -> dict:
    call = await get_call(t, call_id)
    buildings = [dict(r) for r in await t.conn.fetch("SELECT * FROM buildings ORDER BY id")]
    match = match_building(building, buildings)
    turns = await t.conn.fetch("SELECT role, text, created_at FROM call_turns WHERE call_id = $1 ORDER BY created_at, id", call_id)
    if (guess := match.found or match.likely) and any(r["role"] == "caller" for r in turns) and not was_mentioned(guess, [r["text"] for r in turns]):
        await t.event("guess_refused", call=call_id, building=guess["name"])
        return {"status": "not_mentioned"}
    unsure = match.likely or (match.found if await _must_ask(t, call_id, match.found, buildings, turns) else None)
    if unsure:
        name = unsure["name"]
        await t.event("building_unsure", call=call_id, building=name)
        await _note_place(t, call, f"Probably {name}{f', lift {lift}' if lift else ''}. Check with the caller.")
        return {"status": "confirm_building", "building": name}
    if not match.found:
        return {
            "status": "which_building" if match.options else "building_not_found",
            "options": [b["name"] for b in (match.options or buildings)],
        }
    lifts = [dict(r) for r in await t.conn.fetch("SELECT * FROM lifts WHERE building_id = $1 ORDER BY id", match.found["id"])]
    chosen = match_lift(lift, lifts)
    if not chosen:
        await _note_place(t, call, f"{match.found['name']}, {match.found['area']}. Lift not known yet.")
        return {"status": "which_lift", "building": match.found["name"], "options": [x["label"] for x in lifts]}

    kind = "trapped" if call["safety"] == "trapped" else "fault"
    incident = await get_incident(t, await _incident_for(t, call, kind))
    place = {"building": match.found["name"], "lift": chosen["label"], "area": match.found["area"]}
    if incident["lift_id"] == chosen["id"]:
        return {"status": "ok", **place}

    # A corrected answer must not move another caller's incident.
    others = await t.conn.fetchval("SELECT count(*) FROM calls WHERE incident_id = $1 AND id <> $2", incident["id"], call_id)
    if incident["lift_id"] and others:
        await t.event("caller_split_off", call=call_id, incident=incident["id"])
        incident = await get_incident(
            t, await _new_incident(t, call_id, kind, None, incident["people"], incident["injured"], incident["fault"])
        )

    existing = await t.conn.fetchrow(
        "SELECT * FROM incidents WHERE session_id = $1 AND lift_id = $2 AND state = 'active' AND id <> $3",
        t.session_id, chosen["id"], incident["id"],
    )
    if existing:
        incident_id = await _merge(t, incident, existing)
    else:
        incident_id = incident["id"]
        await t.conn.execute("UPDATE incidents SET lift_id = $2 WHERE id = $1", incident_id, chosen["id"])
        if incident["lift_id"]:
            await _cancel_offers(t, incident_id)  # it was sent to the wrong building
    await t.event("location_set", call=call_id, incident=incident_id, **place)

    merged = await get_incident(t, incident_id)
    if kind == "trapped" and merged["alert_state"] in ("none", "unanswered"):
        await _alert_next(t, incident_id)
    await _send_technician(t, incident_id)
    return {"status": "ok", "already_reported": bool(existing), **place}


async def _must_ask(t: Tx, call_id: UUID, building: dict | None, buildings: list[dict], turns: list) -> bool:
    """Whether the caller still has to confirm this building, because their words only came close to it."""
    heard = [r["created_at"] for r in turns if r["role"] == "caller"]
    if not building or not heard:
        return False
    # What Asha said counts only once the caller has answered it.
    if clearly_named(building, buildings, [r["text"] for r in turns if r["role"] == "caller" or r["created_at"] < heard[-1]]):
        return False
    asked = await t.conn.fetchval(
        "SELECT min(created_at) FROM incident_events WHERE call_id = $1 AND type = 'building_unsure' AND details->>'building' = $2",
        call_id, building["name"])
    return not (asked and asked < heard[-1])  # ask once, never in a loop


async def _note_place(t: Tx, call, place: str) -> None:
    """In an emergency, staff see a half-known place at once instead of nothing."""
    if call["safety"] != "trapped" or not call["incident_id"]:
        return
    changed = await t.conn.fetchval(
        "UPDATE incidents SET maybe_place = $2 WHERE id = $1 AND lift_id IS NULL AND maybe_place IS DISTINCT FROM $2 RETURNING id",
        call["incident_id"], place)
    if changed:
        await t.event("location_unsure", call=call["id"], incident=changed, place=place)


async def take_notes(t: Tx, call_id: UUID, building: str | None, lift: str | None, people: int | None, injured: str | None) -> dict:
    """Details heard while a staff member talks to the caller. They fill in the open incident and
    never start a new one, so nothing said here can ring staff who have just closed it."""
    call = await get_call(t, call_id)
    incident = await get_incident(t, call["incident_id"]) if call["incident_id"] else None
    if not incident or incident["state"] != "active":
        return {"status": "ok"}
    if incident["kind"] == "trapped" and ((people and people != incident["people"]) or (injured and injured != incident["injured"])):
        await t.conn.execute(
            "UPDATE incidents SET people = coalesce($2, people), injured = coalesce($3, injured) WHERE id = $1", incident["id"], people, injured)
        await t.event("note_taken", call=call_id, incident=incident["id"], people=people, injured=injured)
    return await set_location(t, call_id, building, lift) if building else {"status": "ok"}


async def _merge(t: Tx, source, target) -> UUID:
    """Two reports, one lift: keep the older incident and the alert that got furthest."""
    kind = "trapped" if "trapped" in (source["kind"], target["kind"]) else "fault"
    if _RANK[source["alert_state"]] > _RANK[target["alert_state"]]:
        await _close_open_alerts(t, target["id"])
        base = await t.conn.fetchval("SELECT coalesce(max(attempt), 0) FROM alerts WHERE incident_id = $1", target["id"])
        # Timers belong to the alert, so they keep running after the move.
        await t.conn.execute(
            "UPDATE alerts SET incident_id = $2, attempt = attempt + $3 WHERE incident_id = $1", source["id"], target["id"], base
        )
        alert_state = source["alert_state"]
    else:
        await _close_open_alerts(t, source["id"])
        alert_state = target["alert_state"]
    has_offer = await t.conn.fetchval(
        "SELECT 1 FROM job_offers WHERE incident_id = $1 AND status IN ('open','accepted')", target["id"]
    )
    if has_offer:
        await _cancel_offers(t, source["id"])
    else:
        await t.conn.execute("UPDATE job_offers SET incident_id = $2 WHERE incident_id = $1", source["id"], target["id"])
    await t.conn.execute(
        """UPDATE incidents SET kind = $2, priority = $3, alert_state = $4, people = coalesce($5, people),
             injured = coalesce($6, injured), fault = coalesce(fault, $7) WHERE id = $1""",
        target["id"], kind, 1 if kind == "trapped" else 3, alert_state, source["people"], source["injured"], source["fault"],
    )
    await t.conn.execute("UPDATE calls SET incident_id = $2 WHERE incident_id = $1", source["id"], target["id"])
    await t.conn.execute("UPDATE incidents SET state = 'merged', merged_into = $2 WHERE id = $1", source["id"], target["id"])
    await t.event("reports_merged", incident=target["id"], merged=str(source["id"]))
    return target["id"]


# --- Normal path and technicians ------------------------------------------------------------

async def report_fault(t: Tx, call_id: UUID, description: str) -> dict:
    call = await get_call(t, call_id)
    if call["safety"] == "unknown":
        return {"status": "ask_safety_first"}
    incident_id = await _incident_for(t, call, "trapped" if call["safety"] == "trapped" else "fault")
    await t.conn.execute("UPDATE incidents SET fault = $2 WHERE id = $1", incident_id, description)
    await t.event("fault_saved", call=call_id, incident=incident_id, fault=description)
    return {"status": "ok"}


async def book_technician(t: Tx, call_id: UUID) -> dict:
    call = await get_call(t, call_id)
    if call["safety"] == "unknown":
        return {"status": "ask_safety_first"}
    incident = await get_incident(t, call["incident_id"]) if call["incident_id"] else None
    if not incident or incident["state"] != "active" or not incident["lift_id"]:
        return {"status": "need_location"}
    if incident["kind"] == "fault" and not incident["fault"]:
        return {"status": "need_fault"}
    name = await _offer_next(t, incident["id"])
    return {"status": "ok", "technician": name} if name else {"status": "no_technician"}


async def _send_technician(t: Tx, incident_id: UUID) -> None:
    """Emergencies get a technician as soon as the lift is known, without waiting for the agent."""
    incident = await get_incident(t, incident_id)
    if incident["kind"] == "trapped" and incident["lift_id"]:
        await _offer_next(t, incident_id)


async def _offer_next(t: Tx, incident_id: UUID) -> str | None:
    current = await t.conn.fetchval(
        """SELECT x.name FROM job_offers o JOIN technicians x ON x.id = o.technician_id
           WHERE o.incident_id = $1 AND o.status IN ('open','accepted')""", incident_id,
    )
    if current:
        return current
    tech = await t.conn.fetchrow(
        """SELECT x.* FROM incidents i JOIN lifts l ON l.id = i.lift_id JOIN buildings b ON b.id = l.building_id
             CROSS JOIN technicians x
           WHERE i.id = $1
             AND NOT EXISTS (SELECT 1 FROM job_offers o WHERE o.incident_id = i.id AND o.technician_id = x.id AND o.status <> 'cancelled')
             AND NOT EXISTS (SELECT 1 FROM job_offers o JOIN incidents j ON j.id = o.incident_id
                             WHERE o.technician_id = x.id AND o.status IN ('open','accepted')
                               AND j.state = 'active' AND j.session_id = i.session_id)
           ORDER BY (x.area = b.area) DESC, (x.skill = CASE i.kind WHEN 'trapped' THEN 'rescue' ELSE 'general' END) DESC, x.id
           LIMIT 1""", incident_id,
    )
    if not tech:
        await t.event("no_technician_free", incident=incident_id)
        return None
    offer_id = uuid4()
    await t.conn.execute(
        """INSERT INTO job_offers (id, incident_id, technician_id, expires_at)
           VALUES ($1,$2,$3, clock_timestamp() + make_interval(secs => $4))""",
        offer_id, incident_id, tech["id"], float(settings.offer_seconds),
    )
    await t.schedule("offer_expiry", offer_id, settings.offer_seconds)
    await t.event("technician_offered", incident=incident_id, name=tech["name"], area=tech["area"])
    return tech["name"]


async def _cancel_offers(t: Tx, incident_id: UUID) -> None:
    rows = await t.conn.fetch(
        "UPDATE job_offers SET status = 'cancelled' WHERE incident_id = $1 AND status IN ('open','accepted') RETURNING id", incident_id
    )
    for row in rows:
        await t.unschedule(row["id"], "offer_expiry")


async def answer_offer(t: Tx, offer_id: UUID, answer: str) -> dict:
    """answer: accepted, declined or expired. Only an open offer can change."""
    offer = await t.conn.fetchrow(
        """SELECT o.*, x.name FROM job_offers o JOIN technicians x ON x.id = o.technician_id
           JOIN incidents i ON i.id = o.incident_id WHERE o.id = $1 AND i.session_id = $2""", offer_id, t.session_id,
    )
    if not offer:
        raise NotFound("offer")
    if offer["status"] != "open":
        return {"status": offer["status"]}
    await t.conn.execute("UPDATE job_offers SET status = $2 WHERE id = $1", offer_id, answer)
    await t.unschedule(offer_id, "offer_expiry")
    await t.event(f"technician_{answer}", incident=offer["incident_id"], name=offer["name"])
    if answer != "accepted" and (await get_incident(t, offer["incident_id"]))["state"] == "active":
        await _offer_next(t, offer["incident_id"])
    return {"status": answer}


async def resolve(t: Tx, incident_id: UUID) -> None:
    incident = await get_incident(t, incident_id)
    if incident["state"] != "active":
        return
    await _close_open_alerts(t, incident_id)
    for row in await t.conn.fetch("SELECT id FROM alerts WHERE incident_id = $1 AND status = 'accepted'", incident_id):
        await t.unschedule(row["id"], "join_check")
    for row in await t.conn.fetch(
        "UPDATE job_offers SET status = 'cancelled' WHERE incident_id = $1 AND status = 'open' RETURNING id", incident_id
    ):
        await t.unschedule(row["id"], "offer_expiry")
    await t.conn.execute("UPDATE incidents SET state = 'resolved', resolved_at = clock_timestamp() WHERE id = $1", incident_id)
    await t.event("incident_resolved", incident=incident_id)


# --- Call lifecycle -------------------------------------------------------------------------

async def agent_lost(t: Tx, call_id: UUID, reason: str) -> None:
    call = await get_call(t, call_id)
    if call["state"] != "live" or call["agent_state"] in ("lost", "done"):
        return
    await t.conn.execute("UPDATE calls SET agent_state = 'lost' WHERE id = $1", call_id)
    await t.event("agent_lost", call=call_id, incident=call["incident_id"], reason=reason, safety=call["safety"])
    # Nobody is left to ask the safety question, so a person has to.
    if call["safety"] != "trapped" and (call["safety"] == "unknown" or call["flagged_turn"] is not None):
        await raise_trapped(t, call_id, "agent_lost")
    elif call["agent_state"] != "quiet":  # quiet means a staff member is on the call
        await caller_alone(t, call_id)


async def caller_alone(t: Tx, call_id: UUID) -> None:
    """Asha is gone and the staff member who joined has left: someone else must be alerted."""
    call = await get_call(t, call_id)
    if call["state"] != "live" or call["agent_state"] != "lost" or call["safety"] != "trapped":
        return
    incident = await get_incident(t, call["incident_id"])
    if incident["state"] != "active" or incident["alert_state"] != "accepted":
        return
    left = await t.conn.fetchval(
        "UPDATE alerts SET status = 'lapsed' WHERE incident_id = $1 AND status = 'accepted' AND joined_at IS NOT NULL RETURNING id",
        incident["id"],
    )
    if left:  # someone who accepted but has not joined yet is covered by the join check
        await t.event("caller_alone", call=call_id, incident=incident["id"])
        await _alert_next(t, incident["id"])


async def end_call(t: Tx, call_id: UUID, reason: str) -> bool:
    call = await get_call(t, call_id)
    if call["state"] != "live":
        return False
    spoke = await t.conn.fetchval("SELECT count(*) FROM call_turns WHERE call_id = $1 AND role = 'caller'", call_id)
    if call["safety"] != "trapped" and (call["flagged_turn"] is not None or (call["safety"] == "unknown" and spoke)):
        await raise_trapped(t, call_id, "call_dropped")
    await t.conn.execute("DELETE FROM session_keys WHERE call_id = $1", call_id)
    await t.unschedule(call_id, "agent_watch", "agent_missing", "call_limit", "safety_check", "safety_deadline")
    await t.event("call_ended", call=call_id, incident=call["incident_id"], reason=reason)
    await t.conn.execute(
        """UPDATE calls SET state = 'ended', end_reason = $2, ended_at = clock_timestamp(), summary = $3,
             agent_state = CASE agent_state WHEN 'lost' THEN 'lost' ELSE 'done' END WHERE id = $1""",
        call_id, reason, await _summary(t, call_id),
    )
    return True


async def _summary(t: Tx, call_id: UUID) -> str:
    """Built from saved records, so it can only state what happened."""
    r = await t.conn.fetchrow(
        """SELECT c.safety, i.kind, i.people, i.injured, i.fault, i.alert_state, b.name AS building, l.label,
             (SELECT s.name FROM alerts a JOIN staff s ON s.id = a.staff_id WHERE a.incident_id = i.id AND a.status = 'accepted') AS staff,
             (SELECT x.name FROM job_offers o JOIN technicians x ON x.id = o.technician_id
               WHERE o.incident_id = i.id AND o.status IN ('open','accepted')) AS tech
           FROM calls c LEFT JOIN incidents i ON i.id = c.incident_id
             LEFT JOIN lifts l ON l.id = i.lift_id LEFT JOIN buildings b ON b.id = l.building_id WHERE c.id = $1""", call_id,
    )
    if r["safety"] == "trapped":
        who = f"{r['people']} people" if r["people"] and r["people"] > 1 else "1 person" if r["people"] else "Someone"
        parts = [f"{who} reported trapped" + (f" ({r['injured']})" if r["injured"] else "")]
    elif r["fault"]:
        parts = [f"Fault: {r['fault']}"]
    else:
        parts = ["Nothing was reported"]
    if r["kind"]:
        parts.append(f"{r['building']}, lift {r['label']}" if r["building"] else "Location not given")
    if r["staff"]:
        parts.append(f"{r['staff']} accepted the alert")
    elif r["alert_state"] == "unanswered":
        parts.append("Nobody answered the alerts")
    if r["tech"]:
        parts.append(f"{r['tech']} was sent the job")
    return ". ".join(parts) + "."


async def call_view(t: Tx, call_id: UUID) -> dict:
    """What the agent may know about its call. The backend picks the step, not the LLM."""
    r = await t.conn.fetchrow(
        """SELECT c.*, i.lift_id, i.fault, i.alert_state,
             (SELECT s.name FROM alerts a JOIN staff s ON s.id = a.staff_id WHERE a.incident_id = i.id AND a.status = 'accepted') AS staff,
             EXISTS (SELECT 1 FROM job_offers o WHERE o.incident_id = i.id AND o.status IN ('open','accepted')) AS booked
           FROM calls c LEFT JOIN incidents i ON i.id = c.incident_id WHERE c.id = $1""", call_id,
    )
    if r["safety"] == "trapped":
        step = "emergency"
    elif r["safety"] == "unknown":
        step = "safety"
    elif not (r["lift_id"] and r["fault"]):
        step = "fault"
    else:
        step = "close" if r["booked"] else "confirm"
    return {
        "step": step, "live": r["state"] == "live", "stop": r["break_requested"] or r["agent_state"] == "lost",
        "has_location": bool(r["lift_id"]), "alert_state": r["alert_state"] or "none", "staff_name": r["staff"],
    }
