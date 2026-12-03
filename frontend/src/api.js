const BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");

async function get(path) {
  const res = await fetch(`${BASE}${path}`);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      /* not JSON */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json();
}

export const api = {
  status: () => get("/api/parking/status"),
  sessions: (limit = 50) => get(`/api/sessions?limit=${limit}`),
  cars: (q = "") => get(`/api/cars${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  carHistory: (plate) => get(`/api/cars/${encodeURIComponent(plate)}/history`),
};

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
