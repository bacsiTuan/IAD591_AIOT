import { Link } from "react-router-dom";
import { fmtDuration, fmtMoney, fmtTime } from "../api.js";

const CAR_PALETTES = {
  1: { body: "#dce6f0", shade: "#8ba0b5", trim: "#4d6175", roof: "#f1f6fb" },
  2: { body: "#3b82f6", shade: "#1d4ed8", trim: "#1e3a8a", roof: "#60a5fa" },
  3: { body: "#d9a441", shade: "#9a6c1b", trim: "#5c3f0c", roof: "#f0c76e" },
  4: { body: "#10b981", shade: "#047857", trim: "#064e3b", roof: "#34d399" },
};

function Vehicle3D({ slotNumber, statusKind }) {
  const palette = CAR_PALETTES[slotNumber] || CAR_PALETTES[1];
  const isStop = statusKind === "stop";
  return (
    <div className={`car-3d ${isStop ? "is-idling" : ""}`} aria-hidden="true">
      {/* Ground contact shadow */}
      <div className="car-3d-layer car-shadow" />
      {/* Headlight beams & taillight glow on asphalt */}
      <div className="car-3d-layer car-lights">
        <span className="headlight left" />
        <span className="headlight right" />
        <span className="taillight left" />
        <span className="taillight right" />
      </div>
      {/* Four 3D rubber wheels */}
      <div className="car-3d-layer car-wheels">
        <span className="wheel fl" />
        <span className="wheel fr" />
        <span className="wheel rl" />
        <span className="wheel rr" />
      </div>
      {/* Sculpted Lower Chassis / Body */}
      <div className="car-3d-layer car-body">
        <svg viewBox="0 0 120 210" className="car-svg" fill="none">
          <defs>
            <linearGradient id={`carGrad-${slotNumber}`} x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor={palette.roof} />
              <stop offset="48%" stopColor={palette.body} />
              <stop offset="100%" stopColor={palette.shade} />
            </linearGradient>
          </defs>
          {/* Side mirrors */}
          <rect x="7" y="128" width="12" height="10" rx="4" fill={palette.trim} />
          <rect x="101" y="128" width="12" height="10" rx="4" fill={palette.trim} />
          {/* Main chassis */}
          <rect x="15" y="12" width="90" height="186" rx="28" fill={`url(#carGrad-${slotNumber})`} stroke={palette.trim} strokeWidth="2.5" />
          {/* Hood & trunk sculpt lines */}
          <path d="M30 140 Q60 148 90 140" stroke={palette.shade} strokeWidth="2" opacity="0.65" />
          <path d="M32 178 L88 178" stroke={palette.shade} strokeWidth="1.5" opacity="0.5" />
          <path d="M34 32 L86 32" stroke={palette.shade} strokeWidth="1.5" opacity="0.55" />
          {/* Headlights facing front/bottom toward driveway */}
          <path d="M22 183 Q33 192 44 189" stroke="#fef9c3" strokeWidth="4.5" strokeLinecap="round" />
          <path d="M76 189 Q87 192 98 183" stroke="#fef9c3" strokeWidth="4.5" strokeLinecap="round" />
          {/* Rear brake lights */}
          <path d="M24 18 Q35 14 45 18" stroke="#ef4444" strokeWidth="3.5" strokeLinecap="round" />
          <path d="M75 18 Q85 14 96 18" stroke="#ef4444" strokeWidth="3.5" strokeLinecap="round" />
        </svg>
      </div>
      {/* Elevated Tinted Glass Cabin */}
      <div className="car-3d-layer car-cabin">
        <svg viewBox="0 0 120 210" className="car-svg" fill="none">
          <rect x="24" y="42" width="72" height="106" rx="18" fill="#0f1e2e" stroke="#334c66" strokeWidth="2" />
          {/* Front windshield reflection */}
          <path d="M30 122 L90 122 L84 142 L36 142 Z" fill="#1e3b56" />
          <path d="M36 126 L56 126 L46 139 L34 139 Z" fill="#68a7d8" opacity="0.35" />
          {/* Rear window */}
          <path d="M34 46 L86 46 L82 62 L38 62 Z" fill="#172d44" />
        </svg>
      </div>
      {/* Elevated Glossy Roof */}
      <div className="car-3d-layer car-roof">
        <svg viewBox="0 0 120 210" className="car-svg" fill="none">
          <rect x="30" y="62" width="60" height="62" rx="12" fill={palette.roof} stroke={palette.body} strokeWidth="1.5" />
          <rect x="36" y="69" width="48" height="44" rx="8" fill={palette.body} opacity="0.4" />
          <ellipse cx="60" cy="70" rx="3" ry="5" fill={palette.trim} />
        </svg>
      </div>
    </div>
  );
}

