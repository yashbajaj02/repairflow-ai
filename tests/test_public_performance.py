from uuid import uuid4
import psycopg
from psycopg import sql
import pytest
from pymongo import MongoClient
from backend import db, public_demo, security
from backend.config import DATABASE_URL, MONGO_URL
from backend.public_schema import provisioning_sql
from backend.workflow import workflow


def test_public_outbox_and_limits_are_scoped(seeded, monkeypatch):
    control = db._schema.get()
    prefix = "rf_perf_" + uuid4().hex[:12]
    mongo_name = "rf_perf_" + uuid4().hex
    client = MongoClient(MONGO_URL)
    monkeypatch.setattr(db, "CONTROL_SCHEMA", control)
    monkeypatch.setattr(db, "PUBLIC_PREFIX", prefix)
    monkeypatch.setattr(db, "mongo", lambda: client[mongo_name])
    try:
        with db.connection() as conn:
            conn.execute(provisioning_sql(control, prefix))
        first = public_demo.create_session("1234")
        second = public_demo.create_session("1234")
        a = public_demo.authorize(first, "test-client")
        b = public_demo.authorize(second, "test-client")
        assert a[0] != b[0]
        event = str(uuid4())
        with db.public_workspace(*a):
            result = workflow.invoke({"event_id": event, "visit_id": "v1", "text": "7"})["result"]
            assert result["next_step"] == "retry"
            assert db.flush_outbox() == 1
            assert db.flush_outbox() == 0
            with db.connection() as conn:
                assert conn.execute("SELECT delivered FROM outbox WHERE event_id=%s", (event,)).fetchone()["delivered"]
        doc = client[mongo_name].decision_logs.find_one({"workspace_id": a[1], "event_id": event})
        assert doc and doc["_id"] == f"public:{a[1]}:{event}"
        assert not client[mongo_name].decision_logs.find_one({"workspace_id": b[1]})
        with db.public_workspace(*b), db.connection() as conn:
            assert conn.execute("SELECT count(*) AS n FROM call_responses").fetchone()["n"] == 0

        # A rejected limit must roll back all three counters together.
        with db.control_connection() as conn:
            conn.execute("UPDATE usage_limits SET count=60 WHERE bucket LIKE %s", (f"public-api:session:{a[1]}:%",))
            before = conn.execute("SELECT sum(count) AS n FROM usage_limits WHERE bucket LIKE 'public-api:global:%'").fetchone()["n"]
        with pytest.raises(security.LimitExceeded):
            public_demo.authorize(first, "test-client")
        with db.control_connection() as conn:
            after = conn.execute("SELECT sum(count) AS n FROM usage_limits WHERE bucket LIKE 'public-api:global:%'").fetchone()["n"]
        assert before == after
        public_demo.expire_session(a)
        public_demo.expire_session(b)
        assert not public_demo.lookup(first)
    finally:
        client.drop_database(mongo_name)
        client.close()
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            for slot in range(db.PUBLIC_SLOTS):
                for case in (False, True):
                    name = f"{prefix}_{'case_' if case else ''}{slot}"
                    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


def test_decision_does_not_wait_for_mongo(seeded, monkeypatch):
    from backend import main
    monkeypatch.setattr(main, "flush_outbox", lambda **kw: pytest.fail("Synchronous Mongo delivery"))
    result = main.execute(main.CallInput(visit_id="v1", text="7"))
    assert result["next_step"] == "retry" and result["log_delivery"] == "pending"
