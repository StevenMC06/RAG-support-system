import errno
import json
import re
import socket
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

import openai
import psycopg
from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool

T = TypeVar("T")

CONNECTION_CODES = {
    "ECONNREFUSED", "ECONNRESET", "ENOTFOUND", "ETIMEDOUT", "EHOSTUNREACH",
    "08000", "08001", "08003", "08006", "28P01", "3D000",
}
SAFE_ERROR_CODES = CONNECTION_CODES | {
    "42P01", "42703", "42883", "57014",
    "invalid_api_key", "insufficient_quota", "rate_limit_exceeded", "model_not_found",
}
REQUEST_ID_PATTERN = re.compile(r"req_[A-Za-z0-9_-]{1,100}")
MAX_SAFE_INTEGER = 2**53 - 1


@dataclass(frozen=True)
class TraceContext:
    request_id: str
    call_id: str


def _error_codes(error: BaseException) -> list[Any]:
    codes = [getattr(error, "code", None), getattr(error, "sqlstate", None)]
    if isinstance(error, socket.gaierror):
        codes.append("ENOTFOUND")
    elif isinstance(error, OSError):
        codes.append(errno.errorcode.get(error.errno))
    return codes


def _failure_metadata(error: BaseException, operation: dict[str, str]) -> dict[str, Any]:
    try:
        is_model = operation["kind"] == "model"
        is_database = operation["name"] == "retrieval.database"
        metadata: dict[str, Any] = {}
        connection = False
        timeout = False
        candidate: BaseException | None = error
        for _ in range(12):
            if candidate is None:
                break
            for code in _error_codes(candidate):
                if isinstance(code, str) and code in SAFE_ERROR_CODES:
                    metadata["errorCode"] = code
                    connection = connection or code in CONNECTION_CODES
                    timeout = timeout or code == "ETIMEDOUT"
            if isinstance(candidate, psycopg.OperationalError) and candidate.sqlstate is None:
                connection = True
            timeout = timeout or isinstance(candidate, openai.APITimeoutError)
            if is_model:
                status = getattr(candidate, "status_code", None)
                if type(status) is int and 400 <= status <= 599:
                    metadata.setdefault("providerStatus", status)
                request_id = getattr(candidate, "request_id", None)
                if isinstance(request_id, str) and REQUEST_ID_PATTERN.fullmatch(request_id):
                    metadata.setdefault("providerRequestId", request_id)
            candidate = candidate.__cause__
        status = metadata.get("providerStatus")
        if is_database:
            category = "database_connection" if connection else "database_query"
        elif timeout:
            category = "timeout"
        elif status in (401, 403):
            category = "provider_authentication"
        elif status == 429:
            category = "provider_rate_limit"
        elif status is not None:
            category = "provider_error"
        else:
            category = "network" if connection else "unknown"
        return {"errorCategory": category, **metadata}
    except Exception:
        return {"errorCategory": "unknown"}


def _utc_timestamp() -> str:
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Span:
    def __init__(self, parent: TraceContext | None, operation: dict[str, str]):
        self.context = TraceContext(
            request_id=parent.request_id if parent else str(uuid.uuid4()),
            call_id=str(uuid.uuid4()),
        )
        self._parent_id = parent.call_id if parent else None
        self._operation = dict(operation)
        self._started_at = _utc_timestamp()
        self._start = time.perf_counter()
        self._first_text_ms: float | None = None
        self._details: dict[str, Any] = {}
        self._finished = False

    def _elapsed_ms(self) -> float:
        return (time.perf_counter() - self._start) * 1000

    def update(self, metadata: dict[str, Any]) -> None:
        if self._finished:
            return
        for key in ("providerRequestId", "providerResponseId"):
            value = metadata.get(key)
            if isinstance(value, str) and 0 < len(value) <= 256:
                self._details[key] = value
        for key in ("inputTokens", "outputTokens", "cachedInputTokens"):
            value = metadata.get(key)
            if type(value) is int and 0 <= value <= MAX_SAFE_INTEGER:
                self._details[key] = value
        status = metadata.get("httpStatus")
        if type(status) is int and 100 <= status <= 599:
            self._details["httpStatus"] = status

    def mark_first_text(self) -> None:
        if not self._finished and self._first_text_ms is None:
            self._first_text_ms = self._elapsed_ms()

    def finish(
        self,
        outcome: str,
        http_status: int | None = None,
        error: BaseException | None = None,
    ) -> None:
        if self._finished:
            return
        self.update({"httpStatus": http_status})
        self._finished = True
        try:
            event = {
                **self._operation,
                "event": "operation.completed",
                "requestId": self.context.request_id,
                "callId": self.context.call_id,
                "parentId": self._parent_id,
                "startedAt": self._started_at,
                "endedAt": _utc_timestamp(),
                "durationMs": self._elapsed_ms(),
                "firstTextMs": self._first_text_ms,
                "outcome": outcome,
                **self._details,
            }
            if outcome == "failure" and error is not None:
                event.update(_failure_metadata(error, self._operation))
            event = {key: value for key, value in event.items() if value is not None}
            sys.stdout.write(json.dumps(event, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def start_operation(parent: TraceContext | None, operation: dict[str, str]) -> Span:
    return Span(parent, operation)


def time_operation(
    parent: TraceContext | None,
    operation: dict[str, str],
    run: Callable[[TraceContext], T],
    metadata: Callable[[T], dict[str, Any]] | None = None,
) -> T:
    span = start_operation(parent, operation)
    try:
        result = run(span.context)
    except Exception as error:
        span.finish("failure", error=error)
        raise
    if metadata is not None:
        try:
            span.update(metadata(result))
        except Exception:
            pass
    span.finish("success")
    return result


async def time_request(
    name: str,
    request: Request,
    handler: Callable[[bytes, TraceContext], Response],
    refusal: Response | None = None,
) -> Response:
    span = start_operation(None, {"kind": "request", "name": name})
    try:
        response = refusal or await run_in_threadpool(handler, await request.body(), span.context)
    except Exception as error:
        span.finish("failure", error=error)
        raise
    response.headers["X-Request-ID"] = span.context.request_id
    outcome = "failure" if response.status_code >= 400 else "success"
    span.finish(outcome, http_status=response.status_code)
    return response
