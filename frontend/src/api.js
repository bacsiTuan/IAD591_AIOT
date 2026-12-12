const BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

// FastAPI errors: {"detail": "text"} or, for validation, {"detail": [{"msg": "..."}, ...]}
function errorText(detail, fallback) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg.replace(/^Value error, /, "")).join("; ");
  return fallback;
}

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, options);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = errorText((await res.json()).detail, detail);
    } catch {
      /* not JSON */
    }
    const error = new Error(`${res.status}: ${detail}`);
    error.status = res.status;
    throw error;
  }
  return res.status === 204 ? null : res.json();
}

const get = (path) => request(path);
const send = (method, path, body) =>
  request(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });

export const api = {
  deviceControl: (device, signal) => request(`/api/cameras/${encodeURIComponent(device)}/control`, {signal,cache:"no-store"}),
  saveDeviceControl: (device, settings) => request(`/api/cameras/${encodeURIComponent(device)}/control`, {
    method:"PUT", headers:{"Content-Type":"application/json","X-Camera-Action":"control"}, body:JSON.stringify(settings),
  }),
  deviceCommand: (device, action) => request(`/api/cameras/${encodeURIComponent(device)}/command`, {
    method:"POST", headers:{"Content-Type":"application/json","X-Camera-Action":"command"}, body:JSON.stringify({action}),
  }),
  curbsideImage: async (analysisId, signal) => {
    const response=await fetch(`${BASE}/api/parking/curbside/image.jpg?analysis_id=${encodeURIComponent(analysisId)}`,{signal,cache:"no-store"});
    if(!response.ok)throw new Error("Analyzed image unavailable. Refresh parking data to load the latest observation.");
    return response.blob();
  },
  layout: (signal) => request("/api/parking/layout", { signal, cache: "no-store" }),
  saveLayout: (config, image) => {
    const body = new FormData();
    body.append("config", JSON.stringify(config));
    if (image) body.append("image", image, "reference.jpg");
    return request("/api/parking/layout", { method: "PUT", body, headers: { "X-Camera-Action": "layout" } });
  },
  layoutImage: async (version, signal) => {
    const response = await fetch(`${BASE}/api/parking/layout/image.jpg?version=${encodeURIComponent(version)}`, { signal, cache: "no-store" });
    if (!response.ok) throw new Error("Reference image unavailable. Reload the layout.");
    return response.blob();
  },
  status: () => get("/api/parking/status"),
  sessions: (limit = 50) => get(`/api/sessions?limit=${limit}`),
  cars: (q = "") => get(`/api/cars${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  carHistory: (plate) => get(`/api/cars/${encodeURIComponent(plate)}/history`),
  parkingHistory: (filters, signal) => request(`/api/history?${new URLSearchParams(filters)}`, {signal, cache:"no-store"}),
  subscriptions: (q = "") => get(`/api/subscriptions${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  addSubscription: (data) => send("POST", "/api/subscriptions", data),
  deleteSubscription: (id) => send("DELETE", `/api/subscriptions/${id}`),
  releaseSlot: (slot, reason) =>
    send("POST", `/api/parking/slots/${slot}/release`, reason ? { reason } : undefined),
  cameraState: (device, signal) => request(`/api/cameras/${encodeURIComponent(device)}/state`, { signal, cache: "no-store" }),
  testCamera: (device, signal) => request(`/api/cameras/${encodeURIComponent(device)}/snapshot`, {
    method: "POST", signal, headers: { "X-Camera-Action": "snapshot" },
  }),
  analyzePhoto: (blob, requestId, signal) => {
    const body = new FormData();
    body.append("image", blob, `parking-${requestId}.jpg`);
    return request("/api/parking/check", { method: "POST", body, signal });
  },
  cameraImage: async (device, requestId, signal) => {
    const result = await fetch(`${BASE}/api/cameras/${encodeURIComponent(device)}/latest.jpg?request_id=${encodeURIComponent(requestId)}`,
      { signal, cache: "no-store" });
    if (!result.ok) {
      const error = new Error("Latest photo is not available yet.");
      error.status = result.status;
      throw error;
    }
    return result.blob();
  },
};

export function sessionType(s) {
  if (s.subscribed) return "Monthly";
  return s.is_parked ? "Parked" : "Stop";
}

// "2026-12-03" -> local date without a timezone shift
export function fmtDate(value) {
  if (!value) return "—";
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString([], {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

// Backend sends naive local times like "2026-12-03T10:15:00" (server clock).
export function fmtTime(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString([], {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtDuration(minutes) {
  if (minutes == null) return "—";
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}h ${m}m` : `${m}m`;
}

export function fmtMoney(amount) {
  return `$${Number(amount || 0).toFixed(2)}`;
}
