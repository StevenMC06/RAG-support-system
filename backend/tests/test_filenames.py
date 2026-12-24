from rag_backend.filenames import sanitize_stored_filename


def test_strips_path_separators_and_control_characters() -> None:
    assert (
        sanitize_stored_filename("..\\..\\sec\u0000ret/guide.pdf")
        == "....secretguide.pdf"
    )


def test_caps_long_filename_at_255_code_points() -> None:
    long_name = f"{'a' * 300}.pdf"
    assert sanitize_stored_filename(long_name) == long_name[:255]


def test_replaces_empty_filename() -> None:
    assert sanitize_stored_filename("/// \u0000\u007f ") == "document.pdf"


def test_trims_leading_and_trailing_byte_order_mark() -> None:
    assert sanitize_stored_filename("\ufeffguide.pdf") == "guide.pdf"
    assert sanitize_stored_filename("guide.pdf\ufeff") == "guide.pdf"
    assert sanitize_stored_filename("\ufeffguide.pdf\ufeff") == "guide.pdf"
    assert sanitize_stored_filename("\ufeff") == "document.pdf"
