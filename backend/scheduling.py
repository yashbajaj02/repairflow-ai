from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from .db import connection
from .agents import explicit_cancel, mock_extract

IST = ZoneInfo("Asia/Kolkata")


class EventConflict(Exception):
    pass


class UnknownVisit(Exception):
    pass


def existing_event(event_id, visit_id, text, context=None):
    with connection() as conn:
        row = conn.execute("SELECT visit_id, transcript, result FROM call_responses WHERE event_id=%s",
                           (event_id,)).fetchone()
        if row:
            if (row["visit_id"] != visit_id or row["transcript"] != text
                    or row["result"].get("request_context", {}) != (context or {})):
                raise EventConflict("Event ID reused with different content")
            return row["result"]
    return None


def promote(conn, slot):
    waiting = conn.execute("""
      SELECT w.id,w.customer_id FROM waiting_list w JOIN customers c ON c.id=w.customer_id
      WHERE w.status='waiting' AND NOT c.opted_out ORDER BY w.priority LIMIT 1 FOR UPDATE OF w
    """).fetchone()
    if not waiting:
        return None
    visit = "promoted-" + waiting["id"]
    conn.execute("INSERT INTO visits VALUES (%s,%s,'booked')", (visit, waiting["customer_id"]))
    conn.execute("INSERT INTO schedule VALUES (%s,%s,%s,%s)",
                 (slot["slot_id"], slot["technician_id"], slot["starts_at"], visit))
    conn.execute("UPDATE waiting_list SET status='promoted' WHERE id=%s", (waiting["id"],))
    return visit


