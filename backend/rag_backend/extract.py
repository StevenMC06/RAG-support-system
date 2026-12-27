import logging
import math
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from rag_backend import db, embeddings, s3
from rag_backend.chunking import chunk_text
from rag_backend.http_json import parse_json_body
from rag_backend.origin import CROSS_SITE_MESSAGE, is_foreign_origin
from rag_backend.pdf import PdfRuntimeError, extract_pdf_text

logger = logging.getLogger(__name__)


class ExtractError(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "message": message}, status_code=status)


def _is_js_integer(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return float(value).is_integer()


def extract_document(document_id: int) -> dict[str, Any]:
    if document_id < -2147483648 or document_id > 2147483647:
        raise ExtractError("Unable to extract the document", 500)

    try:
        document = db.get_document(document_id)
    except Exception:
        logger.exception("Document lookup failed")
        raise ExtractError("Unable to extract the document", 500)

    if document is None:
        raise ExtractError("Document not found", 404)

    try:
        pdf_buffer = s3.download_pdf(document["storagePath"])
    except Exception:
        logger.exception("S3 download failed")
        raise ExtractError("Unable to download the document", 502)

    try:
        text = extract_pdf_text(pdf_buffer)
    except PdfRuntimeError:
        logger.exception("PDF extraction runtime is unavailable")
        raise ExtractError("Unable to extract the document", 500)
    except Exception:
        raise ExtractError("Unable to read text from the PDF", 422)

    try:
        chunks = chunk_text(text, target_tokens=500, max_tokens=600, overlap_tokens=75)
    except Exception:
        raise ExtractError("Unable to extract the document", 500)

    if not chunks:
        raise ExtractError("The PDF did not contain any text", 422)

    try:
        saved = db.replace_document_chunks(
            document_id,
            chunks,
            embeddings.create_embeddings_in_batches,
        )
    except Exception:
        logger.exception("Chunk save failed")
        raise ExtractError("Unable to extract the document", 500)

    if saved["kind"] == "busy":
        raise ExtractError("Document extraction already in progress", 409)
    if saved["kind"] == "embeddings_failed":
        logger.error("Embedding creation failed: %s", saved.get("error"))
        raise ExtractError("Unable to create embeddings", 502)
    if saved["kind"] != "success":
        raise ExtractError("Unable to extract the document", 500)

    saved_embeddings = saved["embeddings"]
    return {
        "documentId": document_id,
        "chunkCount": len(chunks),
        "embeddingCount": len(saved_embeddings),
        "embeddingDimensions": len(saved_embeddings[0]) if saved_embeddings else 0,
        "updatedEmbeddings": saved["count"],
    }


def _extract_sync(raw_body: bytes) -> JSONResponse:
    try:
        body = parse_json_body(raw_body)
    except Exception:
        return _error("Invalid request body", 400)

    if body is None or not isinstance(body, (dict, list)):
        return _error("Invalid request body", 400)

    document_id = body.get("documentId") if isinstance(body, dict) else None
    if not _is_js_integer(document_id):
        return _error("Invalid document ID", 400)

    try:
        result = extract_document(int(document_id))
    except ExtractError as error:
        return _error(error.message, error.status)
    return JSONResponse({"success": True, **result})


async def post_extract(request: Request) -> JSONResponse:
    if is_foreign_origin(request):
        return _error(CROSS_SITE_MESSAGE, 403)
    return await run_in_threadpool(_extract_sync, await request.body())
