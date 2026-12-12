import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import RegionOverlay from "../components/RegionOverlay.jsx";
import CurbsideSettings, { CURB_DEFAULTS } from "../components/CurbsideSettings.jsx";

const DEFAULT_DEVICE = import.meta.env.VITE_CAMERA_ID || "garage-1";
function validate(points) {
  const turns = points.map((b, i) => {
    const a = points[(i+3)%4], c = points[(i+1)%4];
    return (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]);
  });
  const area = Math.abs(points.reduce((n,p,i) => n+p[0]*points[(i+1)%4][1]-points[(i+1)%4][0]*p[1], 0))/2;
  return area >= 0.0005 && (turns.every(n => n > 0.000001) || turns.every(n => n < -0.000001));
}

export default function ParkingConfig() {
  const [config, setConfig] = useState(null);
  const [regions, setRegions] = useState([]);
  const [source, setSource] = useState(null);
  const [selected, setSelected] = useState(null);
  const [draft, setDraft] = useState([]);
  const [drawing, setDrawing] = useState(false);
  const [redrawId, setRedrawId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const imageRef = useRef(null);
  const sourceRef = useRef(null);
  const alive = useRef(false);
  const draftsByMode = useRef({});
  const mode = config?.mode || "fixed";
  const curbside = {...CURB_DEFAULTS,...config?.curbside};
  const selectedRegion = regions.find(r => r.slot === selected);

  async function showImage(blob, changed = true, signal) {
    const url = URL.createObjectURL(blob);
    const image = new Image(); image.src = url;
    try { await image.decode(); } catch { URL.revokeObjectURL(url); throw new Error("Choose a valid JPEG, PNG or WebP image."); }
    if (!alive.current || signal?.aborted) { URL.revokeObjectURL(url); return; }
    if (image.width*image.height > 20000000 || blob.size > 10*1024*1024) {
      URL.revokeObjectURL(url); throw new Error("Use an image up to 10 MB and 20 megapixels.");
    }
    if (sourceRef.current) URL.revokeObjectURL(sourceRef.current.url);
    const next = { blob, url, width: image.width, height: image.height, changed };
    sourceRef.current = next; setSource(next);
    if (changed) { setDirty(true); setMessage("Reference changed. Check every region against the new image before saving."); }
  }

  useEffect(() => {
    alive.current = true;
    const controller = new AbortController();
    (async () => {
      try {
        const saved = await api.layout(controller.signal);
        if (controller.signal.aborted) return;
        setConfig(saved);
        setRegions(saved.configured ? saved.slots : []);
        draftsByMode.current[saved.mode || "fixed"] = saved.configured ? saved.slots : [];
        if (saved.configured) await showImage(await api.layoutImage(saved.version, controller.signal), false, controller.signal);
      } catch (e) { if (!controller.signal.aborted) setError(e.message); }
    })();
    return () => { alive.current = false; controller.abort(); if (sourceRef.current) URL.revokeObjectURL(sourceRef.current.url); sourceRef.current = null; };
  }, []);

  useEffect(() => {
    const warn = (event) => { if (dirty) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const change = (next) => { setRegions(next); setDirty(true); setMessage(""); setError(""); };
  const changeMode = (next) => {
    draftsByMode.current[mode]=regions;
    setConfig({...config,mode:next,curbside});
    setRegions(draftsByMode.current[next] || []);setSelected(null);setDrawing(false);setDraft([]);setDirty(true);setError("");setMessage("");
  };
  const loadCamera = async () => {
    setBusy(true); setError("");
    try {
      const state = await api.cameraState(config.device_id || DEFAULT_DEVICE);
      if (!state.latest_image) throw new Error("No saved camera photo. Open Overview and press Test camera first, or upload an image.");
      await showImage(await api.cameraImage(config.device_id || DEFAULT_DEVICE, state.latest_image.request_id));
    } catch (e) { if (alive.current) setError(e.message); }
    finally { if (alive.current) setBusy(false); }
  };

  const addPoint = (event) => {
    if (!drawing || !source || busy) return;
    const box = imageRef.current.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (event.clientX-box.left)/box.width));
    const y = Math.max(0, Math.min(1, (event.clientY-box.top)/box.height));
    const next = [...draft, [Number(x.toFixed(6)), Number(y.toFixed(6))]];
    if (next.length < 4) { setDraft(next); return; }
    if (!validate(next)) { setError("Click four corners around the boundary in clockwise or counterclockwise order. Avoid crossing edges."); setDraft([]); return; }
    const id = redrawId || Array.from({ length: 32 }, (_,i) => i+1).find(n => !regions.some(r => r.slot === n));
    change(redrawId ? regions.map(r => r.slot === id ? {...r,points:next} : r) : [...regions, { slot: id, name: mode==="curbside"?"Monitored curb":`P${id}`, points: next }]);
    setSelected(id); setDraft([]); setDrawing(false);
  };

  const save = async () => {
    setBusy(true); setError(""); setMessage("");
    try {
      const saved = await api.saveLayout({ version: config.version, name: config.name, device_id: config.device_id, slots: regions, mode, curbside:mode==="curbside"?curbside:null }, source.changed ? source.blob : null);
      if (!alive.current) return;
      setConfig(saved); setRegions(saved.slots); setDirty(false);
      sourceRef.current.changed = false;
      setMessage("Parking area saved. Capture a new photo and run Analyze AI to update occupancy.");
    } catch (e) { if (alive.current) setError(e.message); }
    finally { if (alive.current) setBusy(false); }
  };

  return <section className="parking-config-page">
    <div className="page-heading"><div><span className="eyebrow">CAMERA CALIBRATION</span><h2 className="page-title">Parking area</h2>
      <p>Draw each space on the photo. Horizontal, vertical and angled layouts use the same four-corner regions.</p></div><Link className="config-back" to="/">Back to overview</Link></div>
    {error && <div className="error" role="alert">{error}</div>}
    {message && <div className="notice" role="status">{message}</div>}
    {!config ? <p>Loading parking area…</p> : <>
      <div className="config-toolbar">
        <label>Parking mode<select aria-label="Parking mode" value={mode} disabled={busy} onChange={e=>changeMode(e.target.value)}><option value="fixed">Fixed parking spaces</option><option value="curbside" disabled={!Object.hasOwn(config,"mode")}>Curbside · find free gaps</option></select></label>
        <label>Area name<input aria-label="Area name" maxLength={100} value={config.name} disabled={busy} onChange={e => { setConfig({...config, name:e.target.value}); setDirty(true); }} /></label>
        <label>Camera ID<input aria-label="Camera ID" maxLength={64} value={config.device_id} disabled={busy} onChange={e => { setConfig({...config, device_id:e.target.value}); setDirty(true); }} /></label>
        <button onClick={loadCamera} disabled={busy || drawing}>Use latest camera photo</button>
        <label className={`config-upload ${busy || drawing ? "disabled" : ""}`}>Upload reference image<input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy || drawing} onChange={async e => {
          const file = e.target.files?.[0]; e.target.value = ""; if (!file) return;
          setBusy(true); setError(""); try { await showImage(file); } catch (err) { setError(err.message); } finally { if (alive.current) setBusy(false); }
        }} /></label>
      </div>
      {mode==="curbside" && <CurbsideSettings value={curbside} disabled={busy || drawing} onChange={value=>{setConfig({...config,curbside:value});setDirty(true);}}/>}
      <div className="config-workspace">
        <section className="config-canvas-panel">
          <div className="section-heading"><div><span className="eyebrow">REFERENCE IMAGE</span><h2>{mode==="curbside"?"Draw monitored curb strip":"Draw parking spaces"}</h2></div><span className="layout-count">{mode==="curbside"?`${regions.length} / 1 strip`:`${regions.length} / 32 spaces`}</span></div>
          <p className="config-help">{mode==="curbside"?"Draw the full strip once, not one region per car. Click A-left, A-right, B-right, B-left on the road plane. The gap search follows the A–B direction.":"Choose Add space, then click its four corners in order. Follow the parking footprint, including perspective. Names stay attached to their space IDs."}</p>
          <div className="config-canvas-stage">
            {source ? <div ref={imageRef} className={`config-image-wrap ${drawing ? "is-drawing" : ""}`} onClick={addPoint} data-testid="region-canvas">
              <img src={source.url} alt="Parking area reference for drawing spaces" draggable="false" />
              <RegionOverlay regions={regions} draft={draft} selected={selected} onSelect={!drawing ? setSelected : undefined} cornerLabels={mode==="curbside"?["A-left","A-right","B-right","B-left"]:null} />
            </div> : <div className="config-empty"><strong>Select your parking photo</strong><p>Use the camera's latest snapshot or upload a photo with the same framing.</p></div>}
          </div>
          <div className="config-draw-tools">
            <button disabled={!source || busy || drawing || regions.length >= (mode==="curbside"?1:32)} onClick={() => { setRedrawId(null); setDraft([]); setDrawing(true); setError(""); }}>{mode==="curbside"?"+ Draw curb strip":"+ Add space"}</button>
            {drawing && <><span>{mode==="curbside"?["A-left","A-right","B-right","B-left"][draft.length]:`Corner ${draft.length+1} of 4`}</span><button onClick={() => setDraft(draft.slice(0,-1))} disabled={!draft.length}>Undo corner</button><button onClick={() => { setDraft([]); setDrawing(false); }}>Cancel drawing</button></>}
            {source && <span className="config-image-size">{source.width} × {source.height}</span>}
          </div>
        </section>
        <aside className="config-sidebar">
          <h3>{mode==="curbside"?"Monitored curb":"Parking spaces"}</h3><p>{mode==="curbside"?"One strip covers the curb segment. Vehicle footprints and gaps are detected during analysis. This mode surveys gaps without opening parking billing sessions.":"Select a space to rename or redraw it. Regions must not overlap."}</p>
          <div className="config-region-list">{regions.map(region => <button className={selected === region.slot ? "active" : ""} key={region.slot} disabled={drawing || busy} onClick={() => setSelected(region.slot)}><span>{region.name}</span><small>{mode==="curbside"?"A → B":`ID ${region.slot}`}</small></button>)}
          {!regions.length && <p>{mode==="curbside"?"No curb strip drawn yet.":"No spaces drawn yet."}</p>}</div>
          {selectedRegion && <div className="config-region-edit"><label>{mode==="curbside"?"Strip name":"Space name"}<input aria-label={mode==="curbside"?"Strip name":"Space name"} maxLength={32} disabled={busy || drawing} value={selectedRegion.name} onChange={e => change(regions.map(r => r.slot === selected ? {...r,name:e.target.value} : r))} /></label>
            <button disabled={!source || busy || drawing} onClick={() => { setRedrawId(selected); setDraft([]); setDrawing(true); setError(""); }}>{mode==="curbside"?"Redraw strip":"Redraw space"}</button>
            <button className="danger" disabled={busy || drawing} onClick={() => { change(regions.filter(r => r.slot !== selected)); setSelected(null); }}>{mode==="curbside"?"Remove strip":"Remove space"}</button>
          </div>}
          <div className="config-save"><button disabled={busy || drawing || !source || !regions.length || !dirty} onClick={save}>{busy ? "Please wait…" : "Save parking area"}</button>
          <p>{dirty ? "Unsaved changes" : config.configured ? "Saved on backend" : "Default 4-space garage is active until you save."}</p></div>
          <p className="config-calibration-note">Keep the camera fixed after saving. If it moves, load a new reference and redraw the spaces. This deployment manages one active parking area.</p>
        </aside>
      </div>
    </>}
  </section>;
}
