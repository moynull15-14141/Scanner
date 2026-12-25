# SCANER Application (PH-04.01 Core Foundation)

Local-first modular monolith: React + TypeScript + Vite frontend,
Python + FastAPI backend, SQLAlchemy + Alembic + SQLite (SQLCipher when a
database key is configured). Master PRD traceability:
`docs/traceability-register.md`. PH-04.01 is foundation only — planned
modules are labelled in the UI and are not functional yet.

## Startup (synthetic development)

```bash
# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
export SCANER_DATA_DIR=../data
export SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1   # synthetic dev only, never production
.venv/bin/alembic upgrade head
.venv/bin/uvicorn scaner.main:app --app-dir src --host 127.0.0.1 --port 8765

# Frontend (separate terminal, dev mode with API proxy)
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173

# Or build the frontend and let the backend serve it:
npm run build      # then open http://127.0.0.1:8765
```

First run shows administrator setup. There are no default credentials.

## Encrypted mode (SQLCipher)

```bash
export SCANER_DB_KEY='<key from key provider>'   # never commit this
unset SCANER_ALLOW_PLAINTEXT_SYNTHETIC
.venv/bin/alembic upgrade head
.venv/bin/uvicorn scaner.main:app --app-dir src --host 127.0.0.1 --port 8765
```

Production mode (`SCANER_ENV=production`) refuses to start without
`SCANER_DB_KEY`. Plaintext mode exists only for explicitly synthetic
development. SQLCipher is verified on Linux via the `sqlcipher3` wheel
(cipher 4.22.0); Windows packaging compatibility and the OS key-store
provider remain packaging-phase work.

## Checks

```bash
cd backend && .venv/bin/python -m pytest -q && .venv/bin/ruff check src tests
cd frontend && npm run build   # includes TypeScript typecheck
```
