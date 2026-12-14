import { Link } from "react-router-dom";
import { fmtDuration, fmtMoney, fmtTime } from "../api.js";
import SlotCard from "./SlotCard.jsx";

function slotBeaconState(slot) {
  if (!slot || slot.occupied == null) return "idle";
  if (!slot.occupied && slot.blocker) return "blocked";
  if (!slot.occupied) return "free";
  if (!slot.plate) return "unknown";
  if (slot.subscribed) return "monthly";
  return slot.is_parked ? "parked" : "stop";
}

export default function ParkingScene3D({ slots, onRelease, busySlot }) {
  const activeSlots = slots.filter((s) => s.occupied || s.blocker);

  return (
    <div className="garage-model">
      {/* Overhead sensor gantry aligned 1-to-1 with the 4 bays */}
      <div className="garage-overhead" aria-hidden="true">
        {slots.map((s) => (
          <div key={s.slot} className={`overhead-bay bay-${slotBeaconState(s)}`}>
            <span className="overhead-tag">P{s.slot}</span>
            <span className="overhead-led" />
          </div>
        ))}
      </div>

      {/* 4-column physical garage layout (always 1x4 on desktop & mobile) */}
      <div className="garage">
        {slots.map((slot) => (
          <SlotCard
            key={slot.slot}
            slot={slot}
            onRelease={onRelease}
            busy={busySlot === slot.slot}
          />
        ))}
      </div>

      {/* Continuous red entry carpet at the front */}
      <div className="garage-driveway" aria-hidden="true">
        <span>ENTRY LANE</span>
        <span className="driveway-arrows">› › ›</span>
        <span>AIoT SMART GARAGE</span>
        <span className="driveway-arrows">‹ ‹ ‹</span>
        <span>EXIT LANE</span>
      </div>

      {/* Mobile-only readable details strip beneath the 1x4 garage */}
      {activeSlots.length > 0 && (
        <div className="mobile-slot-details">
          {activeSlots.map((slot) => {
            const kind = !slot.occupied && slot.blocker
              ? "blocked"
              : !slot.plate
                ? "stop"
                : slot.subscribed
                  ? "monthly"
                  : slot.is_parked
                    ? "parked"
                    : "stop";
            const label = !slot.occupied && slot.blocker
              ? "BLOCKED"
              : !slot.plate
                ? "CHECK"
                : kind.toUpperCase();

            return (
              <div key={slot.slot} className={`mobile-detail-card detail-${kind}`}>
                <div className="mobile-detail-head">
                  <div className="mobile-detail-id">
                    <span className="mobile-slot-pill">Slot {slot.slot}</span>
                    {slot.plate ? (
                      <Link className="plate" to={`/history/${encodeURIComponent(slot.plate)}`}>
                        {slot.plate}
                      </Link>
                    ) : slot.occupied ? (
                      <span className="plate plate-unknown">Plate unreadable</span>
                    ) : (
                      <span className="mobile-blocker-title">{slot.blocker}</span>
                    )}
                  </div>
                  <span className={`badge badge-${kind}`}>{label}</span>
                </div>

                {slot.occupied && slot.plate && (
                  <dl className="mobile-detail-meta">
                    <div>
                      <dt>In</dt>
                      <dd>{fmtTime(slot.entered_at)}</dd>
                    </div>
                    <div>
                      <dt>Time</dt>
                      <dd>{fmtDuration(slot.elapsed_minutes)}</dd>
                    </div>
                    <div>
                      <dt>Fee</dt>
                      <dd className="money">{slot.subscribed ? "Monthly pass" : fmtMoney(slot.current_fee)}</dd>
                    </div>
                  </dl>
                )}

                {slot.occupied && slot.blocker && (
                  <div className="blocker-note">🚧 {slot.blocker}</div>
                )}

                {onRelease && (
                  <button
                    className="danger mobile-release-btn"
                    disabled={busySlot === slot.slot}
                    onClick={() => onRelease(slot)}
                  >
                    {busySlot === slot.slot ? "Releasing…" : "Release slot"}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
