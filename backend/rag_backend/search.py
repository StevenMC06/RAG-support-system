import logging
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from rag_backend.filenames import _js_trim
from rag_backend.http_json import Utf8JSONResponse, js_length, parse_json_body
from rag_backend.origin import CROSS_SITE_MESSAGE, is_foreign_origin
from rag_backend.retrieval import retrieve_chunks
from rag_backend.telemetry import TraceContext, time_request

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 2000


class SearchError(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def search_passages(question: Any, trace: TraceContext | None = None) -> dict[str, Any]:
    if (
        not isinstance(question, str)
        or not _js_trim(question)
        or js_length(question) > MAX_QUESTION_LENGTH
    ):
        raise SearchError("Invalid question", 400)

    trimmed = _js_trim(question)
    try:
        results = retrieve_chunks(trimmed, 5, trace)
    except Exception:
        logger.exception("Search failed")
        raise SearchError("Search failed", 500)
    return {"question": trimmed, "results": results}


def _search_sync(raw_body: bytes, trace: TraceContext) -> JSONResponse:
    try:
        body = parse_json_body(raw_body)
    except Exception:
        return Utf8JSONResponse(
            {"success": False, "message": "Invalid request body"}, status_code=400
        )

    question = body.get("question") if isinstance(body, dict) else None
    try:
        found = search_passages(question, trace)
    except SearchError as error:
        return Utf8JSONResponse(
            {"success": False, "message": error.message}, status_code=error.status
        )
    return Utf8JSONResponse({"success": True, **found})


async def post_search(request: Request) -> JSONResponse:
    refusal = None
    if is_foreign_origin(request):
        refusal = Utf8JSONResponse(
            {"success": False, "message": CROSS_SITE_MESSAGE}, status_code=403
        )
    return await time_request("POST /api/search", request, _search_sync, refusal)
