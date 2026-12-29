# Pyrex Backend (FastAPI + MongoDB)

FastAPI + PyMongo backend powering **Pyrex**, a PDF-driven gamified RPG Python learning platform.

## Architecture

- `main.py` — FastAPI app, security headers, rate limiting, and all REST endpoints (auth, PDF curriculum, dynamic quizzes, skill assessments, progression, arena events, leaderboards, community)
- `curriculum_pdf.py` — Multi-PDF (`content/modules/*.pdf`) and single-PDF curriculum parser, CLI sync tool, and original PDF resolver (`content/source_pdfs/`)
- `question_generator.py` — Gemini structured-output generator + sandbox-verified parametric curriculum engine and server-side multi-type grader
- `sandbox.py` — Hardened AST-validated, secret-free isolated Python subprocess runner with output, recursion, exponent, and concurrency caps
- `auth.py` — `bcrypt` password hashing and `HS256` JWT helpers with production secret validation
- `xp_service.py` — Authoritative MongoDB ACID-transactional XP ledger (`xp_transactions` -> `users.xp`), deterministic idempotency keys, chapter-quiz daily tiers, 600 XP/day diminishing returns, and reconciliation
- `progression_service.py` — Unified transactional lesson completion handler (first-time completion vs retry vs repeat practice)
- `migrations/migrate_xp_ledger.py` — Dry-run, apply, verify, reconcile, and rollback CLI for Phase 1 XP ledger migration (see `migrations/README.md`)
- `database.py` — PyMongo client lifecycle, replica-set enforcement, idempotent index creation, and atomic integer sequence counters
- `models.py` / `schemas.py` — Pydantic v2 MongoDB document models and API request/response schemas
- `game_data.py` — RPG character classes, Pip mascot stages, cosmetics, achievements, and XP/level evaluation helpers
- `seed.py` — Idempotent curriculum sync, competitive event metadata, and dev demo guild bootstrap

## MongoDB Collections

- `curriculum_documents` — Versioned parsed PDF syllabus documents and study sections
- `modules` — Curriculum worlds with embedded dynamic `lessons` slots
- `quiz_sessions` & `question_history` — Server-side dynamic quiz sessions (answer keys never sent to client) and per-user anti-repetition hashes
- `users`, `user_progress`, `xp_transactions`, `user_achievements` — Learner accounts, progress, XP ledger, cosmetics, and milestones
- `assessments`, `events`, `event_entries`, `community_posts`, `counters` — Skill trials, timed competitions, guild discussions, and atomic ID sequences

## Local Setup

1. Start the local single-node MongoDB replica set (`rs0` on `127.0.0.1:27018`, required for ACID transactions — or use MongoDB Atlas):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_local_rs.ps1
```

2. Copy `.env.example` to `.env` and configure `MONGODB_URI` (`mongodb://127.0.0.1:27018/?replicaSet=rs0` locally, or your Atlas URI):

```bash
cd backend
cp .env.example .env
```

2. Create a virtual environment, install dependencies, and run the server:

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

3. Sync curriculum PDFs from disk anytime:

```bash
python curriculum_pdf.py sync
```

## Run Tests

Tests use an isolated temporary database (`pyrex_test_<id>`) on your configured MongoDB instance and drop it automatically on teardown:

```bash
pytest test_api.py -v
```
