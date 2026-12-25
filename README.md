![Unit Tests](https://github.com/kalanjiyam-org/kalanjiyam/actions/workflows/basic-tests.yml/badge.svg)

# Kalanjiyam

Kalanjiyam is an open **Siddha Knowledge Systems digital library and collaborative OCR/proofing platform** whose mission is to make Siddha literature and knowledge accessible to all. Hosted at <https://kalanjiyam.org>.

This repository contains Kalanjiyam's core web application, background task workers, database migrations, and *seed* scripts for populating a development database with lookup tables, texts, and dictionaries.

---

## Features

- **Document ingestion:** Upload PDFs, DOCX/DOC files, or images (JPG, PNG, WEBP) to create proofing projects, with automatic 200 DPI page rendering and text extraction for machine-readable PDFs.
- **Multi-engine OCR & Enhanced OCR:** Integrates with a remote OCR service supporting multiple engines (`gemma_ocr`, `indic_ocr`, `chandra`, `tesseract_manuscript`, `dots_ocr`), optional preprocessing, line segmentation, and upscaling.
- **Dual-mode proofing editor:** Side-by-side OpenSeadragon scan viewer with bounding-box overlays, **Replica View** (layout blocks), and **Flow View** (TipTap rich-text editor with math and table support).
- **Versioning & collaboration:** Per-page version tracks (e.g., `role:p1`, `ocr:<engine>`), optimistic locking, review statuses, discussion boards, and folder-based project organization.
- **Translation & AI workflows:** Page/revision translation, direct DOCX translation, optional archival metadata extraction, and optional handsfree voice editing/ASR (`VOICE_EDIT_ENABLED`).
- **Digital library & tools:** Public catalog (`/books/`), morphological parses (`/parses/`), dictionaries (`/tools/dictionaries/`), and optional OpenSearch full-text search (`/search/`).
- **Multi-tenant access control:** Organizations (`groups`), role-based access (`guest`, `registered_user`, `p1`, `p2`, `moderator`, `org_admin`, `master_user`, `super_admin`, `meta_analyst`), quotas, and optional per-org S3 buckets.

---

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| **Backend** | Python 3.11+, Flask, Gunicorn, Flask-Login, Flask-WTF, Flask-Babel, Flask-Admin, Flask-Compress |
| **Frontend** | Jinja2 templates, Alpine.js, Tailwind CSS, esbuild, TypeScript, TipTap, OpenSeadragon, KaTeX |
| **Database** | SQLAlchemy 1.4, Alembic (SQLite locally; PostgreSQL 15 in Docker/production) |
| **Background tasks** | Celery + Redis 7 (broker & result backend) |
| **Document & image** | PyMuPDF (`fitz`), Pillow, OpenCV, NumPy, SciPy, python-docx |
| **Storage** | Local filesystem or S3-compatible object store (`boto3`, Versity Gateway in Docker) |
| **Search (optional)** | OpenSearch (`opensearch-py`) |
| **Observability** | Sentry (production), OpenTelemetry, Prometheus client |

---

## Quickstart

### Prerequisites

- **Docker** (for the Docker Compose workflow) — <https://docs.docker.com/get-docker/>
- **Or** for bare-metal development: Python 3.11+, Node.js/npm, and Redis.

### 1. Configure environment

```bash
git clone https://github.com/kalanjiyam-org/kalanjiyam.git
cd kalanjiyam
cp .env.example .env
```

Edit `.env` before starting:
- Set a strong `SECRET_KEY`.
- Set `FLASK_UPLOAD_FOLDER` to an **absolute path** (required by config validation).
- Set `SQLALCHEMY_DATABASE_URI` (defaults to `sqlite:///database.db` for local bare-metal dev).
- If using `STORAGE_BACKEND=s3`, set `S3_BUCKET`, `S3_ACCESS_KEY_ID`, and `S3_SECRET_ACCESS_KEY`.

### 2. Run locally (bare-metal)

With your Python virtual environment activated and dependencies installed (`npm install`, Python dependencies from `pyproject.toml`):

```bash
# Run database migrations and seed base lookup tables
alembic upgrade head
python -m kalanjiyam.seed.lookup

# Start Redis and Celery (listens on all routed queues)
make redis
make celery        # or ./scripts/start_celery.sh

# Start Flask (port 5000) + Tailwind & esbuild watchers
make devserver
```

Then open `http://localhost:5000` in your browser.

### 3. Run with Docker Compose

```bash
make docker-start
```

The local Docker stack (`deploy/local/docker-compose.yml`) starts the web app (default port `5002`, controlled by `KALANJIYAM_DEV_HOST_PORT`), PostgreSQL 15, Redis 7, specialized Celery workers, Versity Gateway (S3), and OpenSearch.

---

## Background Tasks (Celery & Redis)

Kalanjiyam routes background work across isolated queues:
`default`, `pdf_processing`, `ocr`, `translation`, `low_priority`, `s3_batch`, `search_index`, and `metadata`.

- In **Docker**, dedicated worker containers consume each queue so long-running jobs (such as archival metadata extraction or PDF rendering) do not starve live editor OCR.
- In **local bare-metal dev**, always use `make celery` or `./scripts/start_celery.sh` so a single worker listens to **all** routed queues—otherwise routed tasks will remain queued in Redis.

---

## OCR & AI Services

Kalanjiyam calls an external OCR/AI service over HTTP (`OCR_BACKEND=remote`). Set `OCR_SERVICE_URL` / `AI_SERVICE_URL` and the corresponding API key in `.env` to point at a running [kalanjiyam-ocr-service](https://github.com/Thogai-labs/kalanjiyam-ocr-service) instance. Without it, OCR and AI features are unavailable, while the rest of the application runs normally.

---

## Repository Layout

```text
kalanjiyam/
├── __init__.py       # Flask app factory (create_app) and blueprint registration
├── models/           # SQLAlchemy ORM models (proofing, auth, groups, batch, archival, search, texts)
├── views/            # Flask blueprints (proofing, public books, dictionaries, parses, search, auth, api)
├── tasks/            # Celery app and background tasks (projects, ocr, translation, s3_batch, metadata, search)
├── utils/            # Storage abstraction, OCR client/persistence, PDF extraction, quotas, access control
├── services/         # Higher-level services (JSONL import, meta-analytics)
├── search/           # OpenSearch client, schema, indexer, and query helpers
├── static/           # Source JS/TS/CSS/images and compiled assets (static/gen/)
├── templates/        # Jinja2 HTML templates
└── seed/             # Database seed scripts (lookups, texts, dictionaries)
migrations/           # Alembic schema migrations
deploy/               # Docker Compose setups and deploy scripts (local, staging, prod)
scripts/              # Helper scripts (start_celery.sh, DB initialization, maintenance)
docs/                 # Sphinx RST docs and API payload specifications
test/                 # Pytest backend tests and Jest frontend tests
```

---

## Deployment Environments

| Environment | How to start | Notes |
|-------------|--------------|-------|
| **Local** | `make devserver` (bare-metal) or `make docker-start` | SQLite or PostgreSQL; S3 via bundled Versity Gateway in Docker |
| **Staging** | `deploy/staging/kalanjiyam-runner` | Local filesystem storage; CI use |
| **Production** | `./deploy/prod/deploy.sh` | PostgreSQL, S3 via Versity Gateway, nginx TLS |

See [`deploy/README.md`](deploy/README.md) for per-environment details and [`docs/production-deploy.rst`](docs/production-deploy.rst) for the full production guide.

---

## Testing & Code Quality

```bash
# Backend unit tests (in-memory SQLite, SEARCH_ENABLED=false)
pytest

# Frontend JS tests (Jest)
npm test

# Linting & formatting
ruff check .
black --check .
```

---

## Documentation

Full technical documentation: <https://kalanjiyam.readthedocs.io/en/latest/>

Key docs in this repository:
- [`docs/architecture.rst`](docs/architecture.rst) — Architecture notes
- [`docs/background-tasks-with-celery.rst`](docs/background-tasks-with-celery.rst) — Celery & Redis setup
- [`docs/ocr-service-contract.rst`](docs/ocr-service-contract.rst) — OCR service API contract
- [`docs/multi-tenant.rst`](docs/multi-tenant.rst) — Organizations and multi-tenancy
- [`docs/search.rst`](docs/search.rst) — OpenSearch configuration

---

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for contribution guidelines. Join our [Discord channel](https://discord.gg/7rGdTyWY7Z) for ongoing technical discussions and roadmap updates.
