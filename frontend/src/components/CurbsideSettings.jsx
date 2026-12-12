import "./Curbside.css";
export const CURB_DEFAULTS={length_m:null,vehicle_length_m:4.5,clearance_m:.5,include_end_gaps:true};

export default function CurbsideSettings({value,onChange,disabled}) {
  const settings={...CURB_DEFAULTS,...value};
  const number=(key,event)=>onChange({...settings,[key]:event.target.value===""?null:Number(event.target.value)});
  return <section className="curbside-settings" aria-labelledby="curbside-calibration-title">
    <div><span className="eyebrow">PARALLEL PARKING · NO FIXED SPACES</span><h3 id="curbside-calibration-title">Curbside gap calibration</h3>
      <p>Draw one straight, planar strip: <strong>A-left → A-right → B-right → B-left</strong>. A and B are the two ends along the curb. Include the full parking width, not moving traffic.</p></div>
    <div className="curbside-setting-fields">
      <label>Measured curb length A–B (m, optional)<input aria-label="Measured curb length" type="number" min="0.11" max="1000" step="0.1" value={settings.length_m??""} onChange={e=>number("length_m",e)} disabled={disabled} placeholder="Enter a ground measurement" /></label>
      <label>Target vehicle length (m)<input aria-label="Target vehicle length" type="number" min="1" max="20" step="0.1" value={settings.vehicle_length_m??""} onChange={e=>number("vehicle_length_m",e)} disabled={disabled}/></label>
      <label>Clearance at each end (m)<input aria-label="Clearance at each end" type="number" min="0" max="5" step="0.1" value={settings.clearance_m??""} onChange={e=>number("clearance_m",e)} disabled={disabled}/></label>
      <label className="curbside-checkbox"><input type="checkbox" checked={settings.include_end_gaps} onChange={e=>onChange({...settings,include_end_gaps:e.target.checked})} disabled={disabled}/>Include gaps at the two monitored ends</label>
    </div>
    <p className="curbside-calibration-explanation">Without a ground measurement, gaps are shown as a percentage of the monitored curb. Metres, suitability and vehicle capacity require calibration. Keep the camera fixed and the strip boundaries on the road surface.</p>
  </section>;
}
