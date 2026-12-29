"""Shared demo access and durable, cross-instance usage limits."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from .config import DEMO_ACCESS_TOKEN, MODEL_DAILY_LIMIT
from .db import connection, control_connection


class LimitExceeded(Exception):
    pass


def authorized(value):
    return len(DEMO_ACCESS_TOKEN) >= 32 and bool(value) and hmac.compare_digest(
        value.encode(), DEMO_ACCESS_TOKEN.encode())


def consume(bucket, limit, expires, *, control=False):
    with (control_connection() if control else connection()) as conn:
        row = conn.execute("""
          INSERT INTO usage_limits(bucket,count,expires_at) VALUES (%s,1,%s)
          ON CONFLICT(bucket) DO UPDATE SET count=usage_limits.count+1
          WHERE usage_limits.count < %s RETURNING count
        """, (bucket, expires, limit)).fetchone()
        if not row:
            raise LimitExceeded()
        # Bound storage without relying on a recurring worker.
        conn.execute("DELETE FROM usage_limits WHERE expires_at < now() - interval '1 day'")


def request_limit(client):
    now = datetime.now(timezone.utc)
    minute = now.strftime("%Y%m%d%H%M")
    expires = now + timedelta(minutes=2)
    digest = hmac.new(DEMO_ACCESS_TOKEN.encode(), client.encode(), hashlib.sha256).hexdigest()
    consume("api-global:" + minute, 240, expires)
    consume("api-client:" + digest + ":" + minute, 90, expires)


def model_limit():
    if not 1 <= MODEL_DAILY_LIMIT <= 100:
        raise LimitExceeded("Cloud model calls are disabled or misconfigured")
    now = datetime.now(timezone.utc)
    consume("model:" + now.strftime("%Y%m%d"), MODEL_DAILY_LIMIT, now + timedelta(days=2))


def public_limit(client, session=None, creating=False):
    now = datetime.now(timezone.utc)
    period = "%Y%m%d%H" if creating else "%Y%m%d%H%M"
    stamp = now.strftime(period)
    expiry = now + (timedelta(hours=2) if creating else timedelta(minutes=2))
    digest = hmac.new(DEMO_ACCESS_TOKEN.encode(), client.encode(), hashlib.sha256).hexdigest()
    kind = "public-create" if creating else "public-api"
    consume(f"{kind}:global:{stamp}", 20 if creating else 180, expiry, control=True)
    consume(f"{kind}:client:{digest}:{stamp}", 4 if creating else 60, expiry, control=True)
    if session:
        consume(f"{kind}:session:{session}:{stamp}", 60, expiry, control=True)
