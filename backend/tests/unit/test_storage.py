from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from voice_platform.storage import LocalStorage, recording_key


async def test_put_and_resolve(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    source = tmp_path / "in.ogg"
    source.write_bytes(b"abc")
    org_id, call_id = uuid.uuid4(), uuid.uuid4()
    key = recording_key(org_id, call_id)
    assert key == f"recordings/{org_id}/{call_id}.ogg"
    assert await storage.put_file(key, source) == 3
    path = storage.local_path(key)
    assert path is not None and path.read_bytes() == b"abc"
    await storage.delete(key)
    assert storage.local_path(key) is None


def test_rejects_keys_outside_root(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    with pytest.raises(ValueError):
        storage.local_path("../etc/passwd")
