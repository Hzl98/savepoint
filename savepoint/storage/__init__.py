"""Where saves are kept. `create_backend` picks the one chosen in Settings."""
from __future__ import annotations

from ..models import BackendConfig
from .base import NotFound, PreconditionFailed, StorageBackend, StorageError

__all__ = ["NotFound", "PreconditionFailed", "StorageBackend", "StorageError", "create_backend"]


def create_backend(cfg: BackendConfig, secret: str | None = None) -> StorageBackend:
    """Build the backend. `secret` overrides the stored one (Test connection)."""
    if cfg.kind != "r2":
        raise StorageError("Only Cloudflare R2 storage works so far. Choose it in Settings → Storage & sync.")
    if not cfg.ready:
        raise StorageError("Fill in the account ID, bucket and access key ID in Settings → Storage & sync.")
    if not secret:
        from .credentials import load_secret
        secret = load_secret(cfg.r2_access_key)
    if not secret:
        raise StorageError("The secret access key is missing. Enter it in Settings → Storage & sync.")
    from .r2 import R2Backend
    return R2Backend(cfg.r2_account, cfg.r2_bucket, cfg.r2_access_key, secret)
