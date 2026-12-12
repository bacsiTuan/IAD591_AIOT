import { useRef, useState } from "react";
import SlotCard from "./SlotCard.jsx";

const PRESETS = [
  { id: "front", label: "Front 3D", tiltX: 48, rotZ: 0, zoom: 0.96 },
  { id: "iso", label: "3D Isometric", tiltX: 38, rotZ: -5, zoom: 0.94 },
  { id: "top", label: "Top-Down", tiltX: 0, rotZ: 0, zoom: 0.96 },
];
const DEFAULT_PRESET = PRESETS[0];

function slotBeaconState(slot) {
  if (!slot || slot.occupied == null) return "idle";
  if (!slot.occupied && slot.blocker) return "blocked";
  if (!slot.occupied) return "free";
  if (!slot.plate) return "unknown";
  if (slot.subscribed) return "monthly";
  return slot.is_parked ? "parked" : "stop";
}

export default function ParkingScene3D({ slots, onRelease, busySlot }) {
  const [preset, setPreset] = useState(DEFAULT_PRESET.id);
  const [camera, setCamera] = useState({
    tiltX: DEFAULT_PRESET.tiltX,
    rotZ: DEFAULT_PRESET.rotZ,
    zoom: DEFAULT_PRESET.zoom,
  });
  const [dragging, setDragging] = useState(false);
  const dragStart = useRef(null);

  const selectPreset = (p) => {
    setPreset(p.id);
    setCamera({ tiltX: p.tiltX, rotZ: p.rotZ, zoom: p.zoom });
  };

  const handlePointerDown = (e) => {
    if (e.target.closest("button, a")) return;
    dragStart.current = {
      x: e.clientX,
      y: e.clientY,
      tiltX: camera.tiltX,
      rotZ: camera.rotZ,
    };
    setDragging(true);
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };

  const handlePointerMove = (e) => {
    if (!dragStart.current) return;
    const dx = e.clientX - dragStart.current.x;
    const dy = e.clientY - dragStart.current.y;
    const nextTiltX = Math.max(0, Math.min(62, dragStart.current.tiltX - dy * 0.28));
    const nextRotZ = Math.max(-28, Math.min(28, dragStart.current.rotZ + dx * 0.22));
    setPreset("custom");
    setCamera((c) => ({ ...c, tiltX: nextTiltX, rotZ: nextRotZ }));
  };

  const handlePointerUp = () => {
    dragStart.current = null;
    setDragging(false);
  };

  const isFlat = camera.tiltX < 4 && Math.abs(camera.rotZ) < 2;

  return (
    <div className="scene-3d-wrapper">
      <div className="scene-3d-toolbar">
        <div className="scene-3d-presets" role="group" aria-label="3D view angle">
          {PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`scene-btn ${preset === p.id ? "is-active" : ""}`}
              onClick={() => selectPreset(p)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="scene-3d-hint">
          <span className="live-dot" aria-hidden="true" />
          <span>Drag stage to orbit · {Math.round(camera.tiltX)}° tilt</span>
        </div>
      </div>

      <div
        className={`garage-3d-viewport ${dragging ? "is-dragging" : ""} ${isFlat ? "is-flat" : ""}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
      >
        <div className="garage-ambient-glow" aria-hidden="true" />
        <div
          className="garage-3d-stage"
          style={{
            transform: `perspective(1450px) rotateX(${camera.tiltX}deg) rotateZ(${camera.rotZ}deg) scale(${camera.zoom})`,
          }}
        >
          {/* 3D Back Structural Wall & Overhead Ultrasonic/Vision Gantry */}
          <div className="garage-wall-back" aria-hidden="true">
            <div className="wall-gantry">
              {slots.map((s) => (
                <div key={s.slot} className={`gantry-pod pod-${slotBeaconState(s)}`}>
                  <span className="gantry-tag">P{s.slot}</span>
                  <span className="gantry-led" />
                  <span className="gantry-cone" />
                </div>
              ))}
            </div>
          </div>

          {/* 3D Floor Slab Sides for realistic depth */}
          <div className="garage-slab-edge garage-slab-front" aria-hidden="true" />
          <div className="garage-slab-edge garage-slab-left" aria-hidden="true" />
          <div className="garage-slab-edge garage-slab-right" aria-hidden="true" />

          {/* Main 4-bay Garage Grid */}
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

          {/* 3D Red Entry Driveway & Animated Lane Chevrons */}
          <div className="garage-driveway" aria-hidden="true">
            <div className="driveway-stripe" />
            <div className="driveway-label">
              <span>ENTRY LANE</span>
              <span className="driveway-chevrons">› › ›</span>
              <span>AIoT SMART GARAGE</span>
              <span className="driveway-chevrons">‹ ‹ ‹</span>
              <span>EXIT LANE</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
