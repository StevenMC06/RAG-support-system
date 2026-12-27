import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from rag_backend import admin, db
from rag_backend.chat import post_chat
from rag_backend.extract import post_extract
from rag_backend.search import post_search
from rag_backend.upload import get_upload, post_upload

logger = logging.getLogger(__name__)

app = FastAPI(
    title="RAG support backend",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.include_router(admin.router)
app.mount(
    "/admin/static",
    StaticFiles(directory=Path(__file__).resolve().parent / "static"),
    name="admin_static",
)


@app.get("/api/health")
def health() -> JSONResponse:
    try:
        if not db.pgvector_installed():
            return JSONResponse({"ok": False}, status_code=503)
        return JSONResponse({"ok": True})
    except Exception:
        logger.exception("Health check failed")
        return JSONResponse({"ok": False}, status_code=503)


@app.post("/api/upload")
async def upload(request: Request) -> JSONResponse:
    return await post_upload(request)


@app.get("/api/upload")
def list_uploaded_documents() -> JSONResponse:
    return get_upload()


@app.post("/api/extract")
async def extract(request: Request) -> JSONResponse:
    return await post_extract(request)


@app.post("/api/search")
async def search(request: Request) -> JSONResponse:
    return await post_search(request)


@app.post("/api/chat")
async def chat(request: Request):
    return await post_chat(request)
