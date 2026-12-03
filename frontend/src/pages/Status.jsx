import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtDuration, fmtMoney, fmtTime, sessionType } from "../api.js";
import SlotCard from "../components/SlotCard.jsx";

const REFRESH_MS = 15000;
const EMPTY_SLOTS = [1, 2, 3, 4].map((n) => ({ slot: n, occupied: false }));

export default function Status() {
  const [status, setStatus] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [s, recent] = await Promise.all([api.status(), api.sessions(15)]);
      setStatus(s);
      setSessions(recent);
      setError("");
    } catch (e) {
      setError(`Cannot reach API (${e.message})`);
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  return (
    <section>
      <div className="summary">
        <div className="stat">
          <span>Occupied</span>
          <strong>{status ? status.occupied_count : "—"}</strong>
        </div>
        <div className="stat">
          <span>Free</span>
          <strong>{status ? status.free_count : "—"}</strong>
        </div>
        {status?.blocked_count > 0 && (
          <div className="stat stat-blocked">
            <span>Blocked</span>
            <strong>{status.blocked_count}</strong>
          </div>
        )}
        <div className="stat">
          <span>Last scan</span>
          <strong className="small">{status ? fmtTime(status.updated_at) : "—"}</strong>
        </div>
        <button onClick={load}>Refresh</button>
      </div>

      {error && <div className="error">{error}</div>}

      <div className="garage">
        {(status?.slots ?? EMPTY_SLOTS).map((slot) => (
          <SlotCard key={slot.slot} slot={slot} />
        ))}
      </div>

      <h2>Latest activity</h2>
      <table>
        <thead>
          <tr>
            <th>Plate</th>
            <th>Slot</th>
            <th>In</th>
            <th>Out</th>
            <th>Duration</th>
            <th>Type</th>
            <th>Bill</th>
          </tr>
        </thead>
        <tbody>
          {sessions.length === 0 && (
            <tr>
              <td colSpan={7} className="muted">
                No activity yet
              </td>
            </tr>
          )}
          {sessions.map((s) => (
            <tr key={s.id}>
              <td>
                <Link to={`/history/${encodeURIComponent(s.plate)}`}>{s.plate}</Link>
              </td>
              <td>{s.slot}</td>
              <td>{fmtTime(s.entered_at)}</td>
              <td>{s.status === "active" ? <em>still here</em> : fmtTime(s.exited_at)}</td>
              <td>{fmtDuration(s.duration_minutes)}</td>
              <td>{sessionType(s)}</td>
              <td className="money">{fmtMoney(s.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
