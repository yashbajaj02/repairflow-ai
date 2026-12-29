from contextlib import asynccontextmanager
import asyncio
from uuid import uuid4
from typing import Literal
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pymongo.errors import PyMongoError
from psycopg import OperationalError
from .db import connection, flush_outbox, mongo
from .seed import seed
from .queries import SCHEDULE_QUERY, HUMAN_HANDOFF_QUERY
from .scheduling import existing_event, EventConflict, UnknownVisit
from .workflow import workflow
from .scenarios import run_all


@asynccontextmanager
async def lifespan(app):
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


app = FastAPI(title="RepairFlow AI", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


class CallInput(BaseModel):
    visit_id: str
    text: str = Field(min_length=1, max_length=4000)
    event_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=120)


class Resolution(BaseModel):
    action: Literal["confirm", "cancel", "reschedule", "close"]
    note: str = Field(min_length=1, max_length=4000)
    event_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=120)


def execute(payload, **extra):
    try:
        prior = existing_event(payload.event_id, payload.visit_id, payload.text, extra)
        if prior:
            result = prior
        else:
            result = workflow.invoke(payload.model_dump() | extra)["result"]
        try:
            flush_outbox()
            result = {**result, "log_delivery": "delivered"}
        except PyMongoError:
            result = {**result, "log_delivery": "pending"}
        return result
    except EventConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnknownVisit as exc:
        raise HTTPException(404, "Visit not found") from exc


@app.get("/api/overview")
def overview():
    with connection() as conn:
        counts = conn.execute("""SELECT status,count(*) AS count FROM visits GROUP BY status ORDER BY status""").fetchall()
        return {"status_counts": counts,
                "visits": conn.execute("SELECT count(*) AS n FROM schedule").fetchone()["n"],
                "technicians": conn.execute("SELECT * FROM technicians ORDER BY id").fetchall(),
                "waiting": conn.execute("""SELECT w.*,c.name FROM waiting_list w JOIN customers c ON c.id=w.customer_id ORDER BY priority""").fetchall(),
                "reviews": conn.execute("SELECT count(*) AS n FROM review_items WHERE resolved_by IS NULL").fetchone()["n"],
                "customers": conn.execute("""SELECT v.id AS visit_id,c.name,c.opted_out,v.status
                  FROM visits v JOIN customers c ON c.id=v.customer_id ORDER BY v.id""").fetchall()}


@app.get("/api/schedule")
def schedule():
    with connection() as conn:
        return conn.execute(SCHEDULE_QUERY).fetchall()


@app.get("/api/reviews")
def reviews():
    with connection() as conn:
        return conn.execute("""SELECT r.*,c.transcript,c.created_at FROM review_items r
            JOIN call_responses c ON c.event_id=r.event_id WHERE r.resolved_by IS NULL ORDER BY c.created_at DESC""").fetchall()


@app.post("/api/calls")
def call(payload: CallInput):
    return execute(payload)


@app.post("/api/reviews/{event_id}/resolve")
def resolve(event_id: str, payload: Resolution):
    with connection() as conn:
        row = conn.execute("SELECT visit_id FROM review_items WHERE event_id=%s", (event_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Review not found")
    call_input = CallInput(visit_id=row["visit_id"], event_id=payload.event_id, text=payload.note)
    return execute(call_input, resolve_id=event_id, manual_action=payload.action)


@app.post("/api/scenarios")
def scenarios():
    return run_all()


@app.post("/api/logs/flush")
def flush():
    try:
        return {"delivered": flush_outbox()}
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable; outbox retained") from exc


@app.get("/api/evidence")
def evidence():
    try:
        db = mongo()
        document = db.decision_logs.find_one({}, sort=[("created_at", -1)])
        handoffs = list(db.decision_logs.find(HUMAN_HANDOFF_QUERY).sort("created_at", -1).limit(10))
        return {"sql": SCHEDULE_QUERY, "schedule": schedule(), "mongo_document": document,
                "mongo_handoffs": handoffs, "pending": pending_count()}
    except PyMongoError as exc:
        raise HTTPException(503, "MongoDB unavailable") from exc


def pending_count():
    with connection() as conn:
        return conn.execute("SELECT count(*) AS n FROM outbox WHERE NOT delivered").fetchone()["n"]
