import { Link } from "react-router-dom";
import { fmtDuration, fmtMoney, fmtTime } from "../api.js";

export default function SlotCard({ slot }) {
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
      </div>
    );
  }

  return (
    <div className={`slot ${slot.is_parked ? "slot-parked" : "slot-stop"}`}>
      <div className="slot-number">Slot {slot.slot}</div>
      <div className="car">🚗</div>
      <Link className="plate" to={`/history/${encodeURIComponent(slot.plate)}`}>
        {slot.plate}
      </Link>
      <span className={`badge ${slot.is_parked ? "badge-parked" : "badge-stop"}`}>
        {slot.is_parked ? "PARKED" : "STOP"}
      </span>
      <dl>
        <dt>In</dt>
        <dd>{fmtTime(slot.entered_at)}</dd>
        <dt>Time</dt>
        <dd>{fmtDuration(slot.elapsed_minutes)}</dd>
        <dt>Fee so far</dt>
        <dd className="money">{fmtMoney(slot.current_fee)}</dd>
      </dl>
    </div>
  );
}
