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
      {notice && <div className="notice">{notice}</div>}

      <div className="garage">
        {(status?.slots ?? EMPTY_SLOTS).map((slot) => (
          <SlotCard
            key={slot.slot}
            slot={slot}
            onRelease={status ? release : undefined}
            busy={busySlot === slot.slot}
          />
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
    </section>
  );
}
