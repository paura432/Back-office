# `services` folder

This folder contains **all the backend services** (APIs and background workers) related to the company for the cross-functional AI Engineering project.

Each subfolder inside `services/` must correspond to **one specific service** (for example: `admin-api`, `data-processor-worker`) and include its own technical and functional documentation.

- **Main purpose**: to centralize all the backend logic, APIs, and queue consumers that support the company's use cases.
- **Recommendation**: document in this file (or in sub-READMEs) the services you add, their objective, the technology used, and how to run them.

> _Spanish version: [README.es.md](./README.es.md)._

## Current Service

`api/` contains the FastAPI development service. `GET /health` returns
`{"status":"ok"}` and `GET /status` checks the PostgreSQL connection. Business
and authentication routes are declared but remain `501 Not Implemented` stubs;
they do not provide business behavior or auth. See [api/README.md](api/README.md)
for local usage and dependency updates.

From the repository root, `docker compose up --build -d --wait` builds this folder's
Dockerfile and starts the `api` container on loopback port 8000 with Uvicorn reload.
The service uses Python 3.12, uv 0.6.17 and frozen dependencies from `api/uv.lock`.
Sources are bind-mounted at `/app`; dependencies are installed outside the mount.
Other containers use `api:8000`; browsers use the Next.js frontend's `/api` rewrite.

`reporting/` is not a separate service: it holds the `/reporting` router of the
business performance pipeline, mounted by `api/main.py`. Its logic lives in
`data/pipelines/business_performance/`. See [reporting/README.md](reporting/README.md).

`job_runner/` is not a separate service either: it is the module that owns the
`public.job_runs` state of the nightly jobs (`scripts/nightly_export.py`), which
run as their own process from the OS crontab, outside the API. See
[job_runner/README.md](job_runner/README.md).

`knowledge/` is not a separate service either: it holds the `POST /knowledge/query`
router of the sales knowledge assistant (RAG), mounted by `api/main.py`. Its logic
lives in `data/pipelines/rag.py` and `data/process/rag.py`; Compose adds the `qdrant`
service it needs. See [knowledge/README.md](knowledge/README.md) and
[`docs/rag/rag-design.md`](../docs/rag/rag-design.md).

`agent/` is not a separate service either: it holds the LangGraph support agent
(`POST /agent/query` and `GET /agent/traces/{trace_id}`), mounted by `api/main.py`.
Its nodes call `retrieve()` and `generate_answer()` from `data/pipelines/rag.py`.
See [agent/README.md](agent/README.md).
