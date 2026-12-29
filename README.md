# RepairFlow AI

Yash Bajaj's Shramii AI/ML internship assignment. RepairFlow simulates customer calls for a fictional appliance repair company. A LangGraph workflow collects responses, validates details, makes scheduling decisions and routes exceptions to a human.

Open the [public demo](https://repairflow-ai-xi.vercel.app/) with access token **1234**. Each public workspace uses isolated synthetic data and mock extraction. For cloud setup and access controls, see the [Vercel deployment guide](docs/vercel-deployment.md).

## Run on Linux

Prerequisites are Python 3.12 via [uv](https://docs.astral.sh/uv/), Node.js 20.19+ or 22.12+, Corepack, and Docker with Compose. PostgreSQL and MongoDB can also be provided locally through `.env`.

```bash
./scripts/setup.sh
./scripts/dev.sh
```

Open http://127.0.0.1:5173 for the dashboard and http://localhost:8000/docs for the API. Setup creates `.env` from `.env.example`, starts the databases, seeds the demo and installs the frontend. The backend also seeds an empty database on startup. The default mode uses a deterministic local extractor so the demo works without API keys.

For existing local databases, copy `.env.example` to `.env`, set the connection URLs, then run the following.

```bash
uv venv --python 3.12
uv pip sync requirements.lock
corepack pnpm --dir frontend install --frozen-lockfile
.venv/bin/python -m backend.seed
./scripts/dev.sh
```

Use a dedicated local database. To restore the initial 10 visits, 3 technicians and 4 waiting customers, stop the app and run `./scripts/reset.sh --yes`. This deletes RepairFlow data in the configured databases. The seed uses the next day in Asia/Kolkata. The synthetic schedule remains usable after that date.

## Model and tracing

For Groq, set `EXTRACTION_MODE=groq`, `GROQ_API_KEY` and optionally `GROQ_MODEL` in your local `.env`. LangChain's ChatGroq uses a prompt and Pydantic structured output. A timeout or invalid output routes to human review. Never commit the key. No paid plan is required by the code.

For LangSmith, set `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` and `LANGSMITH_TRACING=true`. Then run

```bash
.venv/bin/python -m scripts.verify_live
.venv/bin/python -m scripts.trace_demo --share
```

Live verification checks Hindi and English structured extraction and runs all eight cases against isolated schemas using Groq. The trace script publishes links to synthetic runs when `--share` is supplied. Omit that flag to keep the runs private. The failed run injects a timeout, verifies human handoff, then raises an error so the trace is marked failed.

Verified shared traces from this project

- [Successful confirmation with Groq](https://smith.langchain.com/public/58659167-24b5-4d4b-81da-a2bcfe9a4427/r)
- [Failed diagnostic with human handoff](https://smith.langchain.com/public/ca447237-b49d-468b-8086-58de8523b15e/r)

## How it works

The [workflow diagram](docs/workflow.md) shows conditional routing. The calling agent handles keypad input and no answer. The detail agent extracts intent, language, appliance problem, landmark and a specific time. The decision agent applies deterministic rules in a PostgreSQL transaction. It retrieves FAQ evidence for questions and escalates missing answers. The model cannot write schedules.

PostgreSQL stores customers, technicians, slots, visits, the schedule, the waiting list and call responses. Its constraints and transaction protect the shared schedule. MongoDB stores flexible transcripts, extracted JSON and decision documents. A PostgreSQL outbox retries MongoDB delivery with stable document IDs. The API reports pending delivery if MongoDB is unavailable.

An explicit cancellation or successful reschedule creates a 15-minute simulated offer for the first eligible waiting customer. Acceptance confirms the assignment. Decline or expiry releases the slot to the next eligible customer. Expiry is checked when the timetable is opened or a scheduling decision runs. No notifications are sent. An unclear reschedule retains the old slot until a new time is allocated with customer consent. No answer queues review and never cancels. Opt-out blocks future contact and removes the customer from waiting-list eligibility. Manual review resolutions are recorded as new events.

Start at **Welcome**, then use **Guided demo** for cancellation and a later change of availability. The timetable shows available, booked, confirmed and held slots. Human review explains each action and lets the reviewer select an available time.

Existing cloud installations need the additive [slot offers migration](backend/migrations/001_slot_offers.sql) applied with the database administrator role before deploying this version. New local and cloud schemas include the table through the normal setup.

## Inspect the demo

Use Call simulator to press 1, 2, 3 or 7, simulate no answer, or enter Hindi or English text. For example, confirm a visit and then enter “Actually, I will not be home”. Agent workflow displays the stages and JSON. Technician schedule shows committed assignments and waiting-list status. Human review records a note and a resolution. Test scenarios runs all eight cases in isolated PostgreSQL schemas. Database evidence displays the live SQL query and MongoDB documents.

The simulator streams actual graph stage completions over server-sent events. If the connection fails, use Retry same event to safely recover the recorded result.

The schedule query is in `backend/queries.py`. In MongoDB, run

```javascript
db.decision_logs.find({next_step: "human_review"}).sort({created_at: -1})
```

## Tests and deliverables

```bash
.venv/bin/python -m pytest -q
corepack pnpm --dir frontend build
```

Tests require PostgreSQL and MongoDB. They use mock extraction even if Groq is configured. They cover the eight cases, concurrent allocation, duplicate events, opt-out, failures, MongoDB delivery and manual resolution. See the [test report](docs/test-report.md), [integration design](docs/integration.md), [demo script](docs/demo-script.md), and [interview guide](docs/interview.md). The ten validated bilingual examples are in `data/training_examples.jsonl`. No training is performed.

The final narrated demo video will be provided separately via Google Drive.

## API and limitations

`POST /api/calls` accepts `visit_id`, `text` and an optional `event_id`. The same payload sent to `POST /api/calls/stream` returns a stream of stage and result events. Reuse the same event ID and content on retries. Reusing an ID with different content returns 409 on the JSON endpoint or an error event on the stream. `GET /api/overview`, `/api/schedule`, `/api/reviews` and `/api/evidence` expose the current view. `POST /api/reviews/{event_id}/resolve` accepts an action and note. `POST /api/scenarios` runs the cases and `POST /api/logs/flush` retries delivery.

This is a text simulation. Cloud deployments require a shared demo token and apply durable request limits. The scheduler uses one-hour slots for a single day, and a transaction-level advisory lock serializes mutations. Production authentication and consent policy are described in the integration design.

Author Yash Bajaj · GitHub [yashbajaj02](https://github.com/yashbajaj02)
