from urllib.parse import urlsplit

from fastapi import Request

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
