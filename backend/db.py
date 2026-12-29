from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4
from psycopg import sql
from pathlib import Path
from functools import lru_cache
import psycopg
from psycopg.rows import dict_row
from pymongo import MongoClient
from .config import DATABASE_URL, MONGO_URL, MONGO_DB, CLOUD_MODE

_schema = ContextVar("repairflow_schema", default="repairflow" if CLOUD_MODE else "public")


@contextmanager
def scenario_schema():
    """Use a pre-provisioned sandbox, serialized across serverless instances."""
    with connection() as lock:
        acquired = lock.execute("SELECT pg_try_advisory_xact_lock(721902) AS ok").fetchone()["ok"]
        if not acquired:
            raise RuntimeError("A scenario run is already in progress")
        token = _schema.set("rf_scenarios")
        try:
            yield
        finally:
            _schema.reset(token)


@contextmanager
def named_schema(name):
    if name != "rf_scenarios":
        raise ValueError("Unsupported schema")
    token = _schema.set(name)
    try:
        yield
    finally:
        _schema.reset(token)


@contextmanager
def connection():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=5,
                         prepare_threshold=None if CLOUD_MODE else 5) as conn:
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(_schema.get())))
        yield conn


@contextmanager
def isolated_schema():
    """Temporary PostgreSQL schema for independent tests and scenario runs."""
    name = "rf_test_" + uuid4().hex
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    token = _schema.set(name)
    try:
        yield
    finally:
        _schema.reset(token)
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@lru_cache(maxsize=1)
def mongo():
    # A short timeout keeps a missing local service visible to the caller.
    return MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500, connectTimeoutMS=2000,
                       socketTimeoutMS=3000, maxPoolSize=5, maxIdleTimeMS=60000)[MONGO_DB]


def migrate():
    with connection() as conn:
        conn.execute(Path(__file__).with_name("schema.sql").read_text())
        conn.execute("CREATE INDEX IF NOT EXISTS outbox_pending ON outbox(created_at) WHERE NOT delivered")


def flush_outbox(limit=20):
    """Retryable delivery. Mongo _id makes replay safe after a partial write."""
    db = mongo()
    with connection() as conn:
        rows = conn.execute(
            "SELECT event_id, document FROM outbox WHERE NOT delivered ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED",
            (limit,)
        ).fetchall()
        for row in rows:
            doc = row["document"]
            key = row["event_id"]
            db.conversations.replace_one({"_id": key}, {"_id": key, **doc["conversation"]}, upsert=True)
            db.extracted_details.replace_one({"_id": key}, {"_id": key, **doc["extraction"]}, upsert=True)
            db.decision_logs.replace_one({"_id": key}, {"_id": key, **doc["decision"]}, upsert=True)
            conn.execute("UPDATE outbox SET delivered=true WHERE event_id=%s", (key,))
    return len(rows)
