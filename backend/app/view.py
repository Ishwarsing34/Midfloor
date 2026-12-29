"""The full state of one visitor session, as the pages show it."""
from uuid import UUID

from .db import db


async def snapshot(session_id: UUID) -> dict:
    async with db.pool.acquire() as c, c.transaction(isolation="repeatable_read", readonly=True):
        calls = await c.fetch(
            """SELECT id, incident_id, provider, model, own_key, state, safety, agent_state, end_reason, summary, created_at, ended_at
               FROM calls WHERE session_id = $1 ORDER BY created_at DESC""", session_id)
        turns = await c.fetch(
            """SELECT t.id, t.call_id, t.role, t.text, t.created_at FROM call_turns t JOIN calls c ON c.id = t.call_id
               WHERE c.session_id = $1 ORDER BY t.spoken_at, t.id""", session_id)
        incidents = await c.fetch(
            """SELECT i.id, i.kind, i.state, i.priority, i.alert_state, i.people, i.injured, i.fault, i.maybe_place, i.created_at, i.resolved_at,
                 b.name AS building, b.area, l.label AS lift
               FROM incidents i LEFT JOIN lifts l ON l.id = i.lift_id LEFT JOIN buildings b ON b.id = l.building_id
               WHERE i.session_id = $1 AND i.state <> 'merged' ORDER BY i.priority, i.created_at DESC""", session_id)
        alerts = await c.fetch(
            """SELECT a.id, a.incident_id, a.status, a.attempt, a.created_at, a.expires_at, a.joined_at, s.name, s.title
               FROM alerts a JOIN staff s ON s.id = a.staff_id JOIN incidents i ON i.id = a.incident_id
               WHERE i.session_id = $1 ORDER BY a.attempt""", session_id)
        offers = await c.fetch(
            """SELECT o.id, o.incident_id, o.status, o.created_at, o.expires_at, x.name, x.area
               FROM job_offers o JOIN technicians x ON x.id = o.technician_id JOIN incidents i ON i.id = o.incident_id
               WHERE i.session_id = $1 ORDER BY o.created_at""", session_id)
        events = await c.fetch(
            """SELECT id, call_id, incident_id, type, details, created_at FROM incident_events
               WHERE session_id = $1 ORDER BY id DESC LIMIT 300""", session_id)
        now = await c.fetchval("SELECT clock_timestamp()")
    return {
        "now": now,  # lets pages count down correctly when their clock is wrong
        "calls": [dict(r) for r in calls], "turns": [dict(r) for r in turns],
        "incidents": [dict(r) for r in incidents], "alerts": [dict(r) for r in alerts],
        "offers": [dict(r) for r in offers], "events": [dict(r) for r in reversed(events)],
    }
