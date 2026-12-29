from contextlib import asynccontextmanager
import asyncio
import json
from uuid import uuid4
from typing import Literal
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from pymongo.errors import PyMongoError
from psycopg import Error as PostgresError, OperationalError
from .db import connection, flush_outbox, mongo, mongo_scope_filter, public_scope, public_workspace, PublicSessionExpired
from .seed import seed
from .queries import SCHEDULE_QUERY, HUMAN_HANDOFF_QUERY, DASHBOARD_QUERY
from .scheduling import existing_event, EventConflict, UnknownVisit
from .workflow import workflow, CALL_OPENING
from .scheduling import timetable
from .scenarios import run_all, run_cloud_all
from .config import (CLOUD_MODE, DEMO_ACCESS_TOKEN, CLOUD_DATABASES_CONFIGURED,
                     POSTGRES_CONFIGURED, MONGO_CONFIGURED, PUBLIC_DEMO_ENABLED, CRON_SECRET)
from .security import authorized, request_limit, consume, LimitExceeded, public_limit, cleanup_rate_limits
from . import public_demo
from .agents import offline_extraction
from langsmith import tracing_context
import hmac
from datetime import datetime, timedelta, timezone


@asynccontextmanager
async def lifespan(app):
    if CLOUD_MODE:
        # Provision once with backend.cloud_setup. Functions must not run a daemon.
        yield
        return
    seed()
    async def deliver_pending():
        while True:
            try:
                await asyncio.to_thread(flush_outbox)
            except (PyMongoError, OperationalError):
                pass
            await asyncio.sleep(10)
    task = asyncio.create_task(deliver_pending())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="RepairFlow AI", lifespan=lifespan,
              docs_url=None if CLOUD_MODE else "/docs",
              redoc_url=None if CLOUD_MODE else "/redoc",
              openapi_url=None if CLOUD_MODE else "/openapi.json")
if not CLOUD_MODE:
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Demo-Token"])


@app.middleware("http")
async def protect_cloud(request: Request, call_next):
    path = request.url.path
    scope = None
    if CLOUD_MODE and path.startswith("/api/") and path not in ("/api/health", "/api/session", "/api/public/session", "/api/maintenance/cleanup"):
        if request.headers.get("content-length", "").isdigit() and int(request.headers["content-length"]) > 16384:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        if len(DEMO_ACCESS_TOKEN) < 32:
            return JSONResponse({"detail": "Demo access is not configured"}, status_code=503)
        if not authorized(request.headers.get("x-demo-token", "")):
            token = request.headers.get("x-public-session", "")
            if not PUBLIC_DEMO_ENABLED or not public_demo.token_hash(token):
                return JSONResponse({"detail": "Demo access required"}, status_code=401)
            try:
                client = request.headers.get("x-vercel-forwarded-for", "unknown").split(",")[0].strip()[:128]
                scope = await asyncio.to_thread(public_demo.authorize, token, client)
            except LimitExceeded:
                return JSONResponse({"detail": "Demo request limit reached. Try again later."}, status_code=429)
            except OperationalError:
                return JSONResponse({"detail": "Demo database unavailable"}, status_code=503)
            if not scope:
                return JSONResponse({"detail": "Demo session expired"}, status_code=401)
        if not CLOUD_DATABASES_CONFIGURED and not (path == "/api/readiness" and POSTGRES_CONFIGURED):
            return JSONResponse({"detail": "Cloud demo databases are not configured"}, status_code=503)
        # Vercel supplies this header. The global limit also applies if a client IP changes.
        client = request.headers.get("x-vercel-forwarded-for", "unknown").split(",")[0].strip()
        try:
            if not scope:
                await asyncio.to_thread(request_limit, client[:128])
            if path == "/api/scenarios":
                now = datetime.now(timezone.utc)
                await asyncio.to_thread(consume, ("public-scenarios:" if scope else "scenarios:") + now.strftime("%Y%m%d%H%M"),
                                        2, now + timedelta(minutes=2), control=bool(scope))
        except LimitExceeded:
            return JSONResponse({"detail": "Demo request limit reached. Try again later."}, status_code=429,
                                headers={"Retry-After": "60"})
        except OperationalError:
            return JSONResponse({"detail": "Demo database unavailable"}, status_code=503)
    if scope:
        with public_workspace(*scope), offline_extraction(), tracing_context(enabled=False):
            response = await call_next(request)
    else:
        response = await call_next(request)
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(PublicSessionExpired)
async def expired_session(request, exc):
    return JSONResponse({"detail": "Demo session expired"}, status_code=401)


@app.get("/api/health")
def health():
    return {"service": "repairflow", "status": "ok"}


@app.get("/api/session")
def session(request: Request):
    owner = authorized(request.headers.get("x-demo-token", ""))
    public = False
    token = request.headers.get("x-public-session", "")
    if CLOUD_MODE and PUBLIC_DEMO_ENABLED and not owner and public_demo.token_hash(token):
        try:
            client = request.headers.get("x-vercel-forwarded-for", "unknown").split(",")[0].strip()[:128]
            public = bool(public_demo.authorize(token, client))
        except (LimitExceeded, OperationalError):
            pass
    result = {"protected": CLOUD_MODE, "authorized": not CLOUD_MODE or owner or public}
    if CLOUD_MODE and PUBLIC_DEMO_ENABLED:
        result.update(public_demo=True, mode="public" if public else "owner" if owner else None)
    return result


