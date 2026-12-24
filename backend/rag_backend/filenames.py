import unicodedata

MAX_STORED_FILENAME_LENGTH = 255
DEFAULT_STORED_FILENAME = "document.pdf"

# ECMAScript String.prototype.trim: WhiteSpace, LineTerminator, and U+FEFF.
_JS_TRIM_CODEPOINTS = {
    0x09,
    0x0A,
    0x0B,
    0x0C,
    0x0D,
    0x20,
    0xA0,
    0xFEFF,
    0x2028,
    0x2029,
}


def _is_js_trim_char(char: str) -> bool:
    return ord(char) in _JS_TRIM_CODEPOINTS or unicodedata.category(char) == "Zs"


def _js_trim(value: str) -> str:
    start = 0
    end = len(value)
    while start < end and _is_js_trim_char(value[start]):
        start += 1
    while end > start and _is_js_trim_char(value[end - 1]):
        end -= 1
    return value[start:end]


def sanitize_stored_filename(name: str) -> str:
    stripped = name.replace("/", "").replace("\\", "")
    stripped = "".join(
        char
        for char in stripped
        if not ("\u0000" <= char <= "\u001f" or "\u007f" <= char <= "\u009f")
    )
    capped = "".join(list(_js_trim(stripped))[:MAX_STORED_FILENAME_LENGTH])
    return capped or DEFAULT_STORED_FILENAME
