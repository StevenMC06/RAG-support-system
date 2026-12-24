import json
import logging
import math
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from rag_backend import db, embeddings, s3
from rag_backend.chunking import chunk_text
from rag_backend.pdf import PdfRuntimeError, extract_pdf_text

logger = logging.getLogger(__name__)


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "message": message}, status_code=status)


def _is_js_integer(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return float(value).is_integer()


def _reject_json_constant(value: str) -> None:
    raise ValueError(value)


def _extract_sync(raw_body: bytes) -> JSONResponse:
    try:
        body = json.loads(raw_body.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    except Exception:
        return _error("Invalid request body", 400)

    if body is None or not isinstance(body, (dict, list)):
        return _error("Invalid request body", 400)

    document_id = body.get("documentId") if isinstance(body, dict) else None
    if not _is_js_integer(document_id):
        return _error("Invalid document ID", 400)
    document_id = int(document_id)
    if document_id < -2147483648 or document_id > 2147483647:
        return _error("Unable to extract the document", 500)

    try:
        document = db.get_document(document_id)
    except Exception:
        logger.exception("Document lookup failed")
        return _error("Unable to extract the document", 500)

    if document is None:
        return _error("Document not found", 404)

    try:
        pdf_buffer = s3.download_pdf(document["storagePath"])
    except Exception:
        logger.exception("S3 download failed")
        return _error("Unable to download the document", 502)

    try:
        text = extract_pdf_text(pdf_buffer)
    except PdfRuntimeError:
        logger.exception("PDF extraction runtime is unavailable")
        return _error("Unable to extract the document", 500)
    except Exception:
        return _error("Unable to read text from the PDF", 422)

    try:
        chunks = chunk_text(text, target_tokens=500, max_tokens=600, overlap_tokens=75)
    except Exception:
        return _error("Unable to extract the document", 500)

    if not chunks:
        return _error("The PDF did not contain any text", 422)

    try:
        saved = db.replace_document_chunks(
            document_id,
            chunks,
            embeddings.create_embeddings_in_batches,
        )
    except Exception:
        logger.exception("Chunk save failed")
        return _error("Unable to extract the document", 500)

    if saved["kind"] == "busy":
        return _error("Document extraction already in progress", 409)
    if saved["kind"] == "embeddings_failed":
        logger.error("Embedding creation failed")
        return _error("Unable to create embeddings", 502)
    if saved["kind"] != "success":
        return _error("Unable to extract the document", 500)

    saved_embeddings = saved["embeddings"]
    return JSONResponse(
        {
            "success": True,
            "documentId": document_id,
            "chunkCount": len(chunks),
            "embeddingCount": len(saved_embeddings),
            "embeddingDimensions": len(saved_embeddings[0]) if saved_embeddings else 0,
            "updatedEmbeddings": saved["count"],
        }
    )


async def post_extract(request: Request) -> JSONResponse:
    return await run_in_threadpool(_extract_sync, await request.body())