class PublicLogin(BaseModel):
    pin: str = Field(min_length=1, max_length=16)


@app.post("/api/public/session")
def public_login(payload: PublicLogin, request: Request):
    if not CLOUD_MODE or not PUBLIC_DEMO_ENABLED:
        raise HTTPException(404, "Public demo is unavailable")
    try:
        client = request.headers.get("x-vercel-forwarded-for", "unknown").split(",")[0].strip()[:128]
        public_limit(client, creating=True)
        token = public_demo.create_session(payload.pin)
        if not token:
            raise HTTPException(401, "Incorrect demo PIN")
        return {"token": token, "expires_in_minutes": public_demo.SESSION_MINUTES}
    except LimitExceeded as exc:
        raise HTTPException(429, "Demo session limit reached. Try again later.") from exc
    except RuntimeError as exc:
        raise HTTPException(429, str(exc)) from exc
    except (OperationalError, PyMongoError) as exc:
        raise HTTPException(503, "Demo workspace temporarily unavailable") from exc


@app.post("/api/public/close")
def public_close():
    scope = public_scope()
    if not scope:
        raise HTTPException(403, "Public workspace required")
    try:
        return {"cleaned": public_demo.expire_session(scope)}
    except PyMongoError as exc:
        raise HTTPException(503, "Cleanup will be retried") from exc


@app.get("/api/maintenance/cleanup")
def cleanup(request: Request):
    supplied = request.headers.get("authorization", "")
    if len(CRON_SECRET) < 32 or not hmac.compare_digest(supplied.encode(), ("Bearer " + CRON_SECRET).encode()):
        raise HTTPException(401, "Maintenance access required")
    try:
        cleaned = public_demo.cleanup_expired()
        cleanup_rate_limits()
        return {"cleaned": cleaned, "owner_logs_delivered": safe_flush(limit=20)}
    except PyMongoError as exc:
        raise HTTPException(503, "Cleanup will be retried") from exc


@app.get("/api/readiness")
def readiness():
    """Report connectivity without exposing connection details or customer records."""
    postgres_ok = False
    mongo_ok = False
    if POSTGRES_CONFIGURED or not CLOUD_MODE:
        try:
            with connection() as conn:
                conn.execute("SELECT 1 FROM visits LIMIT 1")
            postgres_ok = True
        except OperationalError:
            pass
    if MONGO_CONFIGURED or not CLOUD_MODE:
        try:
            mongo().command("ping")
            mongo_ok = True
        except PyMongoError:
            pass
    return {"postgres": postgres_ok, "mongo": mongo_ok, "ready": postgres_ok and mongo_ok}


class CallInput(BaseModel):
    visit_id: str
    text: str = Field(min_length=1, max_length=4000)
    event_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=120)
    selected_slot_id: str | None = Field(default=None, max_length=100)
    customer_consent: bool = False


class Resolution(BaseModel):
    action: Literal["confirm", "cancel", "reschedule", "close"]
    note: str = Field(min_length=1, max_length=4000)
    event_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=120)
    selected_slot_id: str | None = Field(default=None, max_length=100)
    customer_consent: bool = False


def selection_context(payload):
    return {"selected_slot_id": payload.selected_slot_id, "customer_consent": payload.customer_consent} if payload.selected_slot_id else {}


def execute(payload, **extra):
    try:
        extra = selection_context(payload) | extra
        prior = existing_event(payload.event_id, payload.visit_id, payload.text, extra)
        if prior:
            result = prior
        else:
            result = workflow.invoke(payload.model_dump(exclude={"selected_slot_id", "customer_consent"}) | extra)["result"]
        return deliver(result)
    except EventConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnknownVisit as exc:
        raise HTTPException(404, "Visit not found") from exc


def deliver(result):
    # The decision and outbox entry are already committed. Mongo delivery is deferred.
    with connection() as conn:
        row = conn.execute("SELECT delivered FROM outbox WHERE event_id=%s", (result["event_id"],)).fetchone()
    return {**result, "log_delivery": "delivered" if row and row["delivered"] else "pending"}


def safe_flush(limit=3):
    try:
        return flush_outbox(limit=limit)
    except (PyMongoError, PostgresError, PublicSessionExpired):
        # The committed outbox remains available for a later retry.
        return None


