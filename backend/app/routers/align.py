from __future__ import annotations
from fastapi import APIRouter
from app.db import db_read
from app.services.common import boolify
from app.services.verify_write import ARM, replay_eligibility

router = APIRouter(tags=["校验屏"])


@router.get("/校验")
def align_snapshot():
    with db_read() as conn:
        slots = conn.execute(
            """
            SELECT s.board_id, b.name AS board_name, s.slot_key, s.role, s.write_state,
                   s.boot_color, s.firmware_id, f.version AS firmware_version, b.active_slot
            FROM slots s JOIN boards b ON b.id=s.board_id
            LEFT JOIN firmwares f ON f.id=s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        boots = conn.execute(
            "SELECT board_id, color, fail_streak, pending_slot FROM boot_chain"
        ).fetchall()
        orders = conn.execute(
            """
            SELECT id, board_id, target_slot, firmware_id, status, stamp_epoch, receipt,
                   receipt_at, void_reason
            FROM flash_orders ORDER BY id DESC LIMIT 20
            """
        ).fetchall()
        # 校验戳投影：戳与入槽资格格同屏互证。
        stamps = conn.execute(
            """
            SELECT f.id AS firmware_id, f.version, f.verify_state, f.verify_epoch,
                   f.ready_at,
                   COALESCE(e.eligible, 0) AS eligible,
                   e.stamp_epoch AS elig_stamp_epoch,
                   e.reason AS elig_reason,
                   (f.verify_state = '已校验' AND COALESCE(e.eligible, 0) = 1
                    AND e.stamp_epoch = f.verify_epoch) AS stamp_live
            FROM firmwares f
            LEFT JOIN slot_eligibility e ON e.firmware_id = f.id
            ORDER BY f.id
            """
        ).fetchall()
        collisions = conn.execute(
            """
            SELECT id, firmware_id, board_id, slot_key, order_id, winner,
                   verify_outcome, write_outcome, stamp_epoch, detail, at
            FROM verify_write_collisions ORDER BY id DESC LIMIT 20
            """
        ).fetchall()
        policy = conn.execute("SELECT mode, hold_sec FROM rollback_policy WHERE id=1").fetchone()
        return {
            "臂": ARM,
            "闪槽投影": [dict(r) for r in slots],
            "启动链投影": [dict(r) for r in boots],
            "写闪近单": [dict(r) for r in orders],
            "校验戳投影": [boolify(dict(r), "stamp_live", "eligible") for r in stamps],
            "入槽资格重放": [boolify(r, "replay_eligible", "cell_eligible") for r in replay_eligibility(conn)],
            "校写碰撞桶": [dict(r) for r in collisions],
            "回退拨": dict(policy) if policy else {},
        }
