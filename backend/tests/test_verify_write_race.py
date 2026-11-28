"""同包「推进校验 × 开写闪」争用 —— 推吃写臂下的六条复现路径。

臂钉死：推吃写。校验落成则同包在途/新开写闪整笔失败，写态不得进完好，
校写碰撞桶只记单侧收口（winner 恒为「校验」，写侧只能是拒单/作废/拒收口/失据）。
"""

from __future__ import annotations

import sqlite3
import threading

from app.config import DB_PATH


def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _fw(client, fid=2):
    rows = client.get("/api/固件").json()
    return next(r for r in rows if r["id"] == fid)


def _order(client, oid):
    return next(o for o in client.get("/api/写闪单").json() if o["id"] == oid)


def _slot(client, board_id, slot_key):
    return next(
        s
        for s in client.get("/api/闪槽").json()
        if s["board_id"] == board_id and s["slot_key"] == slot_key
    )


def _collisions(client):
    return client.get("/api/校验").json()["校写碰撞桶"]


def _assert_arm_invariants(client):
    """读侧四件套互证：戳活 ⇔ 资格格一致；桶内无「双成」。"""
    snap = client.get("/api/校验").json()
    assert snap["臂"] == "推吃写"
    for stamp in snap["校验戳投影"]:
        live = (
            stamp["verify_state"] == "已校验"
            and stamp["eligible"] == 1
            and stamp["elig_stamp_epoch"] == stamp["verify_epoch"]
        )
        assert bool(stamp["stamp_live"]) is live
    for c in snap["校写碰撞桶"]:
        assert c["winner"] == "校验"
        assert c["write_outcome"] in {"拒单", "作废", "拒收口", "失据", "补亮"}


def test_先推后写_校验落成吃掉在途写闪(client):
    # 校验中可直接起写（不拒单），随后推进校验落成 -> 在途单整笔作废。
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    assert _slot(client, 1, "B")["write_state"] == "写闪中"

    r = client.post("/api/固件/2/推进校验")
    assert r.status_code == 200
    assert r.json()["verify_state"] == "已校验"

    order = _order(client, oid)
    assert order["status"] == "已作废"
    assert order["receipt"] is None
    assert _slot(client, 1, "B")["write_state"] == "空", "写态不得进完好"
    assert _slot(client, 1, "B")["firmware_id"] is None

    # 作废单再收口：不得回写完好，且不产生第二条写侧结果。
    r = client.post(f"/api/写闪单/{oid}/收口")
    assert r.status_code == 200
    assert _order(client, oid)["status"] == "已作废"
    assert _slot(client, 1, "B")["write_state"] == "空"

    fw = _fw(client, 2)
    assert fw["stamp_live"] is True
    collision = [c for c in _collisions(client) if c["order_id"] == oid]
    assert len(collision) == 1
    assert collision[0]["write_outcome"] == "作废"
    assert collision[0]["verify_outcome"] == "已校验"
    _assert_arm_invariants(client)


def test_先写后推_校验中在途单被落成吞掉且戳回执只属后续单(client):
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    client.post("/api/固件/2/推进校验")
    assert _order(client, oid)["status"] == "已作废"

    # 落成后同包再开写：与活戳同笔，收口可签发回执。
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 200, r.text
    oid2 = r.json()["id"]
    assert _order(client, oid2)["stamp_epoch"] == _fw(client, 2)["verify_epoch"]

    r = client.post(f"/api/写闪单/{oid2}/收口")
    assert r.status_code == 200, r.text
    assert _order(client, oid2)["receipt"]
    assert _slot(client, 1, "B")["write_state"] == "完好"

    # 作废单与完成单各记一笔，写侧结果互不冒充。
    outcomes = {c["order_id"]: c["write_outcome"] for c in _collisions(client) if c["order_id"]}
    assert outcomes[oid] == "作废"
    assert oid2 not in outcomes or outcomes[oid2] == "补亮"
    _assert_arm_invariants(client)


