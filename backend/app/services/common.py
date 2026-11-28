from __future__ import annotations
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def boolify(row: dict, *keys: str) -> dict:
    """SQLite 没有 bool：把 0/1 列转成真正的 bool，读侧才不会 1 is True 失配。"""
    for k in keys:
        if k in row and row[k] is not None:
            row[k] = bool(row[k])
    return row
