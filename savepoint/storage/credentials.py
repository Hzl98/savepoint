"""Keeps the secret access key in Windows Credential Manager (via keyring)."""
from __future__ import annotations

from .base import StorageError

_SERVICE = "Savepoint R2"


def _keyring():
    try:
        import keyring
    except ImportError:
        raise StorageError("The keyring package is missing. Run: pip install -r requirements.txt") from None
    return keyring


def load_secret(access_key: str) -> str | None:
    if not access_key:
        return None
    keyring = _keyring()
    try:
        return keyring.get_password(_SERVICE, access_key)
    except keyring.errors.KeyringError as exc:
        raise StorageError(f"Couldn't read the key from Credential Manager: {exc}") from exc


def save_secret(access_key: str, secret: str) -> None:
    keyring = _keyring()
    try:
        keyring.set_password(_SERVICE, access_key, secret)
    except keyring.errors.KeyringError as exc:
        raise StorageError(f"Couldn't save the key in Credential Manager: {exc}") from exc
