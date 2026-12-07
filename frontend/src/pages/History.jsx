import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, fmtDuration, fmtMoney, fmtTime, sessionType } from "../api.js";

export default function History() {
  const { plate } = useParams();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [cars, setCars] = useState([]);
  const [history, setHistory] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const t = setTimeout(() => {
      api
        .cars(query.trim())
        .then((data) => {
          setCars(data);
          setError("");
        })
        .catch((e) => setError(`Cannot load cars (${e.message})`));
    }, 250);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    if (!plate) {
      setHistory(null);
      return;
    }
    api
      .carHistory(plate)
      .then(setHistory)
      .catch((e) => {
        setHistory(null);
        setError(`Cannot load history for ${plate} (${e.message})`);
      });
  }, [plate]);

  return (
    <section className="history">
      <div className="panel">
        <h2>Cars</h2>
        <input
          type="search"
          placeholder="Search plate…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {error && <div className="error">{error}</div>}
        <table>
          <thead>
            <tr>
              <th>Plate</th>
              <th>Visits</th>
              <th>Total time</th>
              <th>Total bill</th>
              <th>Last seen</th>
            </tr>
          </thead>
          <tbody>
            {cars.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  No cars found
                </td>
              </tr>
            )}
            {cars.map((c) => (
              <tr
                key={c.plate}
                className={`clickable ${c.plate === plate ? "selected" : ""}`}
                onClick={() => navigate(`/history/${encodeURIComponent(c.plate)}`)}
              >
                <td>
                  {c.plate} {c.is_here && <span className="badge badge-parked">HERE</span>}
                </td>
                <td>{c.visits}</td>
                <td>{fmtDuration(c.total_minutes)}</td>
                <td className="money">{fmtMoney(c.total_amount)}</td>
                <td>{fmtTime(c.last_seen_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        {!history && <p className="muted">Select a car to see its parking history.</p>}
        {history && (
          <>
            <h2>
              {history.plate}{" "}
              <Link className="small" to="/history">
                clear
              </Link>
            </h2>
            <div className="summary">
              <div className="stat">
                <span>Visits</span>
                <strong>{history.visits}</strong>
              </div>
              <div className="stat">
                <span>Total time</span>
                <strong>{fmtDuration(history.total_minutes)}</strong>
              </div>
              <div className="stat">
                <span>Total bill</span>
                <strong>{fmtMoney(history.total_amount)}</strong>
              </div>
            </div>
            <table>
              <thead>
                <tr>
                  <th>In</th>
                  <th>Out</th>
                  <th>Slot</th>
                  <th>Duration</th>
                  <th>Type</th>
                  <th>Bill</th>
                </tr>
              </thead>
              <tbody>
                {history.sessions.map((s) => (
                  <tr key={s.id}>
                    <td>{fmtTime(s.entered_at)}</td>
                    <td>
                      {s.status === "active" ? <em>still here</em> : fmtTime(s.exited_at)}
                      {s.released_manually && <span className="manual-tag"> (manual)</span>}
                    </td>
                    <td>{s.slot}</td>
                    <td>{fmtDuration(s.duration_minutes)}</td>
                    <td>{sessionType(s)}</td>
                    <td className="money">{fmtMoney(s.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </section>
  );
}
