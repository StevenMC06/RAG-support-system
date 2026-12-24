MAX_STORED_FILENAME_LENGTH = 255
DEFAULT_STORED_FILENAME = "document.pdf"


def sanitize_stored_filename(name: str) -> str:
    stripped = (
        name.replace("/", "")
        .replace("\\", "")
    )
    stripped = "".join(
        char
        for char in stripped
        if not ("\u0000" <= char <= "\u001f" or "\u007f" <= char <= "\u009f")
    ).strip()
    capped = "".join(list(stripped)[:MAX_STORED_FILENAME_LENGTH])
    return capped or DEFAULT_STORED_FILENAME
