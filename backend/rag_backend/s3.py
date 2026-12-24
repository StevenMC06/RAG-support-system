import os
import uuid
from typing import Any

import boto3


def client_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {"region_name": os.environ.get("AWS_REGION")}
    access_key_id = os.environ.get("AWS_ACCESS_KEY_ID")
    secret_access_key = os.environ.get("AWS_SECRET_ACCESS_KEY")
    if access_key_id and secret_access_key:
        kwargs["aws_access_key_id"] = access_key_id
        kwargs["aws_secret_access_key"] = secret_access_key
    return kwargs


def s3_client():
    return boto3.client("s3", **client_kwargs())


def download_pdf(key: str) -> bytes:
    response = s3_client().get_object(
        Bucket=os.environ["AWS_BUCKET_NAME"],
        Key=key,
    )
    body = response.get("Body")
    if body is None:
        raise RuntimeError("S3 object has no body")
    return body.read()


def upload_pdf(body: bytes, content_type: str) -> str:
    key = f"{uuid.uuid4()}.pdf"
    s3_client().put_object(
        Bucket=os.environ["AWS_BUCKET_NAME"],
        Key=key,
        Body=body,
        ContentType=content_type,
    )
    return key
