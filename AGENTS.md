# RAG support system

Python (FastAPI) backend in `backend/`. Node is used only for `pdf-parse`, the Prisma CLI, and ESLint.

Install:

```bash
npm ci
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

Run: see [README.md](README.md#run-locally).

Test:

```bash
npm run lint
cd backend && .venv/bin/pytest
cd backend && .venv/bin/pytest browser_tests
```

- Change the database schema only through Prisma migrations in `prisma/`.
- Follow the phase workflow in [ROADMAP.md](ROADMAP.md).
