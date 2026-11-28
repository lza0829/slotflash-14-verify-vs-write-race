from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 必须在导入 app.* 前指定库路径（config 在导入期读取环境变量）。
_TMP = Path(tempfile.mkdtemp(prefix="slotflash-test-"))
os.environ["SLOTFLASH_DB"] = str(_TMP / "slotflash.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import DB_PATH  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402


@pytest.fixture()
def client():
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()
    seed_if_empty()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def align(client):
    def _get():
        r = client.get("/api/校验")
        assert r.status_code == 200
        return r.json()

    return _get
