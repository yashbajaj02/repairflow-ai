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


def public_limit(client, session=None, creating=False, *, conn=None):
    if conn is None:
        with control_connection() as conn:
            return public_limit(client, session, creating, conn=conn)
    now = datetime.now(timezone.utc)
    period = "%Y%m%d%H" if creating else "%Y%m%d%H%M"
    stamp = now.strftime(period)
    expiry = now + (timedelta(hours=2) if creating else timedelta(minutes=2))
    digest = hmac.new(DEMO_ACCESS_TOKEN.encode(), client.encode(), hashlib.sha256).hexdigest()
    kind = "public-create" if creating else "public-api"
    buckets = [(f"{kind}:global:{stamp}", 20 if creating else 180),
               (f"{kind}:client:{digest}:{stamp}", 10 if creating else 60)]
    if session:
        buckets.append((f"{kind}:session:{session}:{stamp}", 60))
    rows = conn.execute("""
      WITH limits AS (SELECT * FROM unnest(%s::text[], %s::int[]) AS x(bucket,cap))
      INSERT INTO usage_limits(bucket,count,expires_at)
      SELECT bucket,1,%s FROM limits ORDER BY bucket
      ON CONFLICT(bucket) DO UPDATE SET count=usage_limits.count+1
      WHERE usage_limits.count < (SELECT cap FROM limits WHERE limits.bucket=EXCLUDED.bucket)
      RETURNING bucket
    """, ([b for b, _ in buckets], [n for _, n in buckets], expiry)).fetchall()
    if len(rows) != len(buckets):
        raise LimitExceeded()


def cleanup_rate_limits():
    with control_connection() as conn:
        conn.execute("DELETE FROM usage_limits WHERE expires_at < now() - interval '1 day'")
