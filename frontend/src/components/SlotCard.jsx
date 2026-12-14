import { Link } from "react-router-dom";
import { fmtDuration, fmtMoney, fmtTime } from "../api.js";

const CAR_PALETTES = {
  1: { body: "#e8eff6", mid: "#cbd8e6", shade: "#7c92a8", trim: "#3c5064", roof: "#ffffff" },
  2: { body: "#3b82f6", mid: "#2563eb", shade: "#1d4ed8", trim: "#172554", roof: "#93c5fd" },
  3: { body: "#eab308", mid: "#ca8a04", shade: "#854d0e", trim: "#422006", roof: "#fef08a" },
  4: { body: "#10b981", mid: "#059669", shade: "#047857", trim: "#064e3b", roof: "#6ee7b7" },
};

function Vehicle25D({ slotNumber, statusKind }) {
  const p = CAR_PALETTES[slotNumber] || CAR_PALETTES[1];
  const isStop = statusKind === "stop";
  return (
    <div className={`car-visual ${isStop ? "is-idling" : ""}`} aria-hidden="true">
      <div className="car-headlight-cone left" />
      <div className="car-headlight-cone right" />
      <svg viewBox="0 0 124 204" className="car-svg-25d" fill="none">
        <defs>
          <linearGradient id={`bodyGrad-${slotNumber}`} x1="0.15" y1="0" x2="0.85" y2="1">
            <stop offset="0%" stopColor={p.body} />
            <stop offset="55%" stopColor={p.mid} />
            <stop offset="100%" stopColor={p.shade} />
          </linearGradient>
          <linearGradient id={`roofGrad-${slotNumber}`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={p.roof} />
            <stop offset="100%" stopColor={p.body} />
          </linearGradient>
          <filter id={`carDrop-${slotNumber}`} x="-20%" y="-15%" width="140%" height="140%">
            <feDropShadow dx="0" dy="10" stdDeviation="6" floodColor="#020813" floodOpacity="0.65" />
          </filter>
        </defs>

        <g filter={`url(#carDrop-${slotNumber})`}>
          {/* 4 protruding dark rubber wheels */}
          <rect x="9" y="28" width="12" height="28" rx="5" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />
          <rect x="103" y="28" width="12" height="28" rx="5" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />
          <rect x="9" y="138" width="12" height="28" rx="5" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />
          <rect x="103" y="138" width="12" height="28" rx="5" fill="#0f172a" stroke="#334155" strokeWidth="1.5" />

          {/* Side mirrors */}
          <rect x="7" y="122" width="13" height="10" rx="4" fill={p.trim} />
          <rect x="104" y="122" width="13" height="10" rx="4" fill={p.trim} />

          {/* Main sculpted car body */}
          <rect x="16" y="12" width="92" height="180" rx="28" fill={`url(#bodyGrad-${slotNumber})`} stroke={p.trim} strokeWidth="2.5" />

          {/* Hood & trunk sculpt lines */}
          <path d="M28 144 Q62 152 96 144" stroke={p.shade} strokeWidth="2" opacity="0.65" />
          <path d="M35 174 L89 174" stroke={p.shade} strokeWidth="1.6" opacity="0.55" />
          <path d="M35 28 L89 28" stroke={p.shade} strokeWidth="1.6" opacity="0.5" />

          {/* Panoramic cabin glass */}
          <rect x="25" y="42" width="74" height="102" rx="18" fill="#0f1e2e" stroke="#28425c" strokeWidth="2" />
          {/* Front windshield + glare */}
          <path d="M31 118 L93 118 L87 139 L37 139 Z" fill="#1e3c5a" />
          <path d="M38 122 L61 122 L49 136 L36 136 Z" fill="#7dd3fc" opacity="0.35" />
          {/* Rear window */}
          <path d="M35 46 L89 46 L84 62 L40 62 Z" fill="#162d44" />

          {/* Raised glossy roof */}
          <rect x="31" y="61" width="62" height="58" rx="12" fill={`url(#roofGrad-${slotNumber})`} stroke={p.shade} strokeWidth="1.5" />
          <rect x="37" y="68" width="50" height="40" rx="8" fill={p.mid} opacity="0.22" />
          {/* Shark-fin antenna */}
          <ellipse cx="62" cy="70" rx="3.2" ry="5.5" fill={p.trim} />

          {/* Bright front headlights */}
          <path d="M23 179 Q34 189 46 185" stroke="#fef9c3" strokeWidth="5" strokeLinecap="round" />
          <path d="M78 185 Q90 189 101 179" stroke="#fef9c3" strokeWidth="5" strokeLinecap="round" />
          {/* Rear red brake lights */}
          <path d="M24 17 Q35 13 46 17" stroke="#ef4444" strokeWidth="4" strokeLinecap="round" />
          <path d="M78 17 Q89 13 100 17" stroke="#ef4444" strokeWidth="4" strokeLinecap="round" />
        </g>
      </svg>
    </div>
  );
}

function Blocker25D() {
  return (
    <div className="blocker-visual" aria-hidden="true">
      <svg viewBox="0 0 120 110" className="blocker-svg-25d" fill="none">
        <defs>
          <filter id="blockDrop" x="-20%" y="-20%" width="140%" height="150%">
            <feDropShadow dx="0" dy="8" stdDeviation="5" floodColor="#000" floodOpacity="0.55" />
          </filter>
        </defs>
        <g filter="url(#blockDrop)">
          {/* Left traffic cone */}
          <rect x="14" y="64" width="26" height="22" rx="6" fill="#ea580c" stroke="#9a3412" strokeWidth="2" />
          <circle cx="27" cy="74" r="7" fill="#fff7ed" stroke="#f97316" strokeWidth="2" />
          <circle cx="27" cy="74" r="3.5" fill="#fb923c" />
          {/* Right traffic cone */}
          <rect x="80" y="64" width="26" height="22" rx="6" fill="#ea580c" stroke="#9a3412" strokeWidth="2" />
          <circle cx="93" cy="74" r="7" fill="#fff7ed" stroke="#f97316" strokeWidth="2" />
          <circle cx="93" cy="74" r="3.5" fill="#fb923c" />
          {/* Hazard barricade bar */}
          <rect x="10" y="34" width="100" height="24" rx="6" fill="#facc15" stroke="#713f12" strokeWidth="2.5" />
          <path d="M24 34 L12 58 M46 34 L34 58 M68 34 L56 58 M90 34 L78 58 M108 38 L98 58" stroke="#111827" strokeWidth="9" />
          {/* Warning beacon */}
          <circle cx="60" cy="24" r="8" fill="#ef4444" stroke="#fecaca" strokeWidth="2.5" />
        </g>
      </svg>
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
          <Blocker25D />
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
          <div className="free-target-visual" aria-hidden="true">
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
          <Vehicle25D slotNumber={slot.slot} statusKind="unknown" />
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
        <Vehicle25D slotNumber={slot.slot} statusKind={kind} />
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
