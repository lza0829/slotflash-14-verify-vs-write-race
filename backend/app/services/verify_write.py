"""同包「推进校验 × 开写闪」争用裁决 —— 钉死臂：推吃写。

本模块是唯一裁决入口。`推进校验`、`开写闪单`、`收口` 的读-判-写必须在同一笔
`BEGIN IMMEDIATE` 事务里完成，禁止先读后写跨事务。

臂定义（全局唯一，不得混臂）
----------------------------
* 入槽资格归校验戳：`slot_eligibility` 只由校验状态机授予/回收。
* 开写闪只要求「校验线在途或已校验」；校验中允许起写，但校验一旦落成，
  同包在途写闪**整笔作废**：单置「已作废」、槽写态回滚到开写前，永不进「完好」。
* 写闪回执（receipt）只能与有效校验戳同笔签发；无戳/戳失配一律拒收口并作废。
* `已校验` 是终态：不提供回退/重开。故「写闪已完好、校验却回退失败」结构性
  不可达；对已有完好槽的包判失败会被拒。
* 校写碰撞桶 `winner` 恒为「校验」，写侧只允许 拒单/作废/拒收口/失据，
  结构上不存在「双成」。
* 正常路径写不出「写成未校验」的槽（收口必须持活戳）；但旧数据/脏写可能留下
  无回执背书的「完好」槽。落成时把它们如实记为缺口并补亮回执（`补亮`），
  读侧重放看到缺口就不放行，绝不装作已校验入账。
"""

from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from app.services.common import now_iso

ARM = "推吃写"

VERIFIED = "已校验"
VERIFYING = "校验中"
VERIFY_FAILED = "校验失败"
UNVERIFIED = "未校验"

ORDER_OPEN = "写闪中"
ORDER_DONE = "已完成"
ORDER_VOID = "已作废"

SLOT_RUNNING = "现运行"
SLOT_EMPTY = "空"
SLOT_WRITING = "写闪中"
SLOT_READY = "完好"

W_REFUSED = "拒单"
W_VOIDED = "作废"
W_CLOSE_REFUSED = "拒收口"
W_LOST = "失据"


def conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message, "arm": ARM})


def _fw(conn: sqlite3.Connection, fid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()


def _eligibility(conn: sqlite3.Connection, fid: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM slot_eligibility WHERE firmware_id=?", (fid,)).fetchone()


def _slot(conn: sqlite3.Connection, board_id: int, slot_key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM slots WHERE board_id=? AND slot_key=?", (board_id, slot_key)
    ).fetchone()


def _event(conn: sqlite3.Connection, kind: str, ref: str, detail: str, ts: str) -> None:
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)", (kind, ref, detail, ts)
    )


def _set_eligibility(
    conn: sqlite3.Connection, fid: int, eligible: int, stamp_epoch: int, reason: str, ts: str
) -> None:
    conn.execute(
        """
        INSERT INTO slot_eligibility(firmware_id, eligible, stamp_epoch, reason, updated_at)
        VALUES (?,?,?,?,?)
        ON CONFLICT(firmware_id) DO UPDATE SET
          eligible=excluded.eligible, stamp_epoch=excluded.stamp_epoch,
          reason=excluded.reason, updated_at=excluded.updated_at
        """,
        (fid, eligible, stamp_epoch, reason, ts),
    )


