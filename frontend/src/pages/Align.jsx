import React, { useEffect, useState } from "react";
import { api } from "../api";

function lamp(role, color) {
  const cls = role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {role}/{color}
    </span>
  );
}

function bootLamp(color) {
  const cls = color === "绿" ? "ok" : color === "红" ? "bad" : color === "黄" ? "run" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {color}
    </span>
  );
}

export default function Align() {
  const [data, setData] = useState(null);
  const load = () => api.align().then(setData);
  useEffect(() => {
    load();
  }, []);
  if (!data) return <p className="muted">加载中…</p>;

  const slots = data.闪槽投影 || [];
  const boots = data.启动链投影 || [];
  const orders = data.写闪近单 || [];
  const stamps = data.校验戳投影 || [];
  const buckets = data.校写碰撞桶 || [];
  const policy = data.回退拨 || {};

  return (
    <div className="stack">
      <section className="panel">
        <h1>校验屏</h1>
        <p className="muted">
          校验戳、写闪回执、入槽资格格、校写碰撞桶同屏互证。读侧据此重放「包能否入槽」。
        </p>
        <p className="mono">
          争用臂：<span className="cyan">{data.臂 || "—"}</span> ｜ 回退拨：{policy.mode || "—"} /{" "}
          {policy.hold_sec ?? "—"}s
        </p>
        <button className="btn" onClick={load}>
          重拉对读
        </button>
      </section>

      <section className="panel">
        <h2>校验戳投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>固件</th>
              <th>校验态</th>
              <th>校验戳代次</th>
              <th>资格格子戳</th>
              <th>入槽资格</th>
              <th>判定</th>
            </tr>
          </thead>
          <tbody>
            {stamps.map((r) => (
              <tr key={r.firmware_id}>
                <td>#{r.firmware_id} {r.version}</td>
                <td className={r.verify_state === "已校验" ? "cyan" : "coral"}>{r.verify_state}</td>
                <td className="mono">{r.verify_epoch}</td>
                <td className="mono">{r.elig_stamp_epoch ?? "—"}</td>
                <td className={r.eligible ? "cyan" : "coral"}>{r.eligible ? "已授" : "未授"}</td>
                <td className={r.stamp_live ? "cyan" : "coral"}>
                  {r.stamp_live ? "戳活·可入槽" : "戳失据·拒开写"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>入槽资格重放</h2>
        <p className="muted mono">
          只凭校验态 + 槽写态 + 写闪回执重算「能否入槽」，再与资格格比对。
        </p>
        <table className="table">
          <thead>
            <tr>
              <th>固件</th>
              <th>校验态</th>
              <th>重算可入槽</th>
              <th>资格格</th>
              <th>重算/格 戳</th>
              <th>缺口槽</th>
              <th>判定</th>
            </tr>
          </thead>
          <tbody>
            {(data.入槽资格重放 || []).map((r) => (
              <tr key={r.firmware_id}>
                <td>#{r.firmware_id}</td>
                <td className={r.verify_state === "已校验" ? "cyan" : "coral"}>{r.verify_state}</td>
                <td className={r.replay_eligible ? "cyan" : "coral"}>
                  {r.replay_eligible ? "是" : "否"}
                </td>
                <td className={r.cell_eligible ? "cyan" : "coral"}>{r.cell_eligible ? "已授" : "未授"}</td>
                <td className="mono">
                  {r.verify_epoch} / {r.cell_stamp_epoch ?? "—"}
                </td>
                <td className="muted">{r.gap_slots && r.gap_slots.length ? r.gap_slots.join(", ") : "—"}</td>
                <td className={r.verdict === "检票一致" ? "cyan" : "coral"}>{r.verdict}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>闪槽投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>角色灯</th>
              <th>写态</th>
              <th>固件</th>
              <th>板现运行</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((r) => (
              <tr key={`${r.board_id}-${r.slot_key}`}>
                <td>{r.board_name}</td>
                <td>{r.slot_key}</td>
                <td>{lamp(r.role, r.boot_color)}</td>
                <td className={r.write_state === "完好" ? "cyan" : r.write_state === "写闪中" ? "coral" : ""}>
                  {r.write_state}
                </td>
                <td>{r.firmware_version || "—"}</td>
                <td className="cyan">{r.active_slot}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>启动链投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>启动色</th>
              <th>连败</th>
              <th>在途槽</th>
            </tr>
          </thead>
          <tbody>
            {boots.map((r) => (
              <tr key={r.board_id}>
                <td>#{r.board_id}</td>
                <td>{bootLamp(r.color)}</td>
                <td>{r.fail_streak}</td>
                <td>{r.pending_slot || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>写闪近单（回执）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>固件</th>
              <th>状态</th>
              <th>戳</th>
              <th>回执</th>
              <th>缘由</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td colSpan={8} className="muted">
                  暂无近单
                </td>
              </tr>
            ) : (
              orders.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.board_id}</td>
                  <td>{r.target_slot}</td>
                  <td>#{r.firmware_id}</td>
                  <td className={r.status === "已完成" ? "cyan" : r.status === "已作废" ? "coral" : ""}>
                    {r.status}
                  </td>
                  <td className="mono">#{r.stamp_epoch}</td>
                  <td className="mono cyan">{r.receipt || "—"}</td>
                  <td className="muted">{r.void_reason || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>校写碰撞桶</h2>
        <p className="muted mono">胜者恒为「校验」；写侧只记 拒单 / 作废 / 拒收口 / 失据 / 补亮，无「双成」。</p>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>固件</th>
              <th>板/槽</th>
              <th>单</th>
              <th>校验结果</th>
              <th>写侧结果</th>
              <th>戳</th>
              <th>详情</th>
              <th>时</th>
            </tr>
          </thead>
          <tbody>
            {buckets.length === 0 ? (
              <tr>
                <td colSpan={9} className="muted">
                  暂无碰撞
                </td>
              </tr>
            ) : (
              buckets.map((c) => (
                <tr key={c.id}>
                  <td>{c.id}</td>
                  <td>#{c.firmware_id}</td>
                  <td>
                    #{c.board_id ?? "—"}/{c.slot_key ?? "—"}
                  </td>
                  <td>{c.order_id ? `#${c.order_id}` : "—"}</td>
                  <td className="cyan">{c.verify_outcome}</td>
                  <td className="coral">{c.write_outcome}</td>
                  <td className="mono">{c.stamp_epoch}</td>
                  <td className="muted">{c.detail}</td>
                  <td className="mono muted">{c.at}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
