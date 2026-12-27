import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from rag_backend import db, s3
from rag_backend.filenames import sanitize_stored_filename
from rag_backend.multipart import InvalidMultipart, document_filename_from_multipart
from rag_backend.origin import is_same_origin

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 10 * 1024 * 1024
DOCUMENT_LIST_LIMIT = 100


class UploadError(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "error": message}, status_code=status)


def load_documents() -> list[dict[str, Any]]:
    return [serialize_document(row) for row in db.list_documents(DOCUMENT_LIST_LIMIT)]


def get_upload() -> JSONResponse:
    try:
        return JSONResponse({"success": True, "documents": load_documents()})
    except Exception:
        logger.exception("Document list failed")
        return _error("Unable to list documents", 500)


def serialize_document(row: dict[str, Any]) -> dict[str, Any]:
    document = dict(row)
    uploaded_at = document.get("uploadedAt")
    if isinstance(uploaded_at, datetime):
        if uploaded_at.tzinfo is None:
            uploaded_at = uploaded_at.replace(tzinfo=timezone.utc)
        document["uploadedAt"] = (
            uploaded_at.astimezone(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
    return document


def _is_form_content_type(request: Request) -> bool:
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return media_type in {"multipart/form-data", "application/x-www-form-urlencoded"}


async def receive_upload(request: Request) -> dict[str, Any]:
    if not _is_form_content_type(request):
        raise UploadError("Invalid request body", 400)

    raw_filename = None
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type == "multipart/form-data":
        try:
            raw_filename = document_filename_from_multipart(
                await request.body(),
                request.headers.get("content-type", ""),
            )
        except InvalidMultipart:
            raise UploadError("Invalid request body", 400)

    try:
        form = await request.form()
    except Exception:
        raise UploadError("Invalid request body", 400)

    uploaded = next(iter(form.getlist("document")), None)
    if not isinstance(uploaded, UploadFile):
        raise UploadError("No valid file uploaded", 400)

    if uploaded.content_type != "application/pdf":
        raise UploadError("Only PDF files are allowed", 400)

    body = await uploaded.read()
    if len(body) > MAX_FILE_SIZE:
        raise UploadError("Exceeds max size", 400)

    try:
        s3_key, document = await run_in_threadpool(
            _store_upload,
            body,
            uploaded.content_type,
            raw_filename if raw_filename is not None else (uploaded.filename or ""),
        )
        return serialize_document(document)
    except Exception as error:
        logger.exception("Upload failed")
        raise UploadError("Unable to store the uploaded file", 500) from error


async def post_upload(request: Request) -> JSONResponse:
    if "origin" in request.headers and not is_same_origin(request):
        return _error("Cross-site uploads are not allowed", 403)
    try:
        document = await receive_upload(request)
    except UploadError as error:
        return _error(error.message, error.status)
    return JSONResponse({"success": True, "document": document})


def _store_upload(body: bytes, content_type: str, filename: str):
    s3_key = s3.upload_pdf(body, content_type)
    document = db.create_document(
        filename=sanitize_stored_filename(filename),
        storage_path=s3_key,
        file_type=content_type,
        file_size=len(body),
    )
    return s3_key, document
