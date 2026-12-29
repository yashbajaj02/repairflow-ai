from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import re
from .db import connection
from .agents import explicit_cancel, mock_extract

IST = ZoneInfo("Asia/Kolkata")


class EventConflict(Exception):
    pass


class UnknownVisit(Exception):
    pass


def explicit_reschedule(text):
    s = text.lower()
    if re.search(r"(?:do not|don't|dont|never|not)\s+(?:want to\s+)?reschedule", s) or "समय मत बदल" in s or "समय नहीं बदल" in s:
        return False
    return any(word in s for word in ("reschedule", "समय बदल", "फिर से तय"))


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
      WHERE w.status='waiting' AND NOT c.opted_out AND NOT EXISTS (
        SELECT 1 FROM visits v JOIN schedule a ON a.visit_id=v.id WHERE v.customer_id=c.id)
      ORDER BY w.priority LIMIT 1 FOR UPDATE OF w
    """).fetchone()
    if not waiting:
        return None
    visit = "promoted-" + waiting["id"]
    conn.execute("INSERT INTO visits VALUES (%s,%s,'booked')", (visit, waiting["customer_id"]))
    conn.execute("INSERT INTO schedule VALUES (%s,%s,%s,%s)",
                 (slot["slot_id"], slot["technician_id"], slot["starts_at"], visit))
    conn.execute("UPDATE waiting_list SET status='promoted' WHERE id=%s", (waiting["id"],))
    # A reserved slot is only an offer until the waiting customer accepts.
    conn.execute("""INSERT INTO slot_offers(visit_id,waiting_id,slot_id,status,expires_at)
      VALUES (%s,%s,%s,'pending',now()+interval '15 minutes')""",
                 (visit, waiting["id"], slot["slot_id"]))
    return visit


def expire_offers(conn):
    """Caller holds the scheduler lock. Release expired holds and offer the slot onward."""
    rows = conn.execute("""SELECT o.visit_id,a.slot_id,a.technician_id,a.starts_at
      FROM slot_offers o JOIN schedule a ON a.visit_id=o.visit_id
      WHERE o.status='pending' AND o.expires_at<=now() FOR UPDATE OF o""").fetchall()
    for row in rows:
        conn.execute("UPDATE slot_offers SET status='expired',decided_at=now() WHERE visit_id=%s", (row["visit_id"],))
        conn.execute("DELETE FROM schedule WHERE visit_id=%s", (row["visit_id"],))
        conn.execute("UPDATE visits SET status='cancelled' WHERE id=%s", (row["visit_id"],))
        promote(conn, row)


def timetable():
    with connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(721901)")
        expire_offers(conn)
        slots = conn.execute("""SELECT s.id AS slot_id,s.starts_at,s.ends_at,t.name AS technician,
          t.id AS technician_id,a.visit_id,c.name AS customer,v.status,o.status AS offer_status,o.expires_at
          FROM slots s JOIN technicians t ON t.id=s.technician_id
          LEFT JOIN schedule a ON a.slot_id=s.id LEFT JOIN visits v ON v.id=a.visit_id
          LEFT JOIN customers c ON c.id=v.customer_id LEFT JOIN slot_offers o ON o.visit_id=v.id
          ORDER BY t.id,s.starts_at""").fetchall()
        offers = conn.execute("""SELECT o.*,c.name AS customer,s.starts_at,t.name AS technician
          FROM slot_offers o JOIN visits v ON v.id=o.visit_id JOIN customers c ON c.id=v.customer_id
          JOIN slots s ON s.id=o.slot_id JOIN technicians t ON t.id=s.technician_id
          ORDER BY o.expires_at DESC""").fetchall()
        return {"slots": slots, "offers": offers}


def apply_decision(state):
    """One transaction serializes allocation and records the event and Mongo outbox."""
    from psycopg.types.json import Jsonb
    event, visit, text = state["event_id"], state["visit_id"], state["text"]
    with connection() as conn:
        # This local, single-day scheduler serializes all mutations across API workers.
        conn.execute("SELECT pg_advisory_xact_lock(721901)")
        expire_offers(conn)
        old = conn.execute("SELECT visit_id,transcript,result FROM call_responses WHERE event_id=%s", (event,)).fetchone()
        if old:
            context = {k: state[k] for k in ("resolve_id", "manual_action", "selected_slot_id", "customer_consent") if k in state}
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
        offer = conn.execute("SELECT status FROM slot_offers WHERE visit_id=%s", (visit,)).fetchone()
        pending_offer = bool(offer and offer["status"] == "pending")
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
            if pending_offer and slot:
                conn.execute("UPDATE slot_offers SET status='rejected',decided_at=now() WHERE visit_id=%s", (visit,))
                conn.execute("DELETE FROM schedule WHERE visit_id=%s", (visit,))
                conn.execute("UPDATE visits SET status='cancelled' WHERE id=%s", (visit,))
                promoted = promote(conn, slot)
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
        elif state.get("manual_action") in ("confirm", "cancel") and not state.get("customer_consent"):
            reason, message = "Customer consent is required", "Please verify the customer agreed to this action."
        elif intent == "cancel":
            if state.get("manual_action") != "cancel" and text.strip() != "2" and not explicit_cancel(text):
                reason, message = "Cancellation needs explicit confirmation", "Please confirm whether you want to cancel."
            else:
                if slot:
                    if pending_offer:
                        conn.execute("UPDATE slot_offers SET status='rejected',decided_at=now() WHERE visit_id=%s", (visit,))
                    conn.execute("DELETE FROM schedule WHERE visit_id=%s", (visit,))
                    conn.execute("UPDATE visits SET status='cancelled' WHERE id=%s", (visit,))
                    promoted = promote(conn, slot)
                step, reason, message = "cancelled", ("Simulated offer declined; slot released" if pending_offer else
                    "Visit cancelled; freed slot offered to waiting list"), ("Offer declined." if pending_offer else "Your visit is cancelled.")
        elif intent == "confirm":
            if slot and v["status"] in ("booked", "confirmed", "reschedule_needed"):
                conn.execute("UPDATE visits SET status='confirmed' WHERE id=%s", (visit,))
                if pending_offer:
                    conn.execute("UPDATE slot_offers SET status='accepted',decided_at=now() WHERE visit_id=%s", (visit,))
                step, reason, message = "confirmed", "Existing visit confirmed", "Confirmed. Please share the appliance problem, landmark and preferred time."
                if pending_offer:
                    reason, message = "Simulated offer accepted; assignment confirmed", "Your offered visit is confirmed."
                if details.get("appliance_problem") and details.get("landmark"):
                    message = "Your visit and details are recorded."
            else:
                if offer and offer["status"] in ("expired", "rejected"):
                    reason, message = "Simulated offer is no longer active", "This offer has ended. A human can help arrange another visit."
                else:
                    reason, message = "No active visit to confirm", "A human will help arrange a visit."
        elif intent == "close":
            step, reason, message = "review_closed", "Human marked the review resolved", "Review closed."
        elif intent == "reschedule" and not state.get("manual_action") and not state.get("selected_slot_id") and not explicit_reschedule(text) and mock_extract(text).preferred_time:
            reason, message = "Reschedule consent could not be verified", "Please confirm whether you want to change the visit."
        elif intent in ("reschedule", "details"):
            preferred = details.get("preferred_time")
            selected = state.get("selected_slot_id")
            if intent == "reschedule" and slot and not pending_offer and not state.get("manual_action"):
                conn.execute("UPDATE visits SET status='reschedule_needed' WHERE id=%s", (visit,))
            if intent == "details" and v["status"] == "confirmed" and details.get("appliance_problem") and details.get("landmark"):
                step, reason, message = "details_saved", "Visit details collected", "Your details are recorded."
            elif pending_offer:
                reason, message = "Offer must be accepted or declined first", "Please accept or decline the simulated offer."
            elif state.get("manual_action") == "reschedule" and not (selected and state.get("customer_consent")):
                reason, message = "Customer consent and a specific slot are required", "Choose an available slot and confirm customer consent."
            elif not preferred and not selected:
                if slot and intent == "reschedule":
                    conn.execute("UPDATE visits SET status='reschedule_needed' WHERE id=%s", (visit,))
                reason, message = "Specific time required", "Please share a specific time, appliance problem and landmark."
            elif not selected and mock_extract(text).preferred_time != preferred:
                reason, message = "Requested time could not be verified in the response", "Please confirm the specific time."
            elif selected and not state.get("customer_consent"):
                reason, message = "Customer consent is required", "Please confirm customer consent."
            elif not slot:
                reason, message = "No active slot to reschedule", "A human will help arrange a visit."
            else:
                available = conn.execute("""
                  SELECT s.id AS slot_id,s.technician_id,s.starts_at FROM slots s
                  LEFT JOIN schedule a ON a.slot_id=s.id
                  WHERE a.slot_id IS NULL AND (s.starts_at AT TIME ZONE 'Asia/Kolkata')::date =
                    (%s::timestamptz AT TIME ZONE 'Asia/Kolkata')::date
                    AND ((%s::text IS NOT NULL AND s.id=%s) OR
                    (%s::text IS NULL AND to_char(s.starts_at AT TIME ZONE 'Asia/Kolkata','HH24:MI')=%s))
                  ORDER BY (s.technician_id=%s) DESC,s.technician_id LIMIT 1
                """, (slot["starts_at"], selected, selected, selected, preferred, slot["technician_id"])).fetchone()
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
        result["request_context"] = {k: state[k] for k in ("resolve_id", "manual_action", "selected_slot_id", "customer_consent") if k in state}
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
