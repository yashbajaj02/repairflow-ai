from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4
from psycopg import sql
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from pymongo import MongoClient
from .config import DATABASE_URL, MONGO_URL, MONGO_DB

_schema = ContextVar("repairflow_schema", default="public")


@contextmanager
def connection():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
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


def mongo():
    # A short timeout keeps a missing local service visible to the caller.
    return MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500)[MONGO_DB]


def migrate():
    with connection() as conn:
        conn.execute(Path(__file__).with_name("schema.sql").read_text())
        conn.execute("CREATE INDEX IF NOT EXISTS outbox_pending ON outbox(created_at) WHERE NOT delivered")


def flush_outbox():
    """Retryable delivery. Mongo _id makes replay safe after a partial write."""
    db = mongo()
    with connection() as conn:
        rows = conn.execute(
            "SELECT event_id, document FROM outbox WHERE NOT delivered ORDER BY created_at FOR UPDATE SKIP LOCKED"
        ).fetchall()
        for row in rows:
            doc = row["document"]
            key = row["event_id"]
            db.conversations.replace_one({"_id": key}, {"_id": key, **doc["conversation"]}, upsert=True)
            db.extracted_details.replace_one({"_id": key}, {"_id": key, **doc["extraction"]}, upsert=True)
            db.decision_logs.replace_one({"_id": key}, {"_id": key, **doc["decision"]}, upsert=True)
            conn.execute("UPDATE outbox SET delivered=true WHERE event_id=%s", (key,))
    return len(rows)
