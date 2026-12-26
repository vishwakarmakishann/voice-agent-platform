"""Recording storage behind one small interface.

`local` stores files under STORAGE_LOCAL_DIR. In Docker that directory is a volume shared by the
agent and the API. An S3-compatible backend for multi-host deployments plugs in here (see
docs/roadmap.md) without changes to callers.
"""

from __future__ import annotations

import asyncio
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from voice_platform.config import CommonSettings


class Storage(Protocol):
    async def put_file(self, key: str, source: Path) -> int:
        """Store `source` under `key` and return its size in bytes."""
        ...

    def local_path(self, key: str) -> Path | None:
        """Filesystem path for `key` if this backend serves files from local disk and it exists."""
        ...

    async def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Storage key escapes the storage root: {key!r}")
        return path

    async def put_file(self, key: str, source: Path) -> int:
        target = self._path(key)

        def _copy() -> int:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".part")
            shutil.copyfile(source, tmp)
            tmp.replace(target)  # atomic: readers never see a half-written file
            return target.stat().st_size

        return await asyncio.to_thread(_copy)

    def local_path(self, key: str) -> Path | None:
        path = self._path(key)
        return path if path.is_file() else None

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)


def build_storage(settings: CommonSettings) -> Storage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.storage_local_dir)
    raise ValueError(f"Unsupported STORAGE_BACKEND '{settings.storage_backend}'")


def recording_key(organization_id: uuid.UUID, call_id: uuid.UUID) -> str:
    return f"recordings/{organization_id}/{call_id}.ogg"