def apply_decision(state):
    """One transaction serializes allocation and records the event and Mongo outbox."""
    from psycopg.types.json import Jsonb
    event, visit, text = state["event_id"], state["visit_id"], state["text"]
    with connection() as conn:
        # This local, single-day scheduler serializes all mutations across API workers.
        conn.execute("SELECT pg_advisory_xact_lock(721901)")
        old = conn.execute("SELECT visit_id,transcript,result FROM call_responses WHERE event_id=%s", (event,)).fetchone()
        if old:
            context = {k: state[k] for k in ("resolve_id", "manual_action") if k in state}
            if (old["visit_id"] != visit or old["transcript"] != text
                    or old["result"].get("request_context", {}) != context):
                raise EventConflict("Event ID reused with different content")
            return old["result"]
        v = conn.execute("""SELECT v.*,c.opted_out FROM visits v JOIN customers c ON c.id=v.customer_id
                            WHERE v.id=%s FOR UPDATE OF v,c""", (visit,)).fetchone()
        if not v:
            raise UnknownVisit(visit)
        resolve_id = state.get("resolve_id")
        if resolve_id:
            review = conn.execute("SELECT * FROM review_items WHERE event_id=%s FOR UPDATE", (resolve_id,)).fetchone()
            if not review or review["visit_id"] != visit or review["resolved_by"]:
                raise EventConflict("Review is missing or already resolved")
        slot = conn.execute("SELECT * FROM schedule WHERE visit_id=%s", (visit,)).fetchone()
        intent = state["intent"]
        details = state.get("details", {})
        step, reason, message = "human_review", "Unclear response", "A human will review your request."
        promoted, alternatives = None, []
        if v["opted_out"]:
            step, reason, message = "blocked", "Customer has opted out", "Contact is blocked."
        elif intent == "opt_out":
            conn.execute("UPDATE customers SET opted_out=true WHERE id=%s", (v["customer_id"],))
            conn.execute("UPDATE waiting_list SET status='opted_out' WHERE customer_id=%s AND status='waiting'",
                         (v["customer_id"],))
            step, reason, message = "opt_out", "Customer requested no further calls", "Your do-not-call request is saved."
        elif intent == "retry":
            step, reason, message = "retry", "Invalid keypad selection", "Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
        elif intent == "unanswered":
            reason, message = "No answer; follow-up required", "No answer recorded. A follow-up is queued."
        elif intent == "urgent":
            reason, message = "Urgent appliance safety concern", "Stop using the appliance if safe to do so. A human will follow up."
        elif intent == "error":
            reason, message = "Extraction failed: " + state.get("error", "unknown"), "I could not verify your details. A human will follow up."
        elif intent == "question":
            evidence = state.get("evidence")
            if evidence:
                step, reason, message = "answer", "Matched evidence " + evidence["id"], evidence["answer"]
            else:
                reason, message = "No matching FAQ or price evidence", "I do not have a verified answer. A human will follow up."
        elif intent == "ambiguous":
            reason, message = "No specific time provided", "Please choose a specific time. A human can help."
        elif intent == "cancel":
            if state.get("manual_action") != "cancel" and text.strip() != "2" and not explicit_cancel(text):
                reason, message = "Cancellation needs explicit confirmation", "Please confirm whether you want to cancel."
            else:
                if slot:
                    conn.execute("DELETE FROM schedule WHERE visit_id=%s", (visit,))
                    conn.execute("UPDATE visits SET status='cancelled' WHERE id=%s", (visit,))
                    promoted = promote(conn, slot)
                step, reason, message = "cancelled", "Visit cancelled; freed slot offered to waiting list", "Your visit is cancelled."
        elif intent == "confirm":
            if slot and v["status"] in ("booked", "confirmed", "reschedule_needed"):
                conn.execute("UPDATE visits SET status='confirmed' WHERE id=%s", (visit,))
                step, reason, message = "confirmed", "Existing visit confirmed", "Confirmed. Please share the appliance problem, landmark and preferred time."
                if details.get("appliance_problem") and details.get("landmark"):
                    message = "Your visit and details are recorded."
            else:
                reason, message = "No active visit to confirm", "A human will help arrange a visit."
        elif intent == "close":
            step, reason, message = "review_closed", "Human marked the review resolved", "Review closed."
        elif intent in ("reschedule", "details"):
            preferred = details.get("preferred_time")
            if intent == "reschedule" and slot:
                conn.execute("UPDATE visits SET status='reschedule_needed' WHERE id=%s", (visit,))
            if intent == "details" and v["status"] == "confirmed" and details.get("appliance_problem") and details.get("landmark"):
                step, reason, message = "details_saved", "Visit details collected", "Your details are recorded."
            elif not preferred:
                if slot and intent == "reschedule":
                    conn.execute("UPDATE visits SET status='reschedule_needed' WHERE id=%s", (visit,))
                reason, message = "Specific time required", "Please share a specific time, appliance problem and landmark."
            elif mock_extract(text).preferred_time != preferred:
                reason, message = "Requested time could not be verified in the response", "Please confirm the specific time."
            elif not slot:
                reason, message = "No active slot to reschedule", "A human will help arrange a visit."
            else:
                available = conn.execute("""
                  SELECT s.id AS slot_id,s.technician_id,s.starts_at FROM slots s
                  LEFT JOIN schedule a ON a.slot_id=s.id
                  WHERE a.slot_id IS NULL AND (s.starts_at AT TIME ZONE 'Asia/Kolkata')::date =
                    (%s::timestamptz AT TIME ZONE 'Asia/Kolkata')::date
                    AND to_char(s.starts_at AT TIME ZONE 'Asia/Kolkata','HH24:MI')=%s
                  ORDER BY (s.technician_id=%s) DESC,s.technician_id LIMIT 1
                """, (slot["starts_at"], preferred, slot["technician_id"])).fetchone()
                if available:
                    conn.execute("DELETE FROM schedule WHERE visit_id=%s", (visit,))
                    conn.execute("INSERT INTO schedule VALUES (%s,%s,%s,%s)",
                                 (available["slot_id"], available["technician_id"], available["starts_at"], visit))
                    conn.execute("UPDATE visits SET status='confirmed' WHERE id=%s", (visit,))
                    promoted = promote(conn, slot)
                    step, reason, message = "rescheduled", "New slot allocated and old slot released", "Your new time is confirmed."
                else:
                    rows = conn.execute("""
                      SELECT DISTINCT to_char(s.starts_at AT TIME ZONE 'Asia/Kolkata','HH24:MI') AS time
                      FROM slots s LEFT JOIN schedule a ON a.slot_id=s.id
                      WHERE a.slot_id IS NULL AND (s.starts_at AT TIME ZONE 'Asia/Kolkata')::date =
                        (%s::timestamptz AT TIME ZONE 'Asia/Kolkata')::date ORDER BY time
                    """, (slot["starts_at"],)).fetchall()
                    alternatives = [r["time"] for r in rows]
                    reason, message = "Requested slot is full or unavailable", "That time is unavailable. Please choose an alternative."
        stages = state["stages"] + (["human_review"] if step == "human_review" else [])
        result = {"event_id": event, "visit_id": visit, "next_step": step, "reason": reason,
                  "message": message, "intent": intent, "details": details, "evidence": state.get("evidence"),
                  "stages": stages, "promoted_visit": promoted, "alternatives": alternatives}
        result["request_context"] = {k: state[k] for k in ("resolve_id", "manual_action") if k in state}
        conn.execute("INSERT INTO call_responses(event_id,visit_id,transcript,result) VALUES (%s,%s,%s,%s)",
                     (event, visit, text, Jsonb(result)))
        if resolve_id and step in ("confirmed", "cancelled", "rescheduled", "review_closed", "opt_out"):
            conn.execute("UPDATE review_items SET resolved_by=%s WHERE event_id=%s", (event, resolve_id))
        if step == "human_review":
            conn.execute("INSERT INTO review_items(event_id,visit_id,reason) VALUES (%s,%s,%s)", (event, visit, reason))
        stamp = datetime.now(timezone.utc).isoformat()
        common = {"visit_id": visit, "event_id": event, "created_at": stamp}
        doc = {"conversation": {**common, "text": text},
               "extraction": {**common, "details": details},
               "decision": {**common, "next_step": step, "reason": reason, "stages": stages}}
        conn.execute("INSERT INTO outbox(event_id,document) VALUES (%s,%s)", (event, Jsonb(doc)))
        return result
