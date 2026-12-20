# 10. Infrastructure: local now, AWS later

**Now:** Docker Compose (Postgres 16 + pgvector), FastAPI via uvicorn, worker as a separate
process, Vite dev server. Everything runs on one machine, and with the Ollama defaults, with
no API keys at all.

**The API is containerised; the worker and the migrations are not.** `backend/Dockerfile` is a
two-stage build — toolchain and a venv in the builder, `libpq5` and a non-root `youth` user
in the runtime — and `docker compose up backend` serves it on :8000 against the `db` service.
What it deliberately leaves out is as much of the design as what it includes:

- **`scripts/` is excluded from the image** (`.dockerignore`), so nothing in the container can
  apply a migration, while `migrations/` *is* copied in for reference. Schema changes are a
  deliberate act against a specific database, not something a container does to whatever it
  finds at boot — an image that migrates on start will eventually be scaled to two replicas and
  race itself, and in the target topology the thing being migrated is RDS. Migrate and seed
  from the host venv.
- **Compose runs no worker service.** A container that both serves and generates would tie the
  two lifecycles together, and they are already separate processes precisely because the
  pipeline is going to become Step Functions rather than a scaled copy of the API. The API in
  Docker with `python -m app.pipeline.runner` on the host is the honest shape of the target.
- **One uvicorn worker, scaled by replicas rather than pre-fork.** Each worker holds its own
  asyncpg pool, so pre-fork multiplies connections against the database's fixed budget while
  replicas at least make that count visible. It also keeps the `LoginThrottle` caveat (§3.2)
  from getting quietly worse: in-process state means N processes is N× the budget, and one
  replica per container keeps that ratio legible.
- **No media volume, of any kind.** Image bytes are rows in `media_objects`, so they arrive
  with the database and leave with it. This was a named volume, and that is exactly how the
  problem was found: a volume is its own storage, so images written by a host-venv run were
  404s inside the container while `articles.generated_imagery` still pointed at every one of
  them. §3.4b's point was that these are live article assets rather than a cache — the fix for
  which is to stop having a second place they can be lost from.

**Serverless target, written 2026-12-20 (`infra/terraform/`, not yet applied to an account):**

| Local | Serverless |
|---|---|
| Worker process, polling | ECS Fargate task, `runner --drain`: started when work is queued, exits when the queue is empty |
| API timer (`social/schedule.py`), n8n | EventBridge Scheduler: a tick every 5 minutes (`serverless/tick.py`) and a weekly research event |
| uvicorn | Lambda through Mangum, behind an API Gateway HTTP API |
| Local Postgres | RDS PostgreSQL 16 with pgvector |
| Ollama / llama-server | Bedrock: Claude (articles on Sonnet, labelling on Haiku), Titan v2 embeddings |
| Vite / Caddy | Amplify Hosting; the browser calls API Gateway directly |
| In-process rate limits | `throttle_state` in Postgres |
| `.env` | Terraform variables; Secrets Manager for the ECS tasks |

**Per-stage Lambdas under Step Functions were the plan here, and were not built.** One task
per batch of work keeps what the orchestrator guarantees as it is: it owns every
transaction boundary, commits per stage, and recovers a dead worker by its heartbeat. A state
machine of stage Lambdas would have to re-derive the no-double-execution guarantee, and
synthesis calls run 12 minutes against Lambda's 15. The task costs only while it runs.
Images stay in the database, so S3 is not needed. The details and the cost are in
[infra/terraform/README.md](../../infra/terraform/README.md); what the setting changes in the
code is in `backend/CLAUDE.md` ("Serverless deployment").
