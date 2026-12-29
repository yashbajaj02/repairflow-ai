from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from uuid import uuid4
from unittest.mock import patch
import pytest
from backend.db import connection, flush_outbox, mongo, isolated_schema
from backend.seed import seed
from backend.workflow import workflow
from backend.scenarios import CASES, run_case
from backend.agents import Details, mock_extract
from backend.scheduling import EventConflict
from pymongo.errors import ServerSelectionTimeoutError
from pathlib import Path
import json


def invoke(text, visit="v1", event=None):
    return workflow.invoke({"event_id": event or str(uuid4()), "visit_id": visit, "text": text})["result"]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_required_cases(case):
    result = run_case(case)
    assert result["passed"], result
    if case[0] == "Confirm, then not home":
        assert result["results"][0]["next_step"] == "confirmed"
        assert result["results"][1]["intent"] == "reschedule"
    if case[0] == "Slot already full":
        assert result["results"][-1]["alternatives"]


def test_cancel_promotes_and_replay_is_safe(seeded):
    result = invoke("2", event="cancel-1")
    assert result["promoted_visit"] == "promoted-w1"
    assert invoke("2", event="cancel-1") == result
    with pytest.raises(EventConflict):
        invoke("1", event="cancel-1")
    with connection() as conn:
        assert conn.execute("SELECT count(*) n FROM schedule").fetchone()["n"] == 10
        assert conn.execute("SELECT status FROM waiting_list WHERE id='w1'").fetchone()["status"] == "promoted"
        assert conn.execute("SELECT count(*) n FROM call_responses").fetchone()["n"] == 1


def test_no_answer_and_invalid_do_not_release(seeded):
    invoke("7")
    invoke("no answer")
    with connection() as conn:
        assert conn.execute("SELECT visit_id FROM schedule WHERE visit_id='v1'").fetchone()
        assert conn.execute("SELECT count(*) n FROM waiting_list WHERE status='waiting'").fetchone()["n"] == 4


def test_reschedule_atomic_and_promotes(seeded):
    result = invoke("Please reschedule to 2 PM")
    assert result["next_step"] == "rescheduled"
    assert result["promoted_visit"] == "promoted-w1"
    with connection() as conn:
        assert conn.execute("SELECT count(*) n FROM schedule").fetchone()["n"] == 11


def test_full_slot_retains_original(seeded):
    assert invoke("Please reschedule to 9 AM")["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s1-9"
        assert conn.execute("SELECT count(*) n FROM waiting_list WHERE status='waiting'").fetchone()["n"] == 4


def test_demo_schedule_remains_usable_after_seed_day(monkeypatch):
    from datetime import datetime
    from backend.queries import SCHEDULE_QUERY

    class PastDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2020, 1, 1, tzinfo=tz)

    monkeypatch.setattr("backend.seed.datetime", PastDateTime)
    with isolated_schema():
        seed()
        with connection() as conn:
            assert len(conn.execute(SCHEDULE_QUERY).fetchall()) == 10
        assert invoke("Please reschedule to 2 PM")["next_step"] == "rescheduled"
        assert invoke("Please reschedule to 9 AM", visit="v2")["next_step"] == "human_review"


def test_negated_cancellation_never_releases_slot(seeded):
    assert invoke("Please do not cancel my visit")["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT visit_id FROM schedule WHERE visit_id='v1'").fetchone()


def test_invented_model_time_never_allocates(seeded):
    with patch("backend.workflow.extract", return_value=Details(intent="reschedule", language="en", preferred_time="14:00")):
        assert invoke("Please move my visit sometime")["next_step"] == "human_review"
    with connection() as conn:
        assert conn.execute("SELECT slot_id FROM schedule WHERE visit_id='v1'").fetchone()["slot_id"] == "s1-9"


def test_concurrent_same_slot(seeded):
    contexts = [copy_context(), copy_context()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(contexts[i].run, invoke, "Please reschedule to 2 PM", f"v{i+1}") for i in range(2)]
        results = [f.result() for f in futures]
    # Three technicians have a 2 PM slot, so constrain both requests to one slot at 9 AM
    # by first freeing exactly one and suppressing waiting-list promotion.
    assert all(r["next_step"] == "rescheduled" for r in results)
    with connection() as conn:
        assert not conn.execute("""SELECT technician_id,starts_at FROM schedule
            GROUP BY technician_id,starts_at HAVING count(*) > 1""").fetchall()


def test_concurrent_single_available_slot(seeded):
    with connection() as conn:
        conn.execute("UPDATE waiting_list SET status='opted_out'")
        # Occupy all but one 14:00 slot with separate visits.
        for i in (2, 3):
            slot = conn.execute("SELECT * FROM slots WHERE id=%s", (f"s{i}-14",)).fetchone()
            conn.execute("INSERT INTO visits VALUES (%s,'c14','booked')", (f"extra-{i}",))
            conn.execute("INSERT INTO schedule VALUES (%s,%s,%s,%s)",
                         (slot["id"], slot["technician_id"], slot["starts_at"], f"extra-{i}"))
    contexts = [copy_context(), copy_context()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(contexts[i].run, invoke, "Please reschedule to 2 PM", f"v{i+1}") for i in range(2)]
        results = [f.result()["next_step"] for f in futures]
    assert sorted(results) == ["human_review", "rescheduled"]


