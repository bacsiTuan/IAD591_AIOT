import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";

// Local YYYY-MM-DD (toISOString would shift to UTC)
function isoDate(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// A one-month pass: today up to the day before the same date next month.
function defaultDates() {
  const start = new Date();
  const end = new Date(start.getFullYear(), start.getMonth() + 1, start.getDate() - 1);
  return { start_date: isoDate(start), end_date: isoDate(end) };
}

const EMPTY_FORM = { plate: "", owner_name: "", note: "" };

const STATE_LABEL = { active: "Active", upcoming: "Upcoming", expired: "Expired" };

export default function Subscriptions() {
  const [items, setItems] = useState([]);
  const [query, setQuery] = useState("");
  const [form, setForm] = useState({ ...EMPTY_FORM, ...defaultDates() });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (q) => {
    try {
      setItems(await api.subscriptions(q));
      setError("");
    } catch (e) {
      setError(`Cannot load monthly passes (${e.message})`);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => load(query.trim()), 250);
    return () => clearTimeout(t);
  }, [query, load]);

  const update = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }));

  async function handleAdd(e) {
    e.preventDefault();
    setSaving(true);
    setMessage("");
    try {
      const sub = await api.addSubscription({
        plate: form.plate,
        owner_name: form.owner_name || null,
        start_date: form.start_date,
        end_date: form.end_date,
        note: form.note || null,
      });
      setMessage(`Added monthly pass for ${sub.plate}.`);
      setForm({ ...EMPTY_FORM, ...defaultDates() });
      setError("");
      await load(query.trim());
    } catch (err) {
      setError(`Cannot add pass (${err.message})`);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(sub) {
    if (!window.confirm(`Remove the monthly pass for ${sub.plate} (${fmtDate(sub.start_date)} – ${fmtDate(sub.end_date)})?`)) {
      return;
    }
    try {
      await api.deleteSubscription(sub.id);
      setMessage(`Removed monthly pass for ${sub.plate}.`);
      setError("");
      await load(query.trim());
    } catch (err) {
      setError(`Cannot remove pass (${err.message})`);
    }
  }

  return (
    <section className="history">
      <div className="panel">
        <h2>Add monthly pass</h2>
        <p className="muted small">
          Cars with a pass that covers today are not billed. Start and end dates are both included.
        </p>
        <form className="pass-form" onSubmit={handleAdd}>
          <label>
            Plate *
            <input required value={form.plate} onChange={update("plate")} placeholder="30A-123.45" />
          </label>
          <label>
            Owner
            <input value={form.owner_name} onChange={update("owner_name")} placeholder="optional" />
          </label>
          <div className="pass-dates">
            <label>
              Start date *
              <input type="date" required value={form.start_date} onChange={update("start_date")} />
            </label>
            <label>
              End date *
              <input
                type="date"
                required
                min={form.start_date}
                value={form.end_date}
                onChange={update("end_date")}
              />
            </label>
          </div>
          <label>
            Note
            <input value={form.note} onChange={update("note")} placeholder="optional" />
          </label>
          <button type="submit" className="primary" disabled={saving}>
            {saving ? "Saving…" : "Add pass"}
          </button>
        </form>
        {message && <div className="notice">{message}</div>}
        {error && <div className="error">{error}</div>}
      </div>

      <div className="panel">
        <h2>Monthly passes</h2>
        <input
          type="search"
          placeholder="Search plate…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Plate</th>
              <th>Owner</th>
              <th>Valid</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  No monthly passes
                </td>
              </tr>
            )}
            {items.map((s) => (
              <tr key={s.id}>
                <td>
                  <strong>{s.plate}</strong>
                  {s.note && <div className="muted small">{s.note}</div>}
                </td>
                <td>{s.owner_name || <span className="muted">—</span>}</td>
                <td>
                  {fmtDate(s.start_date)} – {fmtDate(s.end_date)}
                </td>
                <td>
                  <span className={`badge badge-${s.state}`}>{STATE_LABEL[s.state] || s.state}</span>
                </td>
                <td>
                  <button className="danger" onClick={() => handleDelete(s)}>
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </div>
    </section>
  );
}
