from urllib.parse import unquote_to_bytes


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


def _decode_filename_star(value: str) -> str:
    charset, separator, rest = value.partition("'")
    if not separator or charset.lower() != "utf-8":
        raise InvalidMultipart
    _language, separator, encoded = rest.partition("'")
    if not separator:
        raise InvalidMultipart
    index = 0
    while index < len(encoded):
        if encoded[index] == "%":
            hex_value = encoded[index + 1 : index + 3]
            if len(hex_value) != 2 or any(char not in "0123456789abcdefABCDEF" for char in hex_value):
                raise InvalidMultipart
            index += 3
            continue
        index += 1
    return unquote_to_bytes(encoded).decode("utf-8", errors="replace")


def _parse_content_disposition(header_value: str) -> dict[str, str]:
    params: dict[str, str] = {}
    index = 0
    length = len(header_value)
    while index < length and header_value[index] != ";":
        index += 1
    while index < length:
        if header_value[index] == ";":
            index += 1
        while index < length and header_value[index] in " \t":
            index += 1
        if index >= length:
            break
        key_start = index
        while index < length and header_value[index] not in "=;":
            index += 1
        if index >= length or header_value[index] != "=":
            raise InvalidMultipart
        key = header_value[key_start:index]
        if not key or key[-1] in " \t":
            raise InvalidMultipart
        index += 1
        while index < length and header_value[index] in " \t":
            index += 1
        if index < length and header_value[index] == '"':
            index += 1
            value_start = index
            while index < length and header_value[index] != '"':
                if header_value[index] in "\r\n":
                    raise InvalidMultipart
                index += 1
            if index >= length:
                raise InvalidMultipart
            value = header_value[value_start:index]
            if "\\\"" in value or '"' in value:
                raise InvalidMultipart
            index += 1
        else:
            value_start = index
            while index < length and header_value[index] not in "; \t":
                if header_value[index] in "\r\n\"":
                    raise InvalidMultipart
                index += 1
            value = header_value[value_start:index]
        params[key.strip().lower()] = value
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
        header_text = header_blob.decode("utf-8", errors="replace")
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
        if found_document or params.get("name") != "document":
            continue
        found_document = True
        if "filename*" in params:
            filename = _decode_filename_star(params["filename*"])
        elif "filename" in params:
            filename = decode_undici_filename(params["filename"])
    if not found_document:
        return None
    return filename
