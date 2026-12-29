"""Bounded, expiring public workspaces. Tokens never identify owner data."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from psycopg import sql
from . import db
from .seed import seed

PUBLIC_PIN = "1234"
SESSION_MINUTES = 30
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
TABLES = ("slot_offers", "review_items", "outbox", "call_responses", "schedule", "waiting_list",
          "visits", "slots", "technicians", "customers", "usage_limits")


def token_hash(token):
    if not TOKEN_PATTERN.fullmatch(token or ""):
        return None
    return hashlib.sha256(token.encode()).hexdigest()


def lookup(token, *, conn=None):
    digest = token_hash(token)
    if not digest:
        return None
    if conn is None:
        with db.control_connection() as conn:
            return lookup(token, conn=conn)
    row = conn.execute("SELECT slot FROM public_demo_sessions WHERE session_hash=%s AND expires_at>now()",
                       (digest,)).fetchone()
    return (row["slot"], digest) if row else None


def authorize(token, client):
    """Charge all limits and validate the session in one transaction."""
    from .security import public_limit
    digest = token_hash(token)
    if not digest:
        return None
    with db.control_connection() as conn:
        public_limit(client, digest, conn=conn)
        return lookup(token, conn=conn)


def clear_tables(conn, slot):
    tables = [sql.Identifier(db.public_schema(slot, case), table)
              for case in (False, True) for table in TABLES]
    conn.execute(sql.SQL("TRUNCATE {} ").format(sql.SQL(",").join(tables)))


def cleanup_expired():
    """Leave a slot unavailable if Mongo cleanup fails. Retry on the next sweep."""
    cleaned = 0
    with db.control_connection() as conn:
        rows = conn.execute("""SELECT slot,session_hash FROM public_demo_sessions
            WHERE session_hash IS NOT NULL AND expires_at<=now() FOR UPDATE SKIP LOCKED""").fetchall()
        for row in rows:
            for name in ("conversations", "extracted_details", "decision_logs"):
                db.mongo()[name].delete_many({"workspace_id": row["session_hash"]})
            clear_tables(conn, row["slot"])
            conn.execute("UPDATE public_demo_sessions SET session_hash=NULL,expires_at=NULL WHERE slot=%s", (row["slot"],))
            cleaned += 1
    return cleaned


def create_session(pin):
    if not hmac.compare_digest(pin.encode(), PUBLIC_PIN.encode()):
        return None
    cleanup_expired()
    token = secrets.token_urlsafe(32)
    digest = token_hash(token)
    with db.control_connection() as conn:
        row = conn.execute("""SELECT slot FROM public_demo_sessions WHERE session_hash IS NULL
            ORDER BY slot LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not row:
            raise RuntimeError("All demo workspaces are busy. Try again later.")
        slot = row["slot"]
        # Free slots are empty: cleanup clears them before releasing the lease.
        conn.execute("UPDATE public_demo_sessions SET session_hash=%s,expires_at=now()+%s WHERE slot=%s",
                     (digest, timedelta(minutes=SESSION_MINUTES), slot))
    try:
        with db.public_workspace(slot, digest):
            seed(migrate_schema=False)
    except Exception:
        expire_session((slot, digest))
        raise
    return token


def expire_session(scope):
    slot, digest = scope
    with db.control_connection() as conn:
        conn.execute("UPDATE public_demo_sessions SET expires_at=now() WHERE slot=%s AND session_hash=%s", (slot, digest))
    return cleanup_expired()
