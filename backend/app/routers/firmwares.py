from __future__ import annotations
from fastapi import APIRouter
from app.db import db, db_read
from app.services import verify_write as vw
from app.services.common import boolify

router = APIRouter(tags=["固件仓"])


@router.get("/固件")
def list_firmwares():
    with db_read() as conn:
        rows = conn.execute(
            """
            SELECT f.id, f.name, f.version, f.digest, f.verify_state, f.size_kb,
                   f.ready_at, f.verify_epoch,
                   COALESCE(e.eligible, 0) AS eligible,
                   e.stamp_epoch AS elig_stamp_epoch,
                   (f.verify_state = '已校验' AND COALESCE(e.eligible, 0) = 1
                    AND e.stamp_epoch = f.verify_epoch) AS stamp_live
            FROM firmwares f
            LEFT JOIN slot_eligibility e ON e.firmware_id = f.id
            ORDER BY f.id
            """
        ).fetchall()
        return [boolify(dict(r), "stamp_live") for r in rows]


@router.post("/固件/{fid}/推进校验")
def advance_verify(fid: int):
    with db() as conn:
        return vw.advance_verification(conn, fid)


@router.post("/固件/{fid}/判校验失败")
def fail_verify(fid: int, body: dict | None = None):
    reason = (body or {}).get("reason") or "校验不通过"
    with db() as conn:
        return vw.fail_verification(conn, fid, reason)


@router.post("/固件/{fid}/补写戳校验")
def backfill_stamp(fid: int):
    """缺口关闭后补亮：仅当包已校验且资格格失据时才补写，绝不自行伪造校验。"""
    with db() as conn:
        return vw.backfill_eligibility(conn, fid)
