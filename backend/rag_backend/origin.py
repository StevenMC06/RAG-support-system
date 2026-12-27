from urllib.parse import urlsplit

from fastapi import Request

CROSS_SITE_MESSAGE = "Cross-site requests are not allowed"
LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}


def is_same_origin(request: Request) -> bool:
    host = request.headers.get("host", "")
    try:
        hostname = urlsplit(f"//{host}").hostname
    except ValueError:
        return False
    return (
        hostname in LOCAL_HOSTNAMES
        and request.headers.get("origin") == f"{request.url.scheme}://{host}"
    )


def is_foreign_origin(request: Request) -> bool:
    return "origin" in request.headers and not is_same_origin(request)