def test_opt_out_blocks_future_and_no_promotion(seeded):
    assert invoke("Do not call me again")["next_step"] == "opt_out"
    assert invoke("2")["next_step"] == "blocked"
    with connection() as conn:
        assert conn.execute("SELECT opted_out FROM customers WHERE id='c1'").fetchone()["opted_out"]
        assert conn.execute("SELECT visit_id FROM schedule WHERE visit_id='v1'").fetchone()


@pytest.mark.parametrize("error", [TimeoutError("timeout"), ValueError("malformed JSON")])
def test_extraction_failure_hands_off(seeded, error):
    with patch("backend.workflow.extract", side_effect=error):
        result = invoke("Please move my visit")
    assert result["next_step"] == "human_review"
    assert "Extraction failed" in result["reason"]
    with connection() as conn:
        assert conn.execute("SELECT visit_id FROM schedule WHERE visit_id='v1'").fetchone()


def test_hindi_and_retrieval(seeded):
    assert mock_extract("मुझे दोपहर 3 बजे चाहिए").preferred_time == "15:00"
    assert mock_extract("मशीन से जलने की गंध आ रही है").intent == "urgent"
    assert invoke("What is the inspection fee?")["evidence"]["id"] == "price-inspection"
    assert invoke("How much will the repair cost?")["next_step"] == "human_review"


def test_mongo_outbox(seeded):
    # Unique event ID allows verification without clearing the shared demo database.
    event = str(uuid4())
    invoke("burning smell", event=event)
    flush_outbox()
    doc = mongo().decision_logs.find_one({"_id": event, "next_step": "human_review"})
    assert doc and doc["visit_id"] == "v1"
    assert mongo().conversations.find_one({"_id": event})["text"] == "burning smell"
    flush_outbox()
    assert mongo().decision_logs.count_documents({"_id": event}) == 1


def test_mongo_outage_retains_event_for_retry(seeded):
    from backend.main import execute, CallInput, safe_flush
    event = str(uuid4())
    with patch("backend.main.flush_outbox", side_effect=ServerSelectionTimeoutError("offline")):
        result = execute(CallInput(event_id=event, visit_id="v1", text="burning smell"))
        assert safe_flush() is None
    assert result["log_delivery"] == "pending"
    with connection() as conn:
        assert not conn.execute("SELECT delivered FROM outbox WHERE event_id=%s", (event,)).fetchone()["delivered"]
    flush_outbox()
    assert mongo().decision_logs.find_one({"_id": event})["next_step"] == "human_review"


def test_stream_reports_real_stages_and_replays(seeded):
    from backend.main import CallInput, stream_call
    payload = CallInput(event_id=str(uuid4()), visit_id="v1", text="burning smell")
    frames = list(stream_call(payload))
    assert [f.splitlines()[0] for f in frames] == [
        "event: started", "event: stage", "event: stage", "event: stage", "event: result"]
    assert '"stage": "human_review"' in frames[-2]
    assert '"next_step": "human_review"' in frames[-1]
    assert list(stream_call(payload))[0].startswith("event: result")
    conflict = payload.model_copy(update={"text": "2"})
    assert list(stream_call(conflict))[0].startswith("event: error")


def test_manual_resolution(seeded):
    result = invoke("burning smell", event="review-1")
    assert result["next_step"] == "human_review"
    result = workflow.invoke({"event_id": "resolution-1", "visit_id": "v1", "text": "Customer confirmed safe",
                              "resolve_id": "review-1", "manual_action": "confirm", "customer_consent": True})["result"]
    assert result["next_step"] == "confirmed"
    with connection() as conn:
        assert conn.execute("SELECT resolved_by FROM review_items WHERE event_id='review-1'").fetchone()["resolved_by"] == "resolution-1"


def test_training_examples_match_schema():
    rows = [json.loads(line) for line in Path("data/training_examples.jsonl").read_text().splitlines()]
    assert len(rows) == 10
    assert {Details.model_validate(row["output"]).language for row in rows} == {"hi", "en"}


def test_langchain_adapter_validates_output(monkeypatch):
    import backend.agents as agents
    from langchain_core.runnables import RunnableLambda
    monkeypatch.setattr(agents, "EXTRACTION_MODE", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-placeholder")

    class FakeChatGroq:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(lambda _: {"intent": "confirm", "language": "hi", "preferred_time": "15:00"})

    monkeypatch.setattr("langchain_groq.ChatGroq", FakeChatGroq)
    with patch.object(agents, "_mode_override") as override:
        override.get.return_value = None
        assert agents.extract("हाँ, 3 बजे").preferred_time == "15:00"
    class InvalidChatGroq(FakeChatGroq):
        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(lambda _: {"intent": "confirm", "language": "hi", "preferred_time": "99:00"})

    monkeypatch.setattr("langchain_groq.ChatGroq", InvalidChatGroq)
    with patch.object(agents, "_mode_override") as override, pytest.raises(ValueError):
        override.get.return_value = None
        agents.extract("हाँ")
