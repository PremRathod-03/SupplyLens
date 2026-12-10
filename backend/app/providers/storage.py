"""Content-addressed immutable PDF storage. The root is operator controlled."""
import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "data/storage/documents"


class Storage(Protocol):
    def put(self, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def metadata(self, key: str) -> dict: ...
    def delete(self, key: str, *, authorized: bool) -> None: ...


class LocalStorage:
    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid storage key")
        path = self.root / key[:2] / key
        if path.resolve() != path:
            raise ValueError("Unsafe storage path")
        return path

    def put(self, data: bytes) -> str:
        key = hashlib.sha256(data).hexdigest()
        path = self._path(key)
        if path.exists():
            self.get(key)
            return key
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return key

    def get(self, key: str) -> bytes:
        data = self._path(key).read_bytes()
        if hashlib.sha256(data).hexdigest() != key:
            raise OSError("Storage integrity check failed")
        return data

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def metadata(self, key: str) -> dict:
        return {"checksum": key, "file_size": self._path(key).stat().st_size}

    def delete(self, key: str, *, authorized: bool) -> None:
        if not authorized:
            raise PermissionError("Administrative authorization required")
        self._path(key).unlink()
