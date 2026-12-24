from unittest.mock import MagicMock, patch

import pytest

from rag_backend import s3


@pytest.mark.parametrize(
    ("key", "secret"),
    [("", ""), ("key", ""), ("", "secret")],
)
def test_uses_default_chain_when_either_key_is_missing(
    monkeypatch: pytest.MonkeyPatch, key: str, secret: str
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", key)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", secret)
    monkeypatch.setenv("AWS_REGION", "us-east-1")

    kwargs = s3.client_kwargs()

    assert "aws_access_key_id" not in kwargs
    assert "aws_secret_access_key" not in kwargs
    assert kwargs["region_name"] == "us-east-1"


def test_uses_explicit_credentials_when_both_keys_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")

    kwargs = s3.client_kwargs()

    assert kwargs["aws_access_key_id"] == "key"
    assert kwargs["aws_secret_access_key"] == "secret"


def test_upload_pdf_writes_uuid_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_BUCKET_NAME", "bucket")
    client = MagicMock()

    with patch("rag_backend.s3.s3_client", return_value=client):
        key = s3.upload_pdf(b"pdf", "application/pdf")

    assert key.endswith(".pdf")
    assert "/" not in key
    client.put_object.assert_called_once()
    put_kwargs = client.put_object.call_args.kwargs
    assert put_kwargs["Bucket"] == "bucket"
    assert put_kwargs["Key"] == key
    assert put_kwargs["Body"] == b"pdf"
    assert put_kwargs["ContentType"] == "application/pdf"