def _record_collision(
    conn: sqlite3.Connection,
    *,
    firmware_id: int,
    board_id: int | None,
    slot_key: str | None,
    order_id: int | None,
    verify_outcome: str,
    write_outcome: str,
    stamp_epoch: int,
    detail: str,
    ts: str,
) -> None:
    # winner 恒为「校验」：推吃写臂下写侧永远不可能胜出。
    conn.execute(
        """
        INSERT INTO verify_write_collisions(
          firmware_id, board_id, slot_key, order_id, winner, verify_outcome,
          write_outcome, stamp_epoch, detail, at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            firmware_id,
            board_id,
            slot_key,
            order_id,
            "校验",
            verify_outcome,
            write_outcome,
            stamp_epoch,
            detail,
            ts,
        ),
    )


def _restore_slot(conn: sqlite3.Connection, order: sqlite3.Row) -> None:
    """把被本单占用的槽退回开写前状态；只动仍由本单持有的槽，避免误伤。"""
    conn.execute(
        """
        UPDATE slots SET write_state=?, firmware_id=?
        WHERE board_id=? AND slot_key=? AND write_state=? AND firmware_id=?
        """,
        (
            order["prev_write_state"] or SLOT_EMPTY,
            order["prev_firmware_id"],
            order["board_id"],
            order["target_slot"],
            SLOT_WRITING,
            order["firmware_id"],
        ),
    )


def _void_order(
    conn: sqlite3.Connection,
    order: sqlite3.Row,
    *,
    ts: str,
    verify_outcome: str,
    write_outcome: str,
    reason: str,
    stamp_epoch: int,
) -> None:
    conn.execute(
        "UPDATE flash_orders SET status=?, void_reason=? WHERE id=? AND status=?",
        (ORDER_VOID, reason, order["id"], ORDER_OPEN),
    )
    _restore_slot(conn, order)
    _record_collision(
        conn,
        firmware_id=order["firmware_id"],
        board_id=order["board_id"],
        slot_key=order["target_slot"],
        order_id=order["id"],
        verify_outcome=verify_outcome,
        write_outcome=write_outcome,
        stamp_epoch=stamp_epoch,
        detail=reason,
        ts=ts,
    )
    _event(conn, "校写碰撞", f"order-{order['id']}", f"{write_outcome}：{reason}", ts)


def _void_inflight(
    conn: sqlite3.Connection,
    fid: int,
    *,
    ts: str,
    verify_outcome: str,
    reason: str,
    stamp_epoch: int,
) -> list[int]:
    rows = conn.execute(
        "SELECT * FROM flash_orders WHERE firmware_id=? AND status=? ORDER BY id",
        (fid, ORDER_OPEN),
    ).fetchall()
    for order in rows:
        _void_order(
            conn,
            order,
            ts=ts,
            verify_outcome=verify_outcome,
            write_outcome=W_VOIDED,
            reason=reason,
            stamp_epoch=stamp_epoch,
        )
    return [r["id"] for r in rows]


def _has_ready_slot(conn: sqlite3.Connection, fid: int) -> bool:
    # 现运行占槽另题：只认非现运行槽上的「完好」。
    return (
        conn.execute(
            "SELECT 1 FROM slots WHERE firmware_id=? AND write_state=? AND role != ? LIMIT 1",
            (fid, SLOT_READY, SLOT_RUNNING),
        ).fetchone()
        is not None
    )


def stamp_is_live(fw: sqlite3.Row | None, elig: sqlite3.Row | None) -> bool:
    return bool(
        fw
        and elig
        and fw["verify_state"] == VERIFIED
        and elig["eligible"] == 1
        and elig["stamp_epoch"] == fw["verify_epoch"]
    )


# ---------------------------------------------------------------- 校验状态机


def _open_verification(conn: sqlite3.Connection, fid: int, fw: sqlite3.Row) -> dict:
    ts = now_iso()
    epoch = fw["verify_epoch"] + 1  # 每一代校验都换戳，旧回执立即失效
    conn.execute(
        "UPDATE firmwares SET verify_state=?, ready_at=NULL, verify_epoch=? WHERE id=?",
        (VERIFYING, epoch, fid),
    )
    _set_eligibility(conn, fid, 0, epoch, "校验中：入槽资格未授", ts)
    voided = _void_inflight(
        conn,
        fid,
        ts=ts,
        verify_outcome=VERIFYING,
        reason="校验重开，在途写闪整笔作废",
        stamp_epoch=epoch,
    )
    _event(
        conn,
        "校验",
        f"fw-{fid}",
        f"开校验代次 {epoch}" + (f"，作废在途单 {voided}" if voided else ""),
        ts,
    )
    return dict(_fw(conn, fid))


def _stamp_unstamped_ready_slots(
    conn: sqlite3.Connection, fid: int, epoch: int, ts: str
) -> list[int]:
    """缺口关闭：戳点亮时，把已落「完好」但当时无戳的槽补亮并留痕。

    推吃写臂下正常流程写不出这种槽（收口必须持活戳）；能出现只可能是旧数据
    或脏写。此处只如实补记碰撞桶 + 回执，绝不改写历史单据状态。
    """
    filled: list[int] = []
    ready = conn.execute(
        """
        SELECT board_id, slot_key FROM slots
        WHERE firmware_id=? AND write_state=? AND role != ?
        """,
        (fid, SLOT_READY, SLOT_RUNNING),
    ).fetchall()
    for slot in ready:
        # 已被回执背书的完好槽不属缺口，原样放过、不重复记账。
        attested = conn.execute(
            """
            SELECT 1 FROM flash_orders
            WHERE board_id=? AND target_slot=? AND firmware_id=? AND status=?
              AND receipt IS NOT NULL AND receipt != ''
            LIMIT 1
            """,
            (slot["board_id"], slot["slot_key"], fid, ORDER_DONE),
        ).fetchone()
        if attested:
            continue
        orphan = conn.execute(
            """
            SELECT id FROM flash_orders
            WHERE board_id=? AND target_slot=? AND firmware_id=? AND status=?
            ORDER BY id DESC LIMIT 1
            """,
            (slot["board_id"], slot["slot_key"], fid, ORDER_DONE),
        ).fetchone()
        oid = orphan["id"] if orphan else None
        if oid:
            conn.execute(
                "UPDATE flash_orders SET receipt=?, receipt_at=?, note=? WHERE id=?",
                (f"回执#{oid}@戳{epoch}", ts, "缺口关闭补亮校验戳", oid),
            )
        _record_collision(
            conn,
            firmware_id=fid,
            board_id=slot["board_id"],
            slot_key=slot["slot_key"],
            order_id=oid,
            verify_outcome=VERIFIED,
            write_outcome="补亮",
            stamp_epoch=epoch,
            detail="写成未校验缺口：戳补亮，不装作已校验入账",
            ts=ts,
        )
        _event(
            conn,
            "缺口关闭",
            f"fw-{fid}",
            f"槽 {slot['board_id']}/{slot['slot_key']} 原本无戳完好，戳 {epoch} 补亮",
            ts,
        )
        filled.append(oid or 0)
    return filled


def _land_verification(conn: sqlite3.Connection, fid: int, fw: sqlite3.Row) -> dict:
    """推进落成：校验戳点亮 + 入槽资格授予 + 吃掉在途写闪，同笔收口。"""
    ts = now_iso()
    epoch = fw["verify_epoch"] + 1
    conn.execute(
        "UPDATE firmwares SET verify_state=?, ready_at=?, verify_epoch=? WHERE id=?",
        (VERIFIED, ts, epoch, fid),
    )
    _set_eligibility(conn, fid, 1, epoch, "校验戳点亮，入槽资格授予", ts)
    voided = _void_inflight(
        conn,
        fid,
        ts=ts,
        verify_outcome=VERIFIED,
        reason="推进校验落成，吃掉在途写闪",
        stamp_epoch=epoch,
    )
    filled = _stamp_unstamped_ready_slots(conn, fid, epoch, ts)
    _event(
        conn,
        "校验戳",
        f"fw-{fid}",
        f"戳 {epoch} 点亮" + (f"，作废在途单 {voided}" if voided else "")
        + (f"，补亮槽单 {filled}" if filled else ""),
        ts,
    )
    return dict(_fw(conn, fid))


def _fail_verification(conn: sqlite3.Connection, fid: int, fw: sqlite3.Row, reason: str) -> dict:
    if fw["verify_state"] != VERIFYING:
        raise conflict("校验未在途", f"仅校验中可判失败，当前 {fw['verify_state']}")
    if _has_ready_slot(conn, fid):
        # 已写完好的包不允许校验回退（现运行占槽另题）。
        raise conflict("已有完好槽", "该包已有完好槽，校验回退需先清槽（另题）")
    ts = now_iso()
    epoch = fw["verify_epoch"] + 1
    conn.execute(
        "UPDATE firmwares SET verify_state=?, ready_at=NULL, verify_epoch=? WHERE id=?",
        (VERIFY_FAILED, epoch, fid),
    )
    _set_eligibility(conn, fid, 0, epoch, f"校验失败：{reason}；入槽资格不授", ts)
    voided = _void_inflight(
        conn,
        fid,
        ts=ts,
        verify_outcome=VERIFY_FAILED,
        reason="推进校验失败，吃掉在途写闪",
        stamp_epoch=epoch,
    )
    _event(
        conn,
        "校验失败",
        f"fw-{fid}",
        f"{reason}" + (f"，作废在途单 {voided}" if voided else ""),
        ts,
    )
    return dict(_fw(conn, fid))


def advance_verification(conn: sqlite3.Connection, fid: int) -> dict:
    fw = _fw(conn, fid)
    if not fw:
        raise HTTPException(404, "固件不存在")
    state = fw["verify_state"]
    if state == VERIFIED:
        # 幂等：已点亮不重发戳、不重复记桶。
        return dict(fw)
    if state == VERIFYING:
        return _land_verification(conn, fid, fw)
    return _open_verification(conn, fid, fw)


def fail_verification(conn: sqlite3.Connection, fid: int, reason: str) -> dict:
    fw = _fw(conn, fid)
    if not fw:
        raise HTTPException(404, "固件不存在")
    return _fail_verification(conn, fid, fw, reason)


def backfill_eligibility(conn: sqlite3.Connection, fid: int) -> dict:
    """缺口关闭后补亮资格格：按现有校验戳补写，绝不自行伪造校验。"""
    fw = _fw(conn, fid)
    if not fw:
        raise HTTPException(404, "固件不存在")
    if fw["verify_state"] != VERIFIED:
        raise conflict("未校验", "包未达已校验，不能补写校验戳")
    ts = now_iso()
    _set_eligibility(conn, fid, 1, fw["verify_epoch"], "缺口关闭：按现有校验戳补写资格格", ts)
    _event(conn, "补写资格", f"fw-{fid}", f"按戳 {fw['verify_epoch']} 补写资格格", ts)
    return dict(_fw(conn, fid))


# ---------------------------------------------------------------- 写闪状态机


def replay_eligibility(conn: sqlite3.Connection) -> list[dict]:
    """读侧重放：只凭 固件校验态 + 槽写态 + 写闪回执 重算「包能否入槽」。

    不读 slot_eligibility（那是被验对象），重算结果与资格格逐包比对：
      * 检票一致：重算 == 资格格
      * 异代：资格格戳与校验戳不同代
      * 缺口：存在无回执背书的完好槽
    """
    out: list[dict] = []
    fws = conn.execute("SELECT * FROM firmwares ORDER BY id").fetchall()
    for fw in fws:
        fid = fw["id"]
        elig = _eligibility(conn, fid)
        gap_slots = []
        ready_slots = conn.execute(
            """
            SELECT board_id, slot_key FROM slots
            WHERE firmware_id=? AND write_state=? AND role != ?
            """,
            (fid, SLOT_READY, SLOT_RUNNING),
        ).fetchall()
        for slot in ready_slots:
            attested = conn.execute(
                """
                SELECT 1 FROM flash_orders
                WHERE board_id=? AND target_slot=? AND firmware_id=? AND status=?
                  AND receipt IS NOT NULL AND receipt != ''
                LIMIT 1
                """,
                (slot["board_id"], slot["slot_key"], fid, ORDER_DONE),
            ).fetchone()
            if not attested:
                gap_slots.append(f"{slot['board_id']}/{slot['slot_key']}")
        derived = fw["verify_state"] == VERIFIED and not gap_slots
        if gap_slots:
            verdict = "缺口"
        elif (
            not elig
            or bool(elig["eligible"]) != derived
            or elig["stamp_epoch"] != fw["verify_epoch"]
        ):
            verdict = "异代"
        else:
            verdict = "检票一致"
        out.append(
            {
                "firmware_id": fid,
                "verify_state": fw["verify_state"],
                "replay_eligible": derived,
                "cell_eligible": bool(elig["eligible"]) if elig else False,
                "verify_epoch": fw["verify_epoch"],
                "cell_stamp_epoch": elig["stamp_epoch"] if elig else None,
                "gap_slots": gap_slots,
                "verdict": verdict,
            }
        )
    return out


def open_write_order(
    conn: sqlite3.Connection, board_id: int, slot_key: str, fid: int
) -> tuple[dict, HTTPException | None]:
    """开写闪。返回 (单据, 拒单缘由)；拒单缘由非空时调用方须在事务提交后再抛。"""
    board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    fw = _fw(conn, fid)
    slot = _slot(conn, board_id, slot_key)
    if not board or not fw or not slot:
        raise HTTPException(400, "板卡/固件/槽位不存在")

    ts = now_iso()

    if slot["role"] == SLOT_RUNNING:
        raise conflict("现运行槽另题", "现运行槽不参与本功能，拒开写")

    if fw["verify_state"] in (UNVERIFIED, VERIFY_FAILED):
        # 校验未过线的包不具备被写闪的前提（推吃写臂：资格归校验）。
        _record_collision(
            conn,
            firmware_id=fid,
            board_id=board_id,
            slot_key=slot_key,
            order_id=None,
            verify_outcome=fw["verify_state"],
            write_outcome=W_REFUSED,
            stamp_epoch=fw["verify_epoch"],
            detail=f"校验态 {fw['verify_state']}，拒开写",
            ts=ts,
        )
        _event(conn, "写闪拒单", f"fw-{fid}", f"校验态 {fw['verify_state']}，拒开写", ts)
        return {}, conflict("未过校验线", f"校验态 {fw['verify_state']}，拒开写")

    inflight = conn.execute(
        "SELECT id FROM flash_orders WHERE board_id=? AND target_slot=? AND status=?",
        (board_id, slot_key, ORDER_OPEN),
    ).fetchone()
    if inflight:
        raise conflict("槽已有在途写闪", f"槽 {slot_key} 已有在途单 #{inflight['id']}")

    if fw["verify_state"] == VERIFIED:
        elig = _eligibility(conn, fid)
        if not stamp_is_live(fw, elig):
            # 戳与资格格不一致属于半截脏资格：拒绝并用失据留痕。
            _record_collision(
                conn,
                firmware_id=fid,
                board_id=board_id,
                slot_key=slot_key,
                order_id=None,
                verify_outcome=VERIFIED,
                write_outcome=W_LOST,
                stamp_epoch=fw["verify_epoch"],
                detail="校验戳与入槽资格格失据，拒开写",
                ts=ts,
            )
            _event(conn, "写闪拒单", f"fw-{fid}", "资格格失据，拒开写", ts)
            return {}, conflict("资格格失据", "校验戳与入槽资格格不一致，拒开写")

    cur = conn.execute(
        """
        INSERT INTO flash_orders(
          board_id, target_slot, firmware_id, status, note, created_at,
          stamp_epoch, prev_write_state, prev_firmware_id
        ) VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (
            board_id,
            slot_key,
            fid,
            ORDER_OPEN,
            "开写闪",
            ts,
            fw["verify_epoch"],
            slot["write_state"],
            slot["firmware_id"],
        ),
    )
    oid = cur.lastrowid
    conn.execute(
        "UPDATE slots SET write_state=?, firmware_id=? WHERE id=?",
        (SLOT_WRITING, fid, slot["id"]),
    )
    _event(
        conn,
        "写闪",
        f"order-{oid}",
        f"开写闪 {board['name']}/{slot_key} 戳 {fw['verify_epoch']}",
        ts,
    )
    return dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()), None


