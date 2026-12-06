from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol
from urllib.parse import urlsplit

import boto3
from botocore.config import Config

from app.core.config import Settings
from app.domain.document_extract import MAX_BYTES


class Store(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def put(self, key: str, data: bytes):
        target = self.root / key
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)

    def get(self, key: str):
        with (self.root / key).open("rb") as stream:
            return stream.read(MAX_BYTES + 1)

    def delete(self, key: str):
        (self.root / key).unlink(missing_ok=True)


class S3Store:
    def __init__(self, client, bucket: str):
        self.client = client
        self.bucket = bucket

    def put(self, key: str, data: bytes):
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/octet-stream",
        )

    def get(self, key: str):
        result = self.client.get_object(Bucket=self.bucket, Key=key)
        with result["Body"] as stream:
            return stream.read(MAX_BYTES + 1)

    def delete(self, key: str):
        self.client.delete_object(Bucket=self.bucket, Key=key)


@lru_cache(maxsize=4)
def s3_store(bucket, endpoint, region):
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        config=Config(
            connect_timeout=3,
            read_timeout=5,
            retries={"total_max_attempts": 2},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            s3={"addressing_style": "path" if endpoint else "auto"},
        ),
    )
    return S3Store(client, bucket)


def get_store(settings: Settings) -> Store:
    if settings.document_storage == "local" and settings.app_env != "production":
        return LocalStore(Path(settings.document_local_path))
    endpoint = settings.document_s3_endpoint
    if settings.document_storage != "s3" or not settings.document_s3_bucket:
        raise ValueError("Configure DOCUMENT_STORAGE=s3 and DOCUMENT_S3_BUCKET.")
    if settings.app_env == "production" and endpoint and urlsplit(endpoint).scheme != "https":
        raise ValueError("Production S3 endpoints require HTTPS.")
    return s3_store(settings.document_s3_bucket, endpoint, settings.document_s3_region)