def test_双人并发入账_只有一种收口(client):
    results: list[tuple[str, int, str]] = []
    barrier = threading.Barrier(2)

    def writer():
        barrier.wait()
        r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
        results.append(("写", r.status_code, r.text))

    def verifier():
        barrier.wait()
        r = client.post("/api/固件/2/推进校验")
        results.append(("验", r.status_code, r.text))

    threads = [threading.Thread(target=writer), threading.Thread(target=verifier)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert all(code == 200 for _, code, _ in results), results

    fw = _fw(client, 2)
    assert fw["verify_state"] == "已校验"
    slot = _slot(client, 1, "B")
    orders = client.get("/api/写闪单").json()

    if orders and orders[0]["status"] == "写闪中":
        # 只有「校验落成之后才开写」才允许存续，且必须持落成后的活戳。
        assert orders[0]["stamp_epoch"] == fw["verify_epoch"], orders[0]
        assert slot["write_state"] == "写闪中"
    else:
        assert slot["write_state"] in {"空", "完好"}
        if slot["write_state"] == "完好":
            done = [o for o in orders if o["status"] == "已完成"]
            assert done and done[0]["receipt"]
            assert done[0]["stamp_epoch"] == fw["verify_epoch"]
    # 任何情况下都不许出现「校验已落成但写态完好且无回执」的半截账。
    if slot["write_state"] == "完好":
        done = [o for o in orders if o["status"] == "已完成"]
        assert done and done[0]["receipt"]
    _assert_arm_invariants(client)


def test_半截脏资格回滚(client):
    # 人为制造半截：戳与资格格错代，模拟崩溃留下的脏资格。
    conn = _db()
    conn.execute("UPDATE slot_eligibility SET stamp_epoch = 999 WHERE firmware_id = 1")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO flash_orders(board_id,target_slot,firmware_id,status,note,created_at,"
        "stamp_epoch,prev_write_state,prev_firmware_id) VALUES (1,'B',1,'写闪中','脏单','x',1,'空',NULL)"
    )
    conn.execute("UPDATE slots SET write_state='写闪中', firmware_id=1 WHERE board_id=1 AND slot_key='B'")
    conn.close()

    # 脏资格不得被放行入槽。
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "槽已有在途写闪"

    # 收口也要按戳校验拒收并回滚写态，而不是硬写完好。
    oid = client.get("/api/写闪单").json()[0]["id"]
    r = client.post(f"/api/写闪单/{oid}/收口")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "无有效校验戳"
    order = _order(client, oid)
    assert order["status"] == "已作废"
    assert _slot(client, 1, "B")["write_state"] == "空"
    assert any(c["write_outcome"] == "拒收口" and c["order_id"] == oid for c in _collisions(client))

    # 补写资格格后，同包可重新入槽。
    r = client.post("/api/固件/1/补写戳校验")
    assert r.status_code == 200
    assert _fw(client, 1)["stamp_live"] is True
    _assert_arm_invariants(client)


def test_推进失败后开写仍拒(client):
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    r = client.post("/api/固件/2/判校验失败", json={"reason": "摘要不符"})
    assert r.status_code == 200
    assert r.json()["verify_state"] == "校验失败"

    # 在途单被失败吃掉。
    assert _order(client, oid)["status"] == "已作废"
    assert _slot(client, 1, "B")["write_state"] == "空"

    # 失败后开写仍拒，并记一笔拒单。
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "未过校验线"
    assert any(
        c["write_outcome"] == "拒单" and c["verify_outcome"] == "校验失败"
        for c in _collisions(client)
    )

    # 重开校验会换戳；落成后放行。
    client.post("/api/固件/2/推进校验")  # -> 校验中
    client.post("/api/固件/2/推进校验")  # -> 已校验
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 200, r.text
    _assert_arm_invariants(client)


def test_写成未校验缺口关闭后戳补亮(client):
    # 旧数据/脏写：槽已完好但单子无回执、当时无戳。
    conn = _db()
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO flash_orders(board_id,target_slot,firmware_id,status,note,created_at,"
        "stamp_epoch,prev_write_state,prev_firmware_id) VALUES (1,'B',2,'已完成','旧脏单','x',0,'空',NULL)"
    )
    conn.execute("UPDATE slots SET write_state='完好', firmware_id=2 WHERE board_id=1 AND slot_key='B'")
    conn.close()

    # 落成时把缺口如实补亮，记「补亮」一条，不伪造第二条写侧成功。
    r = client.post("/api/固件/2/推进校验")
    assert r.status_code == 200
    fw = _fw(client, 2)
    assert fw["verify_state"] == "已校验" and fw["stamp_live"] is True

    oid = client.get("/api/写闪单").json()[0]["id"]
    order = _order(client, oid)
    assert order["receipt"] and order["receipt"].endswith(f"戳{fw['verify_epoch']}")
    fills = [c for c in _collisions(client) if c["write_outcome"] == "补亮"]
    assert len(fills) == 1 and fills[0]["order_id"] == oid
    _assert_arm_invariants(client)


def test_读侧重放_资格格与重算互证(client):
    snap = client.get("/api/校验").json()
    replay = {r["firmware_id"]: r for r in snap["入槽资格重放"]}
    assert replay[1]["verdict"] == "检票一致" and replay[1]["replay_eligible"] is True
    assert replay[2]["verdict"] == "检票一致" and replay[2]["replay_eligible"] is False

    # 造缺口：槽已完好但无回执背书、包未校验。
    conn = _db()
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO flash_orders(board_id,target_slot,firmware_id,status,note,created_at,"
        "stamp_epoch,prev_write_state,prev_firmware_id) VALUES (1,'B',2,'已完成','旧脏单','x',0,'空',NULL)"
    )
    conn.execute("UPDATE slots SET write_state='完好', firmware_id=2 WHERE board_id=1 AND slot_key='B'")
    conn.close()

    replay = {r["firmware_id"]: r for r in client.get("/api/校验").json()["入槽资格重放"]}
    assert replay[2]["verdict"] == "缺口"
    assert replay[2]["gap_slots"] == ["1/B"]
    assert replay[2]["replay_eligible"] is False

    # 落成后缺口关闭：补亮回执 + 记补亮，重放转检票一致。
    client.post("/api/固件/2/推进校验")
    replay = {r["firmware_id"]: r for r in client.get("/api/校验").json()["入槽资格重放"]}
    assert replay[2]["verdict"] == "检票一致"
    assert replay[2]["replay_eligible"] is True and replay[2]["cell_eligible"] is True
    assert replay[2]["gap_slots"] == []
    _assert_arm_invariants(client)


def test_现运行槽不参与本功能(client):
    # 现运行槽拒开写，且不会被当成「缺口槽」。
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "现运行槽另题"
    replay = {r["firmware_id"]: r for r in client.get("/api/校验").json()["入槽资格重放"]}
    assert replay[1]["verdict"] == "检票一致"
    assert replay[1]["gap_slots"] == []


def test_同包两板在途_落成一次全作废(client):
    # 同包在 board1/B 与 board2/A 同时起写；一次落成必须双单作废、双槽回滚。
    r1 = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    r2 = client.post("/api/写闪单", json={"board_id": 2, "target_slot": "A", "firmware_id": 2})
    assert r1.status_code == 200 and r2.status_code == 200
    o1, o2 = r1.json()["id"], r2.json()["id"]

    client.post("/api/固件/2/推进校验")

    assert _order(client, o1)["status"] == "已作废"
    assert _order(client, o2)["status"] == "已作废"
    assert _slot(client, 1, "B")["write_state"] == "空"
    assert _slot(client, 2, "A")["write_state"] == "空"
    bucket = {c["order_id"]: c for c in _collisions(client) if c["order_id"]}
    assert bucket[o1]["write_outcome"] == "作废"
    assert bucket[o2]["write_outcome"] == "作废"
    assert bucket[o1]["stamp_epoch"] == bucket[o2]["stamp_epoch"] == _fw(client, 2)["verify_epoch"]
    _assert_arm_invariants(client)
