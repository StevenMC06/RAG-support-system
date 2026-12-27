import logging

from fastapi import Request
from fastapi.responses import JSONResponse

from rag_backend.filenames import _js_trim
from rag_backend.http_json import Utf8JSONResponse, js_length, parse_json_body
from rag_backend.origin import CROSS_SITE_MESSAGE, is_foreign_origin
from rag_backend.retrieval import retrieve_chunks
from rag_backend.telemetry import TraceContext, time_request

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 2000


def _search_sync(raw_body: bytes, trace: TraceContext) -> JSONResponse:
    try:
        body = parse_json_body(raw_body)
    except Exception:
        return Utf8JSONResponse(
            {"success": False, "message": "Invalid request body"}, status_code=400
        )

    try:
        question = body.get("question") if isinstance(body, dict) else None
        if (
            not isinstance(question, str)
            or not _js_trim(question)
            or js_length(question) > MAX_QUESTION_LENGTH
        ):
            return Utf8JSONResponse(
                {"success": False, "message": "Invalid question"}, status_code=400
            )

        trimmed = _js_trim(question)
        results = retrieve_chunks(trimmed, 5, trace)
        return Utf8JSONResponse({"success": True, "question": trimmed, "results": results})
    except Exception:
        logger.exception("Search failed")
        return Utf8JSONResponse(
            {"success": False, "message": "Search failed"}, status_code=500
        )


async def post_search(request: Request) -> JSONResponse:
    refusal = None
    if is_foreign_origin(request):
        refusal = Utf8JSONResponse(
            {"success": False, "message": CROSS_SITE_MESSAGE}, status_code=403
        )
    return await time_request("POST /api/search", request, _search_sync, refusal)
