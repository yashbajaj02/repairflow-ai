from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4
from psycopg import sql
from pathlib import Path
from functools import lru_cache
from threading import Lock
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pymongo import MongoClient
from .config import DATABASE_URL, MONGO_URL, MONGO_DB, CLOUD_MODE

_schema = ContextVar("repairflow_schema", default="repairflow" if CLOUD_MODE else "public")
CONTROL_SCHEMA = "repairflow" if CLOUD_MODE else "public"
PUBLIC_PREFIX = "rf_public"
PUBLIC_SLOTS = 4
_public = ContextVar("repairflow_public", default=None)
_pool = None
_pool_lock = Lock()


def postgres_pool():
    """One bounded pool per process. Transactions always use SET LOCAL."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ConnectionPool(DATABASE_URL, min_size=0, max_size=4, max_waiting=24,
                    timeout=8, max_idle=30, max_lifetime=300, num_workers=2, open=True,
                    kwargs={"row_factory": dict_row, "connect_timeout": 5,
                            "prepare_threshold": None if CLOUD_MODE else 5})
    return _pool


def close_postgres_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


class PublicSessionExpired(Exception):
    pass


def public_scope():
    return _public.get()


@contextmanager
def public_workspace(slot, digest):
    if not 0 <= slot < PUBLIC_SLOTS:
        raise ValueError("Invalid public slot")
    p = _public.set((slot, digest))
    s = _schema.set(f"{PUBLIC_PREFIX}_{slot}")
    try:
        yield
    finally:
        _schema.reset(s)
        _public.reset(p)


def public_schema(slot, case=False):
    if not 0 <= slot < PUBLIC_SLOTS:
        raise ValueError("Invalid public slot")
    return f"{PUBLIC_PREFIX}_{'case_' if case else ''}{slot}"


@contextmanager
def scenario_schema():
    """Use a pre-provisioned sandbox, serialized across serverless instances."""
    with connection() as lock:
        acquired = lock.execute("SELECT pg_try_advisory_xact_lock(721902) AS ok").fetchone()["ok"]
        if not acquired:
            raise RuntimeError("A scenario run is already in progress")
        scope = public_scope()
        token = _schema.set(public_schema(scope[0], case=True) if scope else "rf_scenarios")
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
def control_connection():
    with postgres_pool().connection() as conn:
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(CONTROL_SCHEMA)))
        yield conn


@contextmanager
def connection():
    with postgres_pool().connection() as conn:
        scope = public_scope()
        if scope:
            row = conn.execute(sql.SQL("""SELECT slot FROM {}.public_demo_sessions
                WHERE slot=%s AND session_hash=%s AND expires_at>now() FOR SHARE""").format(
                    sql.Identifier(CONTROL_SCHEMA)), scope).fetchone()
            if not row:
                raise PublicSessionExpired()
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
            scope = public_scope()
            key = f"public:{scope[1]}:{row['event_id']}" if scope else row["event_id"]
            namespace = {"workspace_id": scope[1]} if scope else {}
            for collection, part in ((db.conversations, "conversation"), (db.extracted_details, "extraction"),
                                     (db.decision_logs, "decision")):
                collection.replace_one({"_id": key}, {"_id": key, **doc[part], **namespace}, upsert=True)
            conn.execute("UPDATE outbox SET delivered=true WHERE event_id=%s", (row["event_id"],))
    return len(rows)


def mongo_scope_filter():
    scope = public_scope()
    return {"workspace_id": scope[1]} if scope else {"workspace_id": {"$exists": False}}
