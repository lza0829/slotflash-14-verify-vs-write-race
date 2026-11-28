from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, db_read
from app.services import verify_write as vw

router = APIRouter(tags=["写闪单"])


class FlashBody(BaseModel):
    board_id: int
    target_slot: str = Field(pattern="^[AB]$")
    firmware_id: int


@router.get("/写闪单")
def list_orders():
    with db_read() as conn:
        rows = conn.execute(
            """
            SELECT o.id, o.board_id, b.name AS board_name, o.target_slot, o.firmware_id,
                   f.version AS firmware_version, o.status, o.note, o.created_at,
                   o.stamp_epoch, o.receipt, o.receipt_at, o.void_reason
            FROM flash_orders o
            JOIN boards b ON b.id = o.board_id
            JOIN firmwares f ON f.id = o.firmware_id
            ORDER BY o.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/写闪单")
def create_order(body: FlashBody):
    refused: HTTPException | None = None
    with db() as conn:
        out, refused = vw.open_write_order(conn, body.board_id, body.target_slot, body.firmware_id)
    if refused:
        # 拒单留痕已同笔提交，再抛 409 让调用方看到缘由。
        raise refused
    return out


@router.post("/写闪单/{oid}/收口")
def close_order(oid: int):
    refused: HTTPException | None = None
    with db() as conn:
        out, refused = vw.close_write_order(conn, oid)
    if refused:
        # 拒收/失据的发生与作废留痕已同笔提交，再抛 409 让调用方看到缘由。
        raise refused
    return out
