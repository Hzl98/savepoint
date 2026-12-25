"""Cloudflare R2, through its S3-compatible API."""
from __future__ import annotations

from urllib.parse import urlsplit

from .base import NotFound, PreconditionFailed, StorageBackend, StorageError

try:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError, SSLError
except ImportError:
    raise StorageError("The boto3 package is missing. Run: pip install -r requirements.txt") from None


def endpoint_url(account: str) -> str:
    """Accept an account ID, or the S3 API address shown in the Cloudflare
    dashboard (needed for buckets with a jurisdiction, e.g. ….eu.r2…)."""
    account = account.strip()
    if "://" in account:
        parts = urlsplit(account)
        return f"{parts.scheme}://{parts.netloc}"  # the dashboard's address may end in /bucket
    if "." in account:
        return f"https://{account.split('/')[0]}"
    return f"https://{account}.r2.cloudflarestorage.com"


class R2Backend(StorageBackend):
    def __init__(self, account: str, bucket: str, access_key: str, secret: str):
        self.bucket = bucket
        try:
            self._s3 = boto3.client(
                "s3", endpoint_url=endpoint_url(account), region_name="auto",
                aws_access_key_id=access_key, aws_secret_access_key=secret,
                config=Config(
                    signature_version="s3v4", s3={"addressing_style": "path"},
                    # Short, because someone may be waiting for a game to start.
                    connect_timeout=4, read_timeout=10, retries={"total_max_attempts": 2, "mode": "standard"},
                    # R2 doesn't support every checksum newer boto3 versions add by default.
                    request_checksum_calculation="when_required",
                    response_checksum_validation="when_required",
                ))
        except (BotoCoreError, ValueError) as exc:
            raise StorageError(f"The account ID isn't valid: {exc}") from exc

    def get(self, key: str) -> tuple[bytes, str]:
        def call():
            res = self._s3.get_object(Bucket=self.bucket, Key=key)
            return res["Body"].read(), res["ETag"]
        return self._run(call)

    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> None:
        extra = {}
        if if_match:
            extra["IfMatch"] = if_match
        elif if_absent:
            extra["IfNoneMatch"] = "*"
        self._run(lambda: self._s3.put_object(Bucket=self.bucket, Key=key, Body=data, **extra))

    def delete(self, key: str) -> None:
        self._run(lambda: self._s3.delete_object(Bucket=self.bucket, Key=key))

    def _run(self, call):
        try:
            return call()
        except ClientError as exc:
            raise self._explain(exc) from exc
        except SSLError as exc:
            raise StorageError("Couldn't make a secure connection to R2. Check the account ID.") from exc
        except (BotoCoreError, OSError) as exc:
            raise StorageError("Couldn't reach R2. Check your internet connection and the account ID.") from exc

    def _explain(self, exc: ClientError) -> StorageError:
        error = exc.response.get("Error", {})
        code = str(error.get("Code", ""))
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code == "NoSuchBucket":
            return StorageError(f"There's no bucket named “{self.bucket}” in this account.")
        if code in ("NoSuchKey", "NotFound") or status == 404:
            return NotFound("The file isn't in storage.")
        # 409: someone else is writing the same object at this moment.
        if status in (409, 412):
            return PreconditionFailed("Another device changed this save at the same time.")
        if code == "SignatureDoesNotMatch":
            return StorageError("R2 rejected the secret access key. Enter it again in Settings.")
        if code in ("InvalidAccessKeyId", "Unauthorized") or status == 401:
            return StorageError("R2 doesn't recognize this access key ID.")
        if code == "AccessDenied" or status == 403:
            return StorageError("R2 refused access. The API token needs Object Read & Write "
                                f"permission for the bucket “{self.bucket}”.")
        return StorageError(f"R2 reported an error: {error.get('Message') or code or status}")
