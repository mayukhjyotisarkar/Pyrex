# Pyrex — Gamified RPG Python Learning Platform

![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-PyMongo-47A248?logo=mongodb&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-6-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?logo=tailwindcss&logoColor=white)
![CodeMirror](https://img.shields.io/badge/CodeMirror-6-D30707)

**Pyrex** is a full-stack RPG-inspired Python learning platform built with **FastAPI**, **MongoDB**, **React**, and **TypeScript**. Learners choose an RPG hero class, study directly from uploaded curriculum PDFs, conquer dynamically generated coding quests, evolve their character alongside **Pip** (the chubby smart penguin companion), and compete in timed coding arenas.

---

## Key Features

### PDF-Driven Curriculum & Learn-First Reader
- **Zero Hardcoded Quiz Banks**: Curriculum chapters, study sections, learning objectives, key terms, and code snippets are parsed directly from uploaded module PDFs stored in `backend/content/modules/` (with original designed source PDFs in `backend/content/source_pdfs/`) and synchronized into MongoDB.
- **Inline Original PDF Preview**: Built with `pdfjs-dist` featuring zoom controls, download support, a **real-time scroll-following reading progress bar**, and a **Skip Theory** option so learners can jump straight to challenges anytime.
- **Interactive Notes & Live Examples**: Switch between the original PDF and interactive section notes with editable, runnable Python code blocks.

### Dynamic, Non-Repeating Multi-Type Quiz Engine
- **5 Question Formats**: Multiple Choice (`mcq`), Fill-in-the-Blank (`fill_blank`), Output Prediction (`output_prediction`), Debugging (`debugging`), and Python Coding (`code`).
- **Strict Syllabus Grounding**: Generates fresh questions and hints grounded strictly in the active module's uploaded PDF via **Google Gemini** (`google-genai` structured JSON outputs) with a seamless, sandbox-verified parametric curriculum engine fallback when `GEMINI_API_KEY` is unset.
- **Server-Side Grading & Anti-Repetition**: Answer keys stay strictly server-side in `quiz_sessions`, and per-user `question_history` hashes prevent repeating questions within a quiz or across attempts.

### Modern CodeMirror 6 Python IDE & Hardened Sandbox
- **Full IDE Ergonomics**: Every code space across the Practice Arena, Lessons, Dynamic Quizzes, Study Examples, Events, and Landing Demo runs **CodeMirror 6** (`@codemirror/lang-python`) with:
  - Auto-closing brackets & quotes (`()`, `[]`, `{}`, `""`, `''`), smart skip-over, paired backspace, and selection wrapping
  - WCAG AA Python 3 syntax highlighting, matching bracket highlights, line numbers, code folding, and active-line highlight
  - Smart 4-space Python colon auto-indentation, `Tab` / `Shift+Tab`, `Ctrl+/` comment toggle, `Ctrl+F` search & replace, Python built-in/method autocomplete, `Ctrl+Enter` run shortcut, and an accessible copy button
- **Isolated Python Runner**: Executes student code in an AST-validated, secret-free isolated subprocess with bounded stdout, recursion depth & exponent caps, and concurrency throttling.

### RPG Progression, Competitions & Dual Theme
- **5 Hero Archetypes**: `Mage`, `Swordmaster`, `Beast Tamer`, `Healer`, and universal `Wanderer` (*Char for All*) with 4 XP-driven visual evolution stages and equippable event cosmetics/gadgets.
- **9-World Adventure Roadmap**: Winding SVG quest map progressing from **World 1: Python Origins** through **World 9: Function Citadel** with Star Milestone unlocks and timed Skill Calibration Trial.
- **Arena Events, Leaderboards & Guild Hall**: Timed coding competitions with server-verified timers, Weekly & All-Time XP leaderboards, and a Community Guild discussion board with upvotes.
- **Dual Theme + Playable Snake Arcade**: Midnight Cosmic Dark Mode (`#000018`) and calm Minecraft-inspired Sky-Blue Light Mode with 3D blocky voxel clouds, a square pixel sun, WCAG AA contrast, and a playable AI-attract Snake game on the landing page.

---

## Included Curriculum Modules

Pyrex ships with 9 structured Python study PDFs out of the box (and supports adding or replacing modules without touching code):

| World | Module PDF | Topic Focus |
|---|---|---|
| 1 | `module_01_introduction_to_python.pdf` | Introduction to Python, Interpreter, Syntax & `print()` |
| 2 | `module_02_python_fundamentals.pdf` | Variables, Data Types, Operators & Expressions |
| 3 | `module_03_python_lists.pdf` | Lists, Indexing, Slicing & List Methods |
| 4 | `module_04_python_loops.pdf` | `for` Loops, `range()`, `while` Loops, `break` & `continue` |
| 5 | `module_05_python_sets.pdf` | Sets, Uniqueness & Set Operations |
| 6 | `module_06_python_tuples.pdf` | Tuples, Immutability & Unpacking |
| 7 | `module_07_python_strings.pdf` | Strings, Slicing, Formatting & String Methods |
| 8 | `module_08_python_dictionaries.pdf` | Dictionaries, Key-Value Lookups & `.get()` |
| 9 | `module_09_python_functions.pdf` | Functions (`def`), Parameters, Return Values & Scope |

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, PyMongo, PyJWT, bcrypt, pypdf, google-genai |
| **Database** | MongoDB (local `mongod` or MongoDB Atlas) |
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS v4, React Router v7, Framer Motion, CodeMirror 6, PDF.js (`pdfjs-dist`), Lucide Icons, Lottie & Rive |
| **Testing & Quality** | `pytest` + `httpx` (backend API & security tests), `tsc`, `oxlint`, Playwright headless Chrome `div`/WCAG/IDE audit suite |

---

## Project Structure

```text
Pyrex/
├── backend/
│   ├── main.py                  # FastAPI app, security headers, rate limits & all REST endpoints
│   ├── auth.py                  # bcrypt password hashing & HS256 JWT auth
│   ├── database.py              # MongoDB connection, indexes & atomic integer counters
│   ├── models.py                # Pydantic v2 MongoDB document models
│   ├── schemas.py               # API request/response validation schemas
│   ├── curriculum_pdf.py        # Multi-PDF & single-PDF parser, CLI sync & PDF resolver
│   ├── question_generator.py    # Gemini structured-output + sandbox-verified curriculum engine
│   ├── sandbox.py               # Hardened AST-validated isolated Python execution runner
│   ├── game_data.py             # RPG classes, Pip mascot stages, cosmetics, achievements & XP math
│   ├── seed.py                  # Idempotent curriculum, event metadata & demo guild bootstrap
│   ├── test_api.py              # End-to-end API, PDF curriculum & security regression tests
│   ├── content/
│   │   ├── modules/             # Parsed per-module curriculum PDFs (Modules 01–09)
│   │   └── source_pdfs/         # Original designed module PDFs served in inline PDF preview
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── index.html               # Pre-paint theme init & Google Fonts (Pixelify Sans, VT323, JetBrains Mono)
    ├── scripts/
    │   └── audit-divs.mjs       # Headless Chrome layout, WCAG AA contrast, cloud & IDE test suite
    └── src/
        ├── App.tsx              # Router & persistent shell (backdrop, navbar, mascot, cursor)
        ├── index.css            # Dark & Minecraft Sky-Blue Light Mode tokens + animations
        ├── components/          # PythonCodeEditor, ModulePdfPreview, StudyMaterialReader,
        │                        # LessonModal, DynamicChapterQuizModal, PixelCloudDecor,
        │                        # AnimatedPixelBackdrop, SnakeHeroGame, roadmap/*
        ├── pages/               # Landing, Curriculum (Quest Map), Lesson, Practice, Assessment,
        │                        # CharacterSelect, Evolution, Events, Leaderboard, Community, Auth
        ├── context/             # AuthContext, ThemeContext, MascotContext
        └── services/api.ts      # Typed REST & PDF binary client
```

---

## Quick Start (Local Development)

### Prerequisites
- **Python 3.11+**
- **Node.js 20+** and **npm**
- **MongoDB** (MongoDB Atlas or local single-node replica set `--replSet rs0` via `backend/scripts/start_local_rs.ps1`)

### 1. Clone the Repository
```bash
git clone https://github.com/mayukhjyotisarkar/Pyrex.git
cd Pyrex
```

### 2. Configure & Start the Backend
```bash
cd backend
cp .env.example .env
```

Edit `backend/.env` with your MongoDB replica set URI (for local dev, run `powershell -ExecutionPolicy Bypass -File backend/scripts/start_local_rs.ps1` and set `MONGODB_URI=mongodb://127.0.0.1:27018/?replicaSet=rs0`; Atlas URIs work out of the box) and optional `GEMINI_API_KEY`:

| Variable | Description | Default |
|---|---|---|
| `MONGODB_URI` | MongoDB local or Atlas connection string (required) | — |
| `MONGODB_DB_NAME` | Target MongoDB database name | `pyrex` |
| `PYREX_ENV` | `development` or `production` (production enforces strong secret & admin allowlist) | `development` |
| `PYREX_SECRET_KEY` | HS256 JWT signing key (`>= 32` random chars required in production) | Dev key |
| `PYREX_CORS_ORIGINS` | Comma-separated allowed frontend origins | `http://localhost:5173,http://127.0.0.1:5173` |
| `GEMINI_API_KEY` | Optional Google Gemini API key for AI question generation | *(fallback engine)* |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `PYREX_ADMIN_EMAILS` | Comma-separated admin emails allowed to upload/reload curriculum PDFs | *(dev open; prod fail-closed)* |

Install Python dependencies and start FastAPI:

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

### 3. Start the Frontend
In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173/** in your browser. The Vite dev server proxies `/api` requests directly to `http://127.0.0.1:8000`.

---

## Updating or Adding Curriculum PDFs

You can swap or expand the curriculum anytime without modifying code:

1. **Via Admin UI / API**: Sign in as an admin (`PYREX_ADMIN_EMAILS`) and upload a `.pdf` through the **Syllabus Source** drawer on `/dashboard`, or call `POST /api/admin/curriculum/upload-pdf`.
2. **Via CLI**: Place module PDFs into `backend/content/modules/` (and optionally original visual PDFs into `backend/content/source_pdfs/`) and run:
   ```bash
   python backend/curriculum_pdf.py sync
   ```
Existing user progress and lesson IDs are preserved across curriculum updates.

---

## Core API Endpoints

| Group | Endpoints |
|---|---|
| **Auth** | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` |
| **Curriculum & PDFs** | `GET /api/curriculum`, `GET /api/curriculum/source`, `GET /api/curriculum/modules/{id}`, `GET /api/curriculum/modules/{id}/study`, `GET /api/curriculum/modules/{id}/pdf`, `POST /api/admin/curriculum/upload-pdf`, `POST /api/admin/curriculum/reload` |
| **Dynamic Quizzes & Sandbox** | `POST /api/quiz/start`, `POST /api/quiz/submit`, `POST /api/lessons/run`, `POST /api/lessons/submit` |
| **Skill Assessment** | `POST /api/assessment/start`, `POST /api/assessment/submit` |
| **Profile & Evolution** | `GET /api/characters`, `POST /api/profile/character`, `POST /api/profile/cosmetics`, `GET /api/dashboard`, `GET /api/progression` |
| **Arena, Leaderboard & Guild** | `GET /api/events`, `GET /api/events/{id}`, `POST /api/events/{id}/submit`, `GET /api/leaderboard`, `GET /api/community`, `POST /api/community`, `POST /api/community/{id}/like` |

---

## Security Highlights

- **Hardened Python Sandbox**: AST allowlist + introspection/frame-walking blocks + secret-stripped subprocess environment + isolated helper globals + 8 KB bounded stdout + recursion, exponent, and concurrency caps.
- **Session Integrity & Anti-Cheat**: Server-side grading without leaking answer keys, atomic single-use session claiming (eliminating replay and double-XP race conditions), cross-user IDOR and cross-module session spoofing checks, and server-verified event timers.
- **Auth & Upload Guards**: `bcrypt` (12 rounds) with 72-byte UTF-8 enforcement, production fail-closed JWT & admin allowlist validation, bounded `25 MB` PDF reads with `%PDF-` magic-byte checks, per-IP sliding-window rate limiting, and HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`).

---

## Running Tests & Audits

### Backend API & Security Suite (`pytest`)
Uses an isolated temporary database (`pyrex_test_<id>`) that is dropped automatically on teardown:
```bash
backend/.venv/Scripts/pytest backend/test_api.py -v
```

### Frontend Build, Lint & Automated Div/WCAG/IDE Audit
```bash
npm --prefix frontend run build
npm --prefix frontend run lint
npm --prefix frontend run test:divs   # requires local Vite (:5173) & FastAPI (:8000) running
```
