import json as json_module
import os
from typing import Any

import httpx
from openai import DefaultHttpxClient, OpenAI


class _EscapedJsonClient(DefaultHttpxClient):
    def build_request(self, method, url, *, json: Any = None, **kwargs) -> httpx.Request:
        if json is not None:
            kwargs["content"] = json_module.dumps(json, separators=(",", ":"))
        return super().build_request(method, url, **kwargs)


def openai_client(timeout: float | None = None) -> OpenAI:
    kwargs: dict[str, Any] = {
        "api_key": os.environ.get("OPENAI_API_KEY"),
        "http_client": _EscapedJsonClient(),
    }
    if timeout is not None:
        kwargs["timeout"] = timeout
    return OpenAI(**kwargs)
