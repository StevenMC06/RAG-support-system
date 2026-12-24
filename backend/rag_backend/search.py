import json
import logging
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from rag_backend.filenames import _js_trim
from rag_backend.retrieval import retrieve_chunks

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 2000


def _js_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _reject_json_constant(value: str) -> None:
    raise ValueError(value)


def _strip_node_boms(raw: bytes) -> str:
    text = raw.decode("utf-8")
    stripped = 0
    while text.startswith("\ufeff") and stripped < 2:
        text = text[1:]
        stripped += 1
    return text


def _response(payload: dict, status: int, request_id: str) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers={"X-Request-ID": request_id})


def _search_sync(raw_body: bytes, request_id: str) -> JSONResponse:
    try:
        body = json.loads(_strip_node_boms(raw_body), parse_constant=_reject_json_constant)
    except Exception:
        return _response(
            {"success": False, "message": "Invalid request body"},
            400,
            request_id,
        )

    try:
        question = body.get("question") if isinstance(body, dict) else None
        if (
            not isinstance(question, str)
            or not _js_trim(question)
            or _js_length(question) > MAX_QUESTION_LENGTH
        ):
            return _response(
                {"success": False, "message": "Invalid question"},
                400,
                request_id,
            )

        trimmed = _js_trim(question)
        results = retrieve_chunks(trimmed, 5)
        return _response(
            {"success": True, "question": trimmed, "results": results},
            200,
            request_id,
        )
    except Exception:
        logger.exception("Search failed")
        return _response(
            {"success": False, "message": "Search failed"},
            500,
            request_id,
        )


async def post_search(request: Request) -> JSONResponse:
    request_id = str(uuid.uuid4())
    return await run_in_threadpool(_search_sync, await request.body(), request_id)
