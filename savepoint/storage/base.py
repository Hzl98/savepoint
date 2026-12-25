"""The small interface a storage service has to provide."""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod


class StorageError(Exception):
    """Storage couldn't do it. The message is written for the user."""


class NotFound(StorageError):
    pass


class PreconditionFailed(StorageError):
    """Another device changed the object since we read it."""


class StorageBackend(ABC):
    @abstractmethod
    def get(self, key: str) -> tuple[bytes, str]:
        """Return (content, etag). Raises NotFound."""

    @abstractmethod
    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> None:
        """Write an object. With `if_match` / `if_absent`, only when the stored
        object still has that etag / doesn't exist; otherwise PreconditionFailed."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete an object. Deleting a missing one is fine."""

    def test(self) -> None:
        """Check reading, writing and deleting with a small temporary object."""
        key = f"savepoint-connection-test-{uuid.uuid4().hex}.txt"
        self.put(key, b"Savepoint connection test")
        try:
            self.get(key)
        finally:
            self.delete(key)
