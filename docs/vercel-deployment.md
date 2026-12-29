# Vercel deployment

The repository uses Vercel Services to route `/api/*` to FastAPI and other paths to Vite on the same origin. Services is in beta. The Python entrypoint always enables cloud protections. Add a live URL only after the deployed workflow passes the checks below.

## Free accounts and resources

1. Use Vercel Hobby for this personal demo. Import `yashbajaj02/repairflow-ai` from GitHub at the repository root. Use the Services configuration and keep paid add-ons disabled.
2. Create a separate free PostgreSQL project for the demo. For Supabase, choose the transaction pooler connection string under **Connect** and add `sslmode=require`. For Neon Free, use its pooled connection string with TLS. Keep the database password private.
3. Create a separate MongoDB Atlas Free (M0) cluster and a database user with read/write access only to `repairflow_demo`. Copy the `mongodb+srv` driver connection string and URL-encode the password if needed.
4. Configure Atlas network access for the Vercel runtime. Hobby egress addresses may change. If you allow `0.0.0.0/0`, use a strong unique password, TLS and a narrowly scoped user. If broad network access is unacceptable, arrange approved network access before deploying.
5. Check the provider dashboards for free-plan limits. Keep paid upgrades, backups and add-ons disabled.

## Configure secrets

In Vercel Project Settings → Environment Variables, set the following for the deployment environment. Never use `VITE_` prefixes for secrets.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Supabase transaction pooler or Neon pooled PostgreSQL URL with TLS |
| `MONGO_URL` | Atlas SRV connection string |
| `MONGO_DB` | `repairflow_demo` |
| `DEMO_ACCESS_TOKEN` | A random value of at least 32 characters |
| `EXTRACTION_MODE` | `mock` for the free, predictable demo |
| `MODEL_DAILY_LIMIT` | `0` to disable model calls |
| `LANGSMITH_TRACING` | `false` |

Generate the token locally with `openssl rand -hex 32`. Share it privately with the reviewer. The dashboard asks for it and keeps it in the browser session. Demo API routes except health and session require the token in a request header. Rotate it in Vercel and redeploy if exposed.

To enable Groq, first verify the account's free limits. Set `EXTRACTION_MODE=groq`, `GROQ_API_KEY`, `GROQ_MODEL` and a small `MODEL_DAILY_LIMIT` between 1 and 100. PostgreSQL enforces the daily limit across instances and resets it at UTC midnight. Failed requests also consume the budget. Keep LangSmith tracing disabled in the cloud unless deliberately configured.

## Initialize and deploy

Create a local `.env.cloud.local` file with the cloud `DATABASE_URL`, `MONGO_URL`, `MONGO_DB` and `REPAIRFLOW_CLOUD=true`. This file is ignored by Git. If it already exists, fill in its blank database URLs and preserve its token. Use the same dedicated demo databases configured in Vercel. The setup checks for remote URLs and requires PostgreSQL TLS, then pings MongoDB before creating tables. From the repository root run

```bash
uv run --no-project --env-file .env.cloud.local .venv/bin/python -m backend.cloud_setup
```

This creates the private `repairflow` schema and seeds 10 visits, 3 technicians and 4 waiting customers if it is empty. It also provisions a separate `rf_scenarios` schema for tests and revokes public, anonymous and authenticated access to both schemas. It does not reset existing demo records. Run it before opening the deployment. The database role needs schema creation permission during setup. Add the same URLs as sensitive Vercel environment variables and redeploy after saving them.

If the schemas were already provisioned, skip initialization. The runtime role needs schema usage and table read/write access in both schemas, plus `TRUNCATE` on the scenario tables for isolated resets. It does not need schema creation permission.

Import the repository in Vercel, confirm the Services settings and deploy. Redeploy after changing environment variables. The root `vercel.json` contains the routing. The browser calls relative `/api` paths. Local development uses the Vite proxy to local FastAPI.

## Verify the actual deployment

Open the URL shown by Vercel. Confirm the workspace asks for the token and that an unauthenticated request to `/api/overview` returns 401. The protected `/api/readiness` endpoint reports connectivity for each database without returning credentials. Unlock the dashboard and check the initial counts. Simulate a confirmation, then cancel the same visit and inspect the waiting-list promotion. Run all eight scenarios and inspect the PostgreSQL and MongoDB evidence screens. If MongoDB delivery is pending, use Retry pending logs on the evidence screen.

Only add the deployment URL to the README after these checks pass. A healthy landing page alone does not verify the API and databases.

## Serverless behavior

The cloud entrypoint never starts the local background worker or seeds on request. Each write attempts a bounded outbox delivery. Failed deliveries remain in PostgreSQL and can be retried on the next write or through the protected retry endpoint. With no traffic, pending records wait for a retry. MongoDB document IDs make retries idempotent.

Authenticated API requests have global and per-client minute limits. Scenario runs have an additional global limit and use a serialized, pre-provisioned sandbox. Request bodies are limited at the application layer. Platform invocations can still consume Hobby allowances, including rejected requests. Monitor Vercel usage and disable the deployment if it is abused.

Official references are [Vercel Services](https://vercel.com/docs/services), [Supabase connections](https://supabase.com/docs/guides/database/connecting-to-postgres), [Neon pooling](https://neon.com/docs/connect/connection-pooling) and [Atlas Free clusters](https://www.mongodb.com/docs/atlas/tutorial/deploy-free-tier-cluster/).