function Blocker3D() {
  return (
    <div className="blocker-3d" aria-hidden="true">
      <div className="blocker-shadow" />
      <div className="cone-3d cone-left">
        <span className="cone-base" />
        <span className="cone-mid" />
        <span className="cone-tip" />
      </div>
      <div className="cone-3d cone-right">
        <span className="cone-base" />
        <span className="cone-mid" />
        <span className="cone-tip" />
      </div>
      <div className="barrier-3d">
        <div className="barrier-bar" />
        <div className="barrier-beacon" />
      </div>
    </div>
  );
}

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
    return (
      <div className="slot slot-loading">
        <div className="wheel-stop" aria-hidden="true" />
        <div className="bay-stencil" aria-hidden="true">0{slot.slot}</div>
        <div className="slot-hud">
          <div className="slot-number">Slot {slot.slot}</div>
          <div className="slot-empty">—</div>
          <span className="small">Awaiting status</span>
        </div>
      </div>
    );
  }

  if (!slot.occupied && slot.blocker) {
    return (
      <div className="slot slot-blocked">
        <div className="wheel-stop" aria-hidden="true" />
        <div className="bay-stencil" aria-hidden="true">0{slot.slot}</div>
        <div className="slot-stage">
          <Blocker3D />
        </div>
        <div className="slot-hud">
          <div className="slot-hud-top">
            <div className="slot-number">Slot {slot.slot}</div>
            <span className="badge badge-blocked">BLOCKED</span>
          </div>
          <div className="blocker-text">{slot.blocker}</div>
          <ReleaseButton slot={slot} onRelease={onRelease} busy={busy} />
        </div>
      </div>
    );
  }

  if (!slot.occupied) {
    return (
      <div className="slot slot-free">
        <div className="wheel-stop" aria-hidden="true" />
        <div className="bay-stencil" aria-hidden="true">0{slot.slot}</div>
        <div className="slot-stage">
          <div className="free-target-3d" aria-hidden="true">
            <span className="target-ring" />
            <span className="target-p">P</span>
          </div>
        </div>
        <div className="slot-hud">
          <div className="slot-hud-top">
            <div className="slot-number">Slot {slot.slot}</div>
            <span className="badge badge-free">READY</span>
          </div>
          <div className="slot-empty">FREE</div>
        </div>
      </div>
    );
  }

  if (!slot.plate) {
    return (
      <div className="slot slot-unknown">
        <div className="wheel-stop" aria-hidden="true" />
        <div className="bay-stencil" aria-hidden="true">0{slot.slot}</div>
        <div className="slot-stage">
          <Vehicle3D slotNumber={slot.slot} statusKind="unknown" />
        </div>
        <div className="slot-hud">
          <div className="slot-hud-top">
            <div className="slot-number">Slot {slot.slot}</div>
            <span className="badge badge-stop">CHECK</span>
          </div>
          <div className="plate plate-unknown">Plate unreadable</div>
          <BlockerNote blocker={slot.blocker} />
          <ReleaseButton slot={slot} onRelease={onRelease} busy={busy} />
        </div>
      </div>
    );
  }

  const kind = slot.subscribed ? "monthly" : slot.is_parked ? "parked" : "stop";
  return (
    <div className={`slot slot-${kind}`}>
      <div className="wheel-stop" aria-hidden="true" />
      <div className="bay-stencil" aria-hidden="true">0{slot.slot}</div>
      <div className="slot-stage">
        <Vehicle3D slotNumber={slot.slot} statusKind={kind} />
      </div>
      <div className="slot-hud">
        <div className="slot-hud-top">
          <div className="slot-number">Slot {slot.slot}</div>
          <span className={`badge badge-${kind}`}>{kind.toUpperCase()}</span>
        </div>
        <Link className="plate" to={`/history/${encodeURIComponent(slot.plate)}`}>
          {slot.plate}
        </Link>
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
    </div>
  );
}
