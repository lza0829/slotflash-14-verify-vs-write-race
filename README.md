# 槽闪 slotflash

双分区写闪与切槽启动。先入槽校验，再写闪落盘，失败可退回旧槽。

## 同包「推进校验 × 开写闪」争用：钉死臂 = 推吃写

裁决全部收敛在 `backend/app/services/verify_write.py`，全局只贯彻这一种：

| 要点 | 口径 |
| --- | --- |
| 入槽资格 | 归**校验戳**（`slot_eligibility` 只由校验状态机授予/回收） |
| 校验中能否起写 | 能；但校验一落成，同包**在途写闪整笔作废** |
| 写态 | 被吃掉的单永不进「完好」，槽回滚到开写前（`prev_write_state` / `prev_firmware_id`） |
| 写闪回执 | 只能与**活戳**同笔签发；无戳/戳失配一律拒收口并作废 |
| 校验回退 | `已校验` 是终态；已有完好槽的包判失败会被拒（现运行占槽另题） |
| 校写碰撞桶 | `winner` 恒为「校验」，写侧只许 拒单/作废/拒收口/失据/补亮，无「双成」 |
| 读侧重放 | `/api/校验` 只凭 校验态+槽写态+回执 重算「能否入槽」，与资格格逐包对账 |

事务口径：`app/db.py` 的 `db()` 使用 `BEGIN IMMEDIATE` + WAL，读-判-写同笔完成；
只读投影走 `db_read()` 取读快照，不抢写锁。

### 四件套互证

- 校验戳：`firmwares.verify_epoch` + `slot_eligibility.stamp_epoch`
- 写闪回执：`flash_orders.receipt`（形如 `回执#7@戳3`）
- 入槽资格格：`slot_eligibility`
- 校写碰撞桶：`verify_write_collisions`

### 复现路径（自动化）

`backend/tests/test_verify_write_race.py`：

1. 先推后写 —— 校验落成吃掉在途写闪
2. 先写后推 —— 被吞掉后又开写，回执只属新单
3. 双人并发入账 —— 线程对撞，只有一种收口
4. 半截脏资格回滚 —— 错代资格拒开写、拒收口并回滚
5. 推进失败后开写仍拒 —— 拒单入桶，重开校验后可放行
6. 写成未校验缺口关闭后戳补亮 —— 只记「补亮」，不伪造完成
7. 同包两板在途 —— 一次落成双单作废
8. 读侧重放 —— 资格格与重算互证

`backend/tests/test_concurrency_stress.py` 做多轮 `BEGIN IMMEDIATE` 对撞，断言不留半截账。

## 运行

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt httpx pytest
.venv/bin/uvicorn app.main:app --port 12200
cd frontend && npm install && npm run dev   # http://127.0.0.1:7200
```

或 `docker compose up --build`（api 12200 / web 7200）。

## 测试

```bash
cd backend && .venv/bin/python -m pytest tests -q
```