def close_write_order(conn: sqlite3.Connection, oid: int) -> tuple[dict, HTTPException | None]:
    """收口。返回 (单据, 拒收缘由)；拒收缘由非空时调用方须在事务提交后再抛。"""
    order = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
    if not order:
        raise HTTPException(404, "写闪单不存在")
    if order["status"] != ORDER_OPEN:
        return dict(order), None

    ts = now_iso()
    fw = _fw(conn, order["firmware_id"])
    elig = _eligibility(conn, order["firmware_id"])
    slot = _slot(conn, order["board_id"], order["target_slot"])

    # 半截脏写态：槽已不再由本单持有，收口必须失据而非硬写完好。
    if (
        not slot
        or slot["write_state"] != SLOT_WRITING
        or slot["firmware_id"] != order["firmware_id"]
    ):
        reason = "槽写态与单据失据，收口拒绝"
        _void_order(
            conn,
            order,
            ts=ts,
            verify_outcome=fw["verify_state"] if fw else "缺失",
            write_outcome=W_LOST,
            reason=reason,
            stamp_epoch=order["stamp_epoch"],
        )
        return dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()), conflict(
            "写闪失据", reason
        )

    live = stamp_is_live(fw, elig) and order["stamp_epoch"] == fw["verify_epoch"]
    if not live:
        reason = (
            f"无有效校验戳（单戳 {order['stamp_epoch']}，现戳 "
            f"{fw['verify_epoch'] if fw else '缺失'} / {fw['verify_state'] if fw else '缺失'}）"
        )
        _void_order(
            conn,
            order,
            ts=ts,
            verify_outcome=fw["verify_state"] if fw else "缺失",
            write_outcome=W_CLOSE_REFUSED,
            reason=reason,
            stamp_epoch=order["stamp_epoch"],
        )
        return dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()), conflict(
            "无有效校验戳", reason
        )

    receipt = f"回执#{oid}@戳{order['stamp_epoch']}"
    conn.execute(
        "UPDATE flash_orders SET status=?, note=?, receipt=?, receipt_at=? WHERE id=?",
        (ORDER_DONE, "写闪回执签发", receipt, ts, oid),
    )
    conn.execute(
        """
        UPDATE slots SET write_state=?
        WHERE board_id=? AND slot_key=? AND write_state=? AND firmware_id=?
        """,
        (SLOT_READY, order["board_id"], order["target_slot"], SLOT_WRITING, order["firmware_id"]),
    )
    _event(conn, "写闪回执", f"order-{oid}", f"{receipt}，槽写态完好", ts)
    return dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()), None
