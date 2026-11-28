import React, { useEffect, useState } from "react";
import { api } from "../api";

function stampCell(r) {
  if (r.verify_state !== "已校验") {
    return <span className="coral">未点亮</span>;
  }
  if (!r.stamp_live) {
    return <span className="coral">戳失据</span>;
  }
  return <span className="cyan">戳 {r.verify_epoch}</span>;
}

export default function Firmwares() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const load = () =>
    api.firmwares().then((d) => {
      setRows(d);
      setErr("");
    });
  useEffect(() => {
    load();
  }, []);

  const act = (p) => {
    setErr("");
    p.then(load).catch((e) => setErr(e.message));
  };

  return (
    <div className="stack">
      <div className="hero-strip">
        <section className="panel">
          <h1>固件仓</h1>
          <p className="muted">
            校验戳点亮才授入槽资格。同包推吃写：推进校验落成即在途写闪整笔作废。
          </p>
        </section>
        <section className="panel">
          <h2 className="cyan">0-1 冒烟</h2>
          <p className="mono muted">推进校验 → 开写闪单 → 切槽启动 → 校验屏对读</p>
        </section>
      </div>
      {err && <p className="coral mono">操作被拒：{err}</p>}
      <section className="panel">
        <h2>包列表</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>名称</th>
              <th>版本</th>
              <th>摘要</th>
              <th>校验</th>
              <th>校验戳</th>
              <th>入槽资格</th>
              <th>体积</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.name}</td>
                <td>{r.version}</td>
                <td>{r.digest}</td>
                <td className={r.verify_state === "已校验" ? "cyan" : "coral"}>{r.verify_state}</td>
                <td>{stampCell(r)}</td>
                <td className={r.stamp_live ? "cyan" : "coral"}>
                  {r.stamp_live ? "可入槽" : r.verify_state === "已校验" ? "资格失据" : "未授"}
                </td>
                <td>{r.size_kb} KB</td>
                <td className="row">
                  <button className="btn" onClick={() => act(api.advanceVerify(r.id))}>
                    {r.verify_state === "校验中" ? "落成校验" : "推进校验"}
                  </button>
                  {r.verify_state === "校验中" && (
                    <button
                      className="btn danger"
                      onClick={() => act(api.failVerify(r.id, "手工判失败"))}
                    >
                      判失败
                    </button>
                  )}
                  {r.verify_state === "已校验" && !r.stamp_live && (
                    <button className="btn" onClick={() => act(api.backfillStamp(r.id))}>
                      补写戳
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
