import { useEffect, useRef, useState } from "react";
import SlotCard from "./SlotCard.jsx";
import { slotKind } from "../three/parkingGeometry.js";
import "./ConfiguredParkingModel.css";

function statusLabel(slot) {
  if (slot.status_label) return slot.status_label;
  return slot.occupied == null ? "Awaiting analysis" : slot.occupied ? slot.plate || "Plate unreadable" : slot.blocker ? "Blocked" : "Available";
}

function FlatMap({ slots, layout, selected, onSelect }) {
  return <svg className="configured-map" viewBox="0 0 1000 1000" preserveAspectRatio="none" style={{aspectRatio:`${layout.image_width}/${layout.image_height}`}} aria-label="Parking map fallback">
      {slots.map(slot => {
        const region = layout.slots.find(r => r.slot === slot.slot);
        if (!region?.points) return null;
        const x = region.points.reduce((n,p) => n+p[0],0)/4*1000;
        const y = region.points.reduce((n,p) => n+p[1],0)/4*1000;
        const label = statusLabel(slot);
        const kind = slot.occupied ? "occupied" : slot.blocker ? "blocked" : "free";
        return <g key={slot.slot} className={`map-space ${kind} state-${slotKind(slot)} ${selected === slot.slot ? "selected" : ""}`} onClick={() => onSelect(slot.slot)}>
          <polygon points={region.points.map(([px,py]) => `${px*1000},${py*1000}`).join(" ")} />
          <text x={x} y={y-12} textAnchor="middle">{region.name}</text>
          <text className="map-space-status" x={x} y={y+21} textAnchor="middle">{label}</text>
        </g>;
      })}
  </svg>;
}

export default function ConfiguredParkingModel({ slots, layout, onRelease, busySlot, renderDetails, summaryLabel, geometryNote }) {
  const [selected,setSelected]=useState(null);
  const [ready,setReady]=useState(false);
  const [error,setError]=useState("");
  const [view,setView]=useState("perspective");
  const host=useRef(null),scene=useRef(null),data=useRef(null);
  const current=slots.find(s=>s.slot===selected) || slots[0];
  data.current={layout,slots,selected:current?.slot};

  useEffect(()=>{
    let disposed=false;
    import("../three/parkingScene.js").then(({createParkingScene})=>{
      if(disposed || !host.current)return;
      const failure=(message)=>{
        if(disposed)return;
        scene.current?.dispose();scene.current=null;setReady(false);setError(message);
      };
      try {
        scene.current=createParkingScene(host.current,setSelected,failure);
        const next=data.current;
        scene.current.update(next.layout,next.slots,next.selected);
        setReady(true);
      } catch {
        failure("3D graphics are unavailable in this browser. You can still use the parking map and space details.");
      }
    }).catch(()=>{if(!disposed)setError("The 3D viewer could not load. Refresh the page to retry.");});
    return ()=>{disposed=true;scene.current?.dispose();scene.current=null;};
  },[]);

  useEffect(()=>{
    if(scene.current)scene.current.update(layout,slots,current?.slot);
  },[layout,slots,current?.slot]);

  const changeView=(next)=>{setView(next);scene.current?.setView(next);};
  const vehicles=slots.filter(s=>s.occupied).length;
  return <div className="configured-model parking3d-model" role="group" aria-label="Configured parking map">
    <div className="parking3d-toolbar">
      <div><span className="parking3d-mode">3D FLOOR PLAN</span><span className="parking3d-count">{summaryLabel || `${slots.length} spaces · ${vehicles} ${vehicles===1?"vehicle":"vehicles"}`}</span></div>
      <div className="parking3d-view-buttons" aria-label="3D camera views">
        <button onClick={()=>changeView("perspective")} disabled={!ready} aria-pressed={view==="perspective"}>3D view</button>
        <button onClick={()=>changeView("top")} disabled={!ready} aria-pressed={view==="top"}>Top view</button>
        <button onClick={()=>changeView(view)} disabled={!ready}>Reset view</button>
      </div>
    </div>
    {error ? <><p className="parking3d-fallback" role="status">{error}</p><FlatMap slots={slots} layout={layout} selected={current?.slot} onSelect={setSelected} /></>
      : <div className="parking3d-viewport" ref={host} aria-busy={!ready}>
        {!ready && <div className="parking3d-loading">Preparing 3D parking layout…</div>}
        <span className="parking3d-viewport-label">{layout.name}</span>
        <span className="parking3d-gesture">Drag to orbit · Scroll / pinch to zoom</span>
      </div>}
    <p className="configured-map-hint">{geometryNote || "Position, footprint and vehicle axis follow the drawn regions. Scale and vehicle direction are illustrative."}</p>
    <div className="parking3d-space-list" aria-label="Select parking space">
      {layout.slots.map(region=>{
        const slot=slots.find(s=>s.slot===region.slot) || {slot:region.slot,occupied:null};
        return <button key={region.slot} className={`parking3d-space-option state-${slotKind(slot)}`} aria-label={`${region.name}: ${statusLabel(slot)}`}
          aria-pressed={current?.slot===slot.slot} onClick={()=>setSelected(slot.slot)}>
          <span className="parking3d-status-dot"/><strong>{region.name}</strong><span>{statusLabel(slot)}</span>
        </button>;
      })}
    </div>
    {current && <div className="configured-slot-detail"><h3>{current.name || layout.slots.find(r=>r.slot===current.slot)?.name || `P${current.slot}`}</h3>{renderDetails?renderDetails(current):<SlotCard slot={current} onRelease={onRelease} busy={busySlot===current.slot} />}</div>}
  </div>;
}
