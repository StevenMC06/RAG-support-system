import json
from typing import Any

from fastapi.responses import JSONResponse


def js_length(value: str) -> int:
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def _reject_json_constant(value: str) -> None:
    raise ValueError(value)


def parse_json_body(raw: bytes) -> Any:
    text = raw.decode("utf-8", errors="replace")
    stripped = 0
    while text.startswith("\ufeff") and stripped < 2:
        text = text[1:]
        stripped += 1
    return json.loads(text, parse_constant=_reject_json_constant)


def json_bytes(content: Any) -> bytes:
    text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    return text.encode("utf-8", "backslashreplace")


class Utf8JSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return json_bytes(content)
