from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from uuid import uuid4

from backend.db import connection
from backend.scheduling import timetable
from backend.workflow import workflow


def call(text, visit="v1", **context):
    return workflow.invoke({"event_id": str(uuid4()), "visit_id": visit, "text": text, **context})["result"]


def test_offer_requires_acceptance_and_rejection_reoffers(seeded):
    result = call("2")
    offered = result["promoted_visit"]
    assert offered == "promoted-w1"
    table = timetable()
    assert len(table["slots"]) == 18
    assert next(s for s in table["slots"] if s["visit_id"] == offered)["offer_status"] == "pending"
    assert call("2", offered)["promoted_visit"] == "promoted-w2"
    assert call("1", "promoted-w2")["next_step"] == "confirmed"
    with connection() as conn:
        states = {r["visit_id"]: r["status"] for r in conn.execute("SELECT * FROM slot_offers")}
        assert states == {"promoted-w1": "rejected", "promoted-w2": "accepted"}
        assert conn.execute("SELECT count(*) n FROM schedule WHERE slot_id='s1-9'").fetchone()["n"] == 1


def test_expired_offer_cannot_be_accepted_and_reoffers(seeded):
    offered = call("2")["promoted_visit"]
    with connection() as conn:
        conn.execute("UPDATE slot_offers SET expires_at=now()-interval '1 second' WHERE visit_id=%s", (offered,))
    result = call("1", offered)
    assert result["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT status FROM slot_offers WHERE visit_id=%s", (offered,)).fetchone()["status"] == "expired"
        assert conn.execute("SELECT status FROM slot_offers WHERE visit_id='promoted-w2'").fetchone()["status"] == "pending"
        assert conn.execute("SELECT count(*) n FROM schedule WHERE slot_id='s1-9'").fetchone()["n"] == 1


def test_manual_reschedule_requires_consent_and_exact_available_slot(seeded):
    review = call("no answer")
    context = {"resolve_id": review["event_id"], "manual_action": "reschedule", "selected_slot_id": "s2-14"}
    assert call("Customer agreed", **context)["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s1-9"
    result = call("Customer agreed", **context, customer_consent=True)
    assert result["next_step"] == "rescheduled"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s2-14"


def test_selected_slot_race_never_double_books(seeded):
    contexts = [copy_context(), copy_context()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(contexts[i].run, call, "Please reschedule to 2 PM", f"v{i+1}",
                               selected_slot_id="s2-14", customer_consent=True) for i in range(2)]
        results = [f.result()["next_step"] for f in futures]
    assert sorted(results) == ["human_review", "rescheduled"]
    with connection() as conn:
        assert conn.execute("SELECT count(*) n FROM schedule WHERE slot_id='s2-14'").fetchone()["n"] == 1


def test_unavailable_after_confirmation_keeps_slot_for_review(seeded):
    assert call("1")["next_step"] == "confirmed"
    result = call("Actually, I will not be home")
    assert result["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s1-9"
        assert conn.execute("SELECT status FROM visits WHERE id='v1'").fetchone()["status"] == "reschedule_needed"
        assert conn.execute("SELECT count(*) n FROM slot_offers").fetchone()["n"] == 0


def test_negated_reschedule_and_unconsented_manual_cancel_do_not_move_booking(seeded):
    assert call("Do not reschedule to 2 PM")["next_step"] == "human_review"
    review = call("no answer")
    result = call("Cancel", resolve_id=review["event_id"], manual_action="cancel", customer_consent=False)
    assert result["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s1-9"
        assert conn.execute("SELECT status FROM visits WHERE id='v1'").fetchone()["status"] == "booked"


def test_overview_active_statuses_sum_to_scheduled_visits(seeded):
    from backend.main import dashboard, overview

    offered = call("2")["promoted_visit"]
    assert call("1", offered)["next_step"] == "confirmed"
    assert call("1", "v2")["next_step"] == "confirmed"
    assert call("Please reschedule to 2 PM", "v3")["next_step"] == "rescheduled"
    result = overview()

    assert sum(row["count"] for row in result["status_counts"]) == result["visits"]
    assert "cancelled" not in {row["status"] for row in result["status_counts"]}
    assert result["cancelled_visits"] == 1
    compact = dashboard()
    assert compact["visits"] == result["visits"] == len(compact["schedule"])
    assert sum(row["count"] for row in compact["status_counts"]) == compact["visits"]
    assert len(compact["customers"]) == 11
