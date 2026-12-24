import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from rag_backend import db

logger = logging.getLogger(__name__)

app = FastAPI(title="RAG support backend")


@app.get("/api/health")
def health() -> JSONResponse:
    try:
        if not db.pgvector_installed():
            return JSONResponse({"ok": False}, status_code=503)
        return JSONResponse({"ok": True})
    except Exception:
        logger.exception("Health check failed")
        return JSONResponse({"ok": False}, status_code=503)
