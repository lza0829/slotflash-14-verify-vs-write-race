"""真并发：多轮「开写闪 × 推进校验」对撞，验证 BEGIN IMMEDIATE 串行化不留半截账。"""

from __future__ import annotations

import threading

import pytest

from app.db import db
from app.services import verify_write as vw


def _reset_fw(conn, fid=2, slot="B"):
    """把包 2 与板 1/B 复位到「校验中、槽空、无单」，供每轮对撞。"""
    conn.execute(
        "UPDATE firmwares SET verify_state='校验中', ready_at=NULL, verify_epoch=verify_epoch+1 WHERE id=?",
        (fid,),
    )
    conn.execute(
        "UPDATE slot_eligibility SET eligible=0, stamp_epoch=(SELECT verify_epoch FROM firmwares WHERE id=?) WHERE firmware_id=?",
        (fid, fid),
    )
    conn.execute("UPDATE slots SET write_state='空', firmware_id=NULL WHERE board_id=1 AND slot_key=?", (slot,))
    conn.execute("DELETE FROM flash_orders")


@pytest.mark.parametrize("rounds", [12])
def test_对撞多轮_不留半截账(client, rounds):
    for i in range(rounds):
        with db() as conn:
            _reset_fw(conn)

        barrier = threading.Barrier(2)
        errors: list[str] = []

        def writer():
            barrier.wait()
            try:
                with db() as conn:
                    vw.open_write_order(conn, 1, "B", 2)
            except Exception as e:  # 拒单/冲突是合法结果
                errors.append(f"W:{type(e).__name__}")

        def verifier():
            barrier.wait()
            try:
                with db() as conn:
                    vw.advance_verification(conn, 2)
            except Exception as e:
                errors.append(f"V:{type(e).__name__}")

        ts = [threading.Thread(target=writer), threading.Thread(target=verifier)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()

        with db() as conn:
            fw = conn.execute("SELECT * FROM firmwares WHERE id=2").fetchone()
            slots = conn.execute("SELECT * FROM slots WHERE board_id=1 AND slot_key='B'").fetchone()
            orders = conn.execute("SELECT * FROM flash_orders").fetchall()
            bucket = conn.execute("SELECT * FROM verify_write_collisions").fetchall()

        assert fw["verify_state"] == "已校验", (i, errors)
        # 校写碰撞桶永远单侧：写侧不得出现「完成」，胜者恒为校验。
        assert all(c["winner"] == "校验" for c in bucket)
        assert all(c["write_outcome"] != "完成" for c in bucket)
        # 若槽进「完好」，必须有一张持活戳的回执单；否则必须回滚为空。
        if slots["write_state"] == "完好":
            done = [o for o in orders if o["status"] == "已完成"]
            assert done and done[0]["receipt"], (i, slots["write_state"], [dict(o) for o in orders])
            assert done[0]["stamp_epoch"] == fw["verify_epoch"]
        elif slots["write_state"] == "写闪中":
            # 合法残局：校验先落成，写闪后开，单子持落成后的活戳而非被吃掉的旧单。
            open_orders = [o for o in orders if o["status"] == "写闪中"]
            assert len(open_orders) == 1
            assert open_orders[0]["stamp_epoch"] == fw["verify_epoch"], (i, dict(open_orders[0]))
        else:
            assert slots["write_state"] == "空"
            assert slots["firmware_id"] is None
            # 不允许残留写闪中单。
            assert not [o for o in orders if o["status"] == "写闪中"]
