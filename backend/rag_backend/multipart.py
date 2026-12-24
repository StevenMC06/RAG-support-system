class InvalidMultipart(Exception):
    pass


def _boundary(content_type: str) -> str:
    for part in content_type.split(";"):
        item = part.strip()
        if item.lower().startswith("boundary="):
            value = item.split("=", 1)[1].strip()
            if value.startswith('"') and value.endswith('"') and len(value) >= 2:
                value = value[1:-1]
            if not value:
                raise InvalidMultipart
            return value
    raise InvalidMultipart


def decode_undici_filename(name: str) -> str:
    decoded = []
    index = 0
    while index < len(name):
        if name[index] == "%" and index + 2 < len(name):
            hex_value = name[index + 1 : index + 3]
            if hex_value.upper() in {"0A", "0D", "22"}:
                decoded.append(chr(int(hex_value, 16)))
                index += 3
                continue
        decoded.append(name[index])
        index += 1
    return "".join(decoded)


def _parse_content_disposition(header_value: str) -> dict[str, str]:
    params: dict[str, str] = {}
    pieces = header_value.split(";")
    for piece in pieces[1:]:
        if "=" not in piece:
            raise InvalidMultipart
        key, raw_value = piece.split("=", 1)
        if key != key.rstrip() or not raw_value or raw_value[0].isspace():
            raise InvalidMultipart
        key = key.strip().lower()
        raw_value = raw_value.strip()
        if key.endswith("*"):
            raise InvalidMultipart
        if not raw_value.startswith('"') or not raw_value.endswith('"') or len(raw_value) < 2:
            raise InvalidMultipart
        inner = raw_value[1:-1]
        if '\\"' in inner or '"' in inner or "\r" in inner or "\n" in inner:
            raise InvalidMultipart
        params[key] = inner
    return params


def document_filename_from_multipart(raw: bytes, content_type: str) -> str | None:
    boundary = _boundary(content_type)
    marker = f"--{boundary}".encode("ascii")
    if marker not in raw:
        raise InvalidMultipart

    filename = None
    found_document = False
    for part in raw.split(marker)[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        header_blob, separator, _body = part.partition(b"\r\n\r\n")
        if not separator:
            raise InvalidMultipart
        try:
            header_text = header_blob.decode("utf-8")
        except UnicodeDecodeError as error:
            raise InvalidMultipart from error
        if "\n" in header_text.replace("\r\n", "") or "\r" in header_text.replace("\r\n", ""):
            raise InvalidMultipart
        headers = {}
        for line in header_text.split("\r\n"):
            if not line:
                continue
            if ":" not in line:
                raise InvalidMultipart
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()
        disposition = headers.get("content-disposition")
        if not disposition:
            continue
        params = _parse_content_disposition(disposition)
        if params.get("name") != "document":
            continue
        found_document = True
        if "filename" in params:
            filename = decode_undici_filename(params["filename"])
    if not found_document:
        return None
    return filename
