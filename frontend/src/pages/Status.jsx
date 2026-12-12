import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtDuration, fmtMoney, fmtTime, sessionType } from "../api.js";
import ParkingScene3D from "../components/ParkingScene3D.jsx";
import CameraPanel from "../components/CameraPanel.jsx";
import ConfiguredParkingModel from "../components/ConfiguredParkingModel.jsx";

const REFRESH_MS = 15000;
const EMPTY_SLOTS = [1, 2, 3, 4].map((n) => ({ slot: n, occupied: null }));

export default function Status() {
  const [status, setStatus] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [error, setError] = useState("");
  const loadSequence = useRef(0);

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current;
    try {
      const [s, recent] = await Promise.all([api.status(), api.sessions(15)]);
      if (sequence !== loadSequence.current) return false;
      setStatus(s);
      setSessions(recent);
      setError("");
      return true;
    } catch (e) {
      if (sequence !== loadSequence.current) return false;
      setError(`Cannot reach API (${e.message})`);
      return false;
    }
  }, []);

  const [busySlot, setBusySlot] = useState(null);
  const [notice, setNotice] = useState("");

  const release = useCallback(
    async (slot) => {
      const what = slot.plate
        ? `end ${slot.plate}'s parking session now (bill: ${
            slot.subscribed ? "monthly pass, no charge" : fmtMoney(slot.current_fee)
          })`
        : slot.occupied
          ? "clear the car with an unreadable plate"
          : `clear "${slot.blocker}"`;
      const reason = window.prompt(
        `Release slot ${slot.slot}?\n\nThis will ${what} and mark the slot available. ` +
          "Telegram gets the \"car left\" and \"slot available\" messages.\n\nReason (optional):",
        ""
      );
      if (reason === null) return; // cancelled
      setBusySlot(slot.slot);
      setNotice("");
      try {
        const r = await api.releaseSlot(slot.slot, reason.trim());
        const bills = r.left.map((c) => `${c.plate} billed ${fmtMoney(c.amount)}`).join(", ");
        setNotice(`Slot ${r.slot} released${bills ? ` — ${bills}` : ""}.`);
        await load();
      } catch (e) {
        setError(`Could not release slot ${slot.slot} (${e.message})`);
      } finally {
        setBusySlot(null);
      }
    },
    [load]
  );

  useEffect(() => {
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const slots = status?.slots ?? EMPTY_SLOTS;

  return (
    <section className="dashboard-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">PARKING OPERATIONS</span>
          <h2 className="page-title">Parking overview</h2>
          <p>Real-time ESP32 camera feed, AI vision detection, and interactive 3D garage bay model.</p>
        </div>
        <button className="refresh-button" onClick={load}>
          <span aria-hidden="true">↻</span> Refresh data
        </button>
      </div>

      <div className="summary">
        <div className="stat stat-occupied">
          <span>Occupied</span>
          <strong>{status ? status.occupied_count : "—"}</strong>
          <small>vehicles in the garage</small>
        </div>
        <div className="stat stat-available">
          <span>Available</span>
          <strong>{status ? status.free_count : "—"}</strong>
          <small>spaces ready to park</small>
        </div>
        <div className={`stat ${status?.blocked_count > 0 ? "stat-blocked" : ""}`}>
          <span>Blocked</span>
          <strong>{status ? status.blocked_count : "—"}</strong>
          <small>spaces needing attention</small>
        </div>
        <div className="stat stat-updated">
          <span>Last analysis</span>
          <strong className="small">{status?.updated_at ? fmtTime(status.updated_at) : "No analysis yet"}</strong>
          <small>latest processed parking scan</small>
        </div>
      </div>

      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}

      <div className="dashboard-workspace">
        <CameraPanel key={status?.layout?.device_id || import.meta.env.VITE_CAMERA_ID || "garage-1"} deviceId={status?.layout?.device_id} onAnalysisComplete={load} />

        <section className="layout-panel" aria-labelledby="layout-heading">
          <div className="section-heading">
            <div>
              <span className="eyebrow">3D DIGITAL TWIN</span>
              <h2 id="layout-heading">Parking layout</h2>
              <p>Interactive 3D view synced with the latest AI occupancy scan.</p>
            </div>
            <span className="layout-count">{slots.length} parking spaces</span>
          </div>

          {status?.layout?.configured ? <ConfiguredParkingModel slots={slots} layout={status.layout} onRelease={release} busySlot={busySlot} /> : <ParkingScene3D
            slots={slots}
            onRelease={status ? release : undefined}
            busySlot={busySlot}
          />}
          <Link className="configure-area-link" to="/configuration">Configure parking area ↗</Link>

          <div className="layout-legend">
            <span><i className="legend-available" />Available</span>
            <span><i className="legend-parked" />Parked</span>
            <span><i className="legend-stop" />Short stop</span>
            <span><i className="legend-blocked" />Blocked</span>
            <span><i className="legend-monthly" />Monthly pass</span>
          </div>
        </section>
      </div>

      <section className="activity-panel" aria-labelledby="activity-heading">
        <div className="section-heading">
          <div>
            <span className="eyebrow">PARKING SESSIONS</span>
            <h2 id="activity-heading">Latest activity</h2>
          </div>
          <Link to="/history">View history <span aria-hidden="true">↗</span></Link>
        </div>
        <div className="activity-table-scroll">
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
                  <td>
                    {s.status === "active" ? <em>still here</em> : fmtTime(s.exited_at)}
                    {s.released_manually && <span className="manual-tag"> (manual)</span>}
                  </td>
                  <td>{fmtDuration(s.duration_minutes)}</td>
                  <td>{sessionType(s)}</td>
                  <td className="money">{fmtMoney(s.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}