def stream_call(payload):
    """Stream actual LangGraph node updates and the committed result as SSE."""
    def event(kind, data):
        return "event: " + kind + "\n" + "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"
    try:
        context = selection_context(payload)
        prior = existing_event(payload.event_id, payload.visit_id, payload.text, context)
        if prior:
            yield event("result", deliver(prior))
            return
        yield event("started", {"stage": "calling"})
        result = None
        for update in workflow.stream(payload.model_dump(exclude={"selected_slot_id", "customer_consent"}) | context, stream_mode="updates"):
            for stage, values in update.items():
                yield event("stage", {"stage": stage})
                if "result" in values:
                    result = values["result"]
        if result is None:
            yield event("error", {"message": "Workflow ended without a decision."})
        else:
            yield event("result", deliver(result))
    except EventConflict:
        yield event("error", {"message": "Event ID reused with different content."})
    except UnknownVisit:
        yield event("error", {"message": "Visit not found."})
    except Exception as exc:
        yield event("error", {"message": "Workflow failed (" + type(exc).__name__ + "). Retry with the same event ID."})


@app.post("/api/calls/stream")
def call_stream(payload: CallInput):
    return StreamingResponse(stream_call(payload), media_type="text/event-stream", background=BackgroundTask(safe_flush),
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/overview")
def overview():
    with connection() as conn:
        counts = conn.execute("""SELECT CASE WHEN o.status='pending' THEN 'held'
                                      WHEN v.status='reschedule_needed' THEN 'held'
                                      ELSE v.status END AS status,
                                        count(*) AS count
                                 FROM schedule a JOIN visits v ON v.id=a.visit_id
                                 LEFT JOIN slot_offers o ON o.visit_id=v.id
                                 GROUP BY 1 ORDER BY 1""").fetchall()
        return {"opening_message": CALL_OPENING, "status_counts": counts,
                "visits": conn.execute("SELECT count(*) AS n FROM schedule").fetchone()["n"],
                "cancelled_visits": conn.execute("SELECT count(*) AS n FROM visits WHERE status='cancelled'").fetchone()["n"],
                "technicians": conn.execute("SELECT * FROM technicians ORDER BY id").fetchall(),
                "waiting": conn.execute("""SELECT w.*,c.name,o.status AS offer_status FROM waiting_list w
                  JOIN customers c ON c.id=w.customer_id LEFT JOIN slot_offers o ON o.waiting_id=w.id ORDER BY priority""").fetchall(),
                "reviews": conn.execute("SELECT count(*) AS n FROM review_items WHERE resolved_by IS NULL").fetchone()["n"],
                "customers": conn.execute("""SELECT v.id AS visit_id,c.name,c.opted_out,v.status
                  FROM schedule a JOIN visits v ON v.id=a.visit_id
                  JOIN customers c ON c.id=v.customer_id ORDER BY v.id""").fetchall()}


@app.get("/api/dashboard")
def dashboard():
    with connection() as conn:
        result = conn.execute(DASHBOARD_QUERY).fetchone()
    payload = result["jsonb_build_object"]
    payload["opening_message"] = CALL_OPENING
    payload["reviews"] = payload.pop("reviews_list")
    return payload


@app.get("/api/schedule")
def schedule():
    with connection() as conn:
        return conn.execute(SCHEDULE_QUERY).fetchall()


@app.get("/api/timetable")
def full_timetable():
    return timetable()


@app.get("/api/reviews")
def reviews():
    with connection() as conn:
        return conn.execute("""SELECT r.*,c.transcript,c.created_at FROM review_items r
            JOIN call_responses c ON c.event_id=r.event_id WHERE r.resolved_by IS NULL ORDER BY c.created_at DESC""").fetchall()


@app.post("/api/calls")
def call(payload: CallInput, background: BackgroundTasks):
    result = execute(payload)
    background.add_task(safe_flush)
    return result


@app.post("/api/reviews/{event_id}/resolve")
def resolve(event_id: str, payload: Resolution, background: BackgroundTasks):
    with connection() as conn:
        row = conn.execute("SELECT visit_id FROM review_items WHERE event_id=%s", (event_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Review not found")
    call_input = CallInput(visit_id=row["visit_id"], event_id=payload.event_id, text=payload.note)
    context = selection_context(payload)
    if payload.action in ("confirm", "cancel"):
        context["customer_consent"] = payload.customer_consent
    result = execute(call_input, resolve_id=event_id, manual_action=payload.action, **context)
    background.add_task(safe_flush)
    return result


@app.post("/api/scenarios")
def scenarios():
    if CLOUD_MODE:
        try:
            return run_cloud_all()
        except RuntimeError as exc:
            raise HTTPException(409, "A scenario run is already in progress") from exc
    return run_all()


@app.post("/api/logs/flush")
def flush():
    try:
        return {"delivered": flush_outbox(limit=3 if CLOUD_MODE else 20)}
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable; outbox retained") from exc


@app.get("/api/evidence")
def evidence():
    try:
        db = mongo()
        document = db.decision_logs.find_one(mongo_scope_filter(), sort=[("created_at", -1)])
        handoffs = list(db.decision_logs.find({**HUMAN_HANDOFF_QUERY, **mongo_scope_filter()}).sort("created_at", -1).limit(10))
        return {"sql": SCHEDULE_QUERY, "schedule": schedule(), "mongo_document": document,
                "mongo_handoffs": handoffs, "pending": pending_count()}
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable") from exc


def pending_count():
    with connection() as conn:
        return conn.execute("SELECT count(*) AS n FROM outbox WHERE NOT delivered").fetchone()["n"]
