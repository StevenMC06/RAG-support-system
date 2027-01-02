import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from rag_backend import db
from rag_backend.extract import ExtractError, extract_document
from rag_backend.origin import is_same_origin
from rag_backend.search import MAX_QUESTION_LENGTH, SearchError, search_passages
from rag_backend.upload import (
    DOCUMENT_LIST_LIMIT,
    MAX_FILE_SIZE,
    UploadError,
    load_documents,
    receive_upload,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin")
templates = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")

STATUS_TONES = {"processed": "success", "uploaded": "pending"}


def format_file_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    kilobytes = size / 1024
    if round(kilobytes, 1) < 1024:
        return f"{kilobytes:.1f} KB"
    return f"{kilobytes / 1024:.1f} MB"


def _document_view(document: dict[str, Any]) -> dict[str, Any]:
    uploaded_at = datetime.fromisoformat(document["uploadedAt"])
    return {
        "id": document["id"],
        "filename": document["filename"],
        "status": document["status"],
        "tone": STATUS_TONES.get(document["status"], "neutral"),
        "size": format_file_size(document["fileSize"]),
        "uploaded_at": document["uploadedAt"],
        "uploaded_label": f"{uploaded_at:%Y-%m-%d %H:%M}",
    }


@router.get("")
def admin_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "admin/index.html",
        {"max_file_size": MAX_FILE_SIZE, "max_question_length": MAX_QUESTION_LENGTH},
    )


@router.get("/documents")
def documents_fragment(request: Request) -> HTMLResponse:
    headers = {"Cache-Control": "no-store"}
    try:
        documents = [_document_view(document) for document in load_documents()]
    except Exception:
        logger.exception("Admin document list failed")
        return templates.TemplateResponse(
            request, "admin/_error.html", status_code=500, headers=headers
        )
    return templates.TemplateResponse(
        request,
        "admin/_documents.html",
        {"documents": documents, "limit": DOCUMENT_LIST_LIMIT},
        headers=headers,
    )


def _result(
    request: Request, message: str, status: int = 200, trigger: str | None = None
) -> HTMLResponse:
    headers = {"Cache-Control": "no-store", "X-Admin-Fragment": "result"}
    if trigger:
        headers["HX-Trigger"] = trigger
    return templates.TemplateResponse(
        request,
        "admin/_result.html",
        {"message": message, "failed": status >= 400},
        status_code=status,
        headers=headers,
    )


@router.post("/documents")
async def upload_document(request: Request) -> HTMLResponse:
    if not is_same_origin(request):
        return _result(request, "Upload from the admin page on this computer.", 403)
    try:
        document = await receive_upload(request)
    except UploadError as error:
        return _result(request, f"{error.message}.", error.status)
    return _result(
        request, f"Uploaded {document['filename']}", trigger="documents-changed"
    )


@router.post("/documents/{document_id}/extract")
def start_extraction(request: Request, document_id: int) -> HTMLResponse:
    if not is_same_origin(request):
        return _result(
            request, "Start extraction from the admin page on this computer.", 403
        )
    try:
        extracted = extract_document(document_id)
    except ExtractError as error:
        return _result(request, f"{error.message}.", error.status)
    count = extracted["chunkCount"]
    return _result(
        request,
        f"Extracted text into {count} chunk{'' if count == 1 else 's'}.",
        trigger="documents-changed",
    )


def _passage_view(chunk: dict[str, Any], filenames: dict[int, str]) -> dict[str, Any]:
    distance = chunk["distance"]
    return {
        "filename": filenames.get(chunk["documentId"], "Unknown document"),
        "document_id": chunk["documentId"],
        "chunk_index": chunk["chunkIndex"],
        "distance": "unknown" if distance is None else f"{distance:.4f}",
        "content": chunk["content"],
    }


def _search_fragment(request: Request, question: Any) -> HTMLResponse:
    try:
        found = search_passages(question)
    except SearchError as error:
        return _result(request, f"{error.message}.", error.status)

    chunks = found["results"]
    try:
        filenames = (
            db.document_filenames([chunk["documentId"] for chunk in chunks]) if chunks else {}
        )
    except Exception:
        logger.exception("Filename lookup failed")
        return _result(request, "Search failed.", 500)
    return templates.TemplateResponse(
        request,
        "admin/_passages.html",
        {
            "question": found["question"],
            "passages": [_passage_view(chunk, filenames) for chunk in chunks],
        },
        headers={"Cache-Control": "no-store", "X-Admin-Fragment": "passages"},
    )


@router.post("/search")
async def search(request: Request) -> HTMLResponse:
    if not is_same_origin(request):
        return _result(request, "Search from the admin page on this computer.", 403)
    question = (await request.form()).get("question")
    return await run_in_threadpool(_search_fragment, request, question)
