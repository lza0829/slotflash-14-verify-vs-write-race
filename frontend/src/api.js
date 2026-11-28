const j = async (url, opt) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opt,
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = body && body.detail;
    const msg = (d && (d.message || d)) || `HTTP ${r.status}`;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.code = d && d.code;
    err.status = r.status;
    err.body = body;
    throw err;
  }
  return body;
};

export const api = {
  health: () => j("/api/健康"),
  firmwares: () => j("/api/固件"),
  advanceVerify: (id) => j(`/api/固件/${id}/推进校验`, { method: "POST" }),
  failVerify: (id, reason) =>
    j(`/api/固件/${id}/判校验失败`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  backfillStamp: (id) => j(`/api/固件/${id}/补写戳校验`, { method: "POST" }),
  boards: () => j("/api/板卡"),
  slots: () => j("/api/闪槽"),
  orders: () => j("/api/写闪单"),
  createOrder: (body) => j("/api/写闪单", { method: "POST", body: JSON.stringify(body) }),
  closeOrder: (id) => j(`/api/写闪单/${id}/收口`, { method: "POST" }),
  boot: () => j("/api/启动链"),
  switchSlot: (body) => j("/api/启动链/切槽", { method: "POST", body: JSON.stringify(body) }),
  setBootColor: (boardId, body) =>
    j(`/api/启动链/${boardId}/探针色`, { method: "POST", body: JSON.stringify(body) }),
  policy: () => j("/api/回退拨"),
  setPolicy: (body) => j("/api/回退拨", { method: "POST", body: JSON.stringify(body) }),
  align: () => j("/api/校验"),
  settings: () => j("/api/板规"),
  events: () => j("/api/事件"),
};
