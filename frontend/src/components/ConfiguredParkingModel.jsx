import { useState } from "react";
import SlotCard from "./SlotCard.jsx";

export default function ConfiguredParkingModel({ slots, layout, onRelease, busySlot }) {
  const [selected, setSelected] = useState(null);
  const current = slots.find(s => s.slot === selected) || slots[0];
  return <div className="configured-model">
    <svg className="configured-map" viewBox="0 0 1000 1000" preserveAspectRatio="none" style={{aspectRatio:`${layout.image_width}/${layout.image_height}`}} role="group" aria-label="Configured parking map">
      {slots.map(slot => {
        const region = layout.slots.find(r => r.slot === slot.slot);
        if (!region?.points) return null;
        const x = region.points.reduce((n,p) => n+p[0],0)/4*1000;
        const y = region.points.reduce((n,p) => n+p[1],0)/4*1000;
        const label = slot.occupied ? slot.plate || "Plate unreadable" : slot.blocker ? "Blocked" : "Available";
        const kind = slot.occupied ? "occupied" : slot.blocker ? "blocked" : "free";
        return <g key={slot.slot} role="button" tabIndex={0} aria-label={`${region.name}: ${label}`} className={`map-space ${kind} ${current?.slot === slot.slot ? "selected" : ""}`}
          onClick={() => setSelected(slot.slot)} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(slot.slot); } }}>
          <polygon points={region.points.map(([px,py]) => `${px*1000},${py*1000}`).join(" ")} />
          <text x={x} y={y-12} textAnchor="middle">{region.name}</text>
          <text className="map-space-status" x={x} y={y+21} textAnchor="middle">{label}</text>
        </g>;
      })}
    </svg>
    <p className="configured-map-hint">Select a space for vehicle and session details. Position follows your camera calibration.</p>
    {current && <div className="configured-slot-detail"><h3>{current.name || `P${current.slot}`}</h3><SlotCard slot={current} onRelease={onRelease} busy={busySlot === current.slot} /></div>}
  </div>;
}
