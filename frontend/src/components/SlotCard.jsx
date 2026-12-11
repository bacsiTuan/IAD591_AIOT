import { Link } from "react-router-dom";
import { fmtDuration, fmtMoney, fmtTime } from "../api.js";

function BlockerNote({ blocker }) {
  return blocker ? <div className="blocker-note">🚧 {blocker}</div> : null;
}

function ReleaseButton({ slot, onRelease, busy }) {
  if (!onRelease) return null;
  return (
    <button className="danger release-btn" disabled={busy} onClick={() => onRelease(slot)}>
      {busy ? "Releasing…" : "Release slot"}
    </button>
  );
}

export default function SlotCard({ slot, onRelease, busy = false }) {
  if (slot.occupied == null) {
    return <div className="slot slot-loading"><div className="slot-number">Slot {slot.slot}</div><div className="slot-empty">—</div><span className="small">Awaiting status</span></div>;
  }
  if (!slot.occupied && slot.blocker) {
    return (
      <div className="slot slot-blocked">
        <div className="slot-number">Slot {slot.slot}</div>
        <div className="car">🚧</div>
        <span className="badge badge-blocked">BLOCKED</span>
        <div className="blocker-text">{slot.blocker}</div>
        <ReleaseButton slot={slot} onRelease={onRelease} busy={busy} />
      </div>
    );
  }

  if (!slot.occupied) {
    return (
      <div className="slot slot-free">
        <div className="slot-number">Slot {slot.slot}</div>
        <div className="slot-empty">FREE</div>
      </div>
    );
  }

  if (!slot.plate) {
    return (
      <div className="slot slot-unknown">
        <div className="slot-number">Slot {slot.slot}</div>
        <div className="car">🚗</div>
        <div className="plate plate-unknown">Plate unreadable</div>
        <BlockerNote blocker={slot.blocker} />
        <ReleaseButton slot={slot} onRelease={onRelease} busy={busy} />
      </div>
    );
  }

  const kind = slot.subscribed ? "monthly" : slot.is_parked ? "parked" : "stop";
  return (
    <div className={`slot slot-${kind}`}>
      <div className="slot-number">Slot {slot.slot}</div>
      <div className="car">🚗</div>
      <Link className="plate" to={`/history/${encodeURIComponent(slot.plate)}`}>
        {slot.plate}
      </Link>
      <span className={`badge badge-${kind}`}>{kind.toUpperCase()}</span>
      <dl>
        <dt>In</dt>
        <dd>{fmtTime(slot.entered_at)}</dd>
        <dt>Time</dt>
        <dd>{fmtDuration(slot.elapsed_minutes)}</dd>
        <dt>Fee so far</dt>
        <dd className="money">{slot.subscribed ? "Monthly pass" : fmtMoney(slot.current_fee)}</dd>
      </dl>
      <BlockerNote blocker={slot.blocker} />
      <ReleaseButton slot={slot} onRelease={onRelease} busy={busy} />
    </div>
  );
}
