import React, { useEffect, useState } from "react";
import { api } from "../api";

const statusClass = (s) =>
  s === "已完成" ? "cyan" : s === "已作废" ? "coral" : "";

export default function Orders() {
  const [rows, setRows] = useState([]);
  const [boards, setBoards] = useState([]);
  const [fws, setFws] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [slot, setSlot] = useState("B");
  const [fwId, setFwId] = useState(1);
  const [err, setErr] = useState("");

  const load = () => {
    api.orders().then(setRows);
    api.boards().then((b) => {
      setBoards(b);
      setBoardId((cur) => (b.some((x) => x.id === cur) ? cur : b[0]?.id ?? 1));
    });
    api.firmwares().then((f) => {
      setFws(f);
      setFwId((cur) => (f.some((x) => x.id === cur) ? cur : f[0]?.id ?? 1));
    });
  };
  useEffect(() => {
    load();
  }, []);

  const act = (p) => {
    setErr("");
    p.then(load).catch((e) => {
      setErr(e.message);
      load();
    });
  };

  return (
    <div className="stack">
      <section className="panel">
        <h1>写闪单</h1>
        <p className="muted">
          指定板卡、目标槽与固件包。校验中的包可起写，但校验一落成，本单整笔作废；无活戳不得收口。
        </p>
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <select value={slot} onChange={(e) => setSlot(e.target.value)}>
            <option value="A">槽 A</option>
            <option value="B">槽 B</option>
          </select>
          <select value={fwId} onChange={(e) => setFwId(Number(e.target.value))}>
            {fws.map((f) => (
              <option key={f.id} value={f.id}>
                {f.version}（{f.verify_state}）
              </option>
            ))}
          </select>
          <button
            className="btn"
            onClick={() => act(api.createOrder({ board_id: boardId, target_slot: slot, firmware_id: fwId }))}
          >
            开写闪
          </button>
        </div>
        {err && <p className="coral mono">拒单：{err}</p>}
      </section>
      <section className="panel">
        <h2>单据</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>固件</th>
              <th>状态</th>
              <th>戳</th>
              <th>写闪回执</th>
              <th>缘由</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.board_name}</td>
                <td>{r.target_slot}</td>
                <td>{r.firmware_version}</td>
                <td className={statusClass(r.status)}>{r.status}</td>
                <td className="mono">{r.stamp_epoch ? `#${r.stamp_epoch}` : "—"}</td>
                <td className="mono cyan">{r.receipt || "—"}</td>
                <td className="muted">{r.void_reason || r.note || "—"}</td>
                <td>
                  {r.status === "写闪中" && (
                    <button className="btn" onClick={() => act(api.closeOrder(r.id))}>
                      收口
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
