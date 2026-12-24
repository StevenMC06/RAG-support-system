import logging
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from rag_backend import db, s3
from rag_backend.chunking import chunk_text
from rag_backend.pdf import extract_pdf_text

logger = logging.getLogger(__name__)


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "message": message}, status_code=status)


def _is_js_integer(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return float(value).is_integer()


async def post_extract(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        return _error("Invalid request body", 400)

    if not isinstance(body, dict):
        return _error("Invalid request body", 400)

    document_id = body.get("documentId")
    if not _is_js_integer(document_id):
        return _error("Invalid document ID", 400)
    document_id = int(document_id)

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
    except Exception:
        return _error("Unable to read text from the PDF", 422)

    try:
        chunks = chunk_text(text, target_tokens=500, max_tokens=600, overlap_tokens=75)
    except Exception:
        return _error("Unable to extract the document", 500)

    if not chunks:
        return _error("The PDF did not contain any text", 422)

    return JSONResponse(
        {
            "success": False,
            "message": "Unable to extract the document",
        },
        status_code=500,
    )
