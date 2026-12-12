import "./DevicePanel.css";
import { useEffect, useState } from "react";
import { api, fmtTime } from "../api.js";

const DEFAULT_DEVICE = import.meta.env.VITE_CAMERA_ID || "garage-1";
const FIELDS = [
  ["mq2_threshold_mv", "MQ-2 alarm threshold (ADC mV)",100,2400],
  ["mq135_threshold_mv", "MQ-135 alarm threshold (ADC mV)",100,2400],
  ["hysteresis_mv", "Reset hysteresis (mV)",20,500],
  ["warmup_seconds", "Startup warm-up (seconds)",30,3600],
  ["trigger_seconds", "High reading hold (seconds)",1,30],
  ["clear_seconds", "Clear reading hold (seconds)",3,120],
];

export default function DevicePanel({ deviceId = DEFAULT_DEVICE }) {
  const [control,setControl] = useState(null);
  const [draft,setDraft] = useState(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  const [clock,setClock] = useState(Date.now());
  useEffect(()=>{
    const abort = new AbortController();
    let timer;
    const poll = async()=>{
      const child = new AbortController();
      const cancel = ()=>child.abort();
      abort.signal.addEventListener("abort",cancel,{once:true});
      const timeout = setTimeout(cancel,8000);
      try {
        const result=await api.deviceControl(deviceId,child.signal);
        if (abort.signal.aborted) return;
        setControl(result); setDraft(previous=>previous || result.settings);setError("");setClock(Date.now());
      } catch(e) {
        if(!abort.signal.aborted) {setError(e.status===404?"Deploy the updated backend to enable device controls.":"Device controls unavailable. Sensor readings may be stale.");setClock(Date.now());}
      } finally {
        clearTimeout(timeout);abort.signal.removeEventListener("abort",cancel);
        if(!abort.signal.aborted) timer=setTimeout(poll,3000);
      }
    };
    poll();return ()=>{abort.abort();clearTimeout(timer);};
  },[deviceId]);
  const reading=control?.telemetry;
  const stale=!control?.connected || !control?.telemetry_at || clock-new Date(control.telemetry_at).getTime()>15000 || Boolean(error);
  const alarm=reading?.sensor_alarm || reading?.test_alarm;
  const configApplied=reading?.config_version===control?.version;
  const disabled=busy || !control?.connected || !control?.safety_supported || stale;
  const change=(key,value)=>{setDraft({...draft,[key]:value});setNotice("");};
  const command=async(action)=>{
    setBusy(true);setNotice("");
    try {await api.deviceCommand(deviceId,action);setNotice("Command sent. Wait for the device acknowledgement and fresh telemetry.");}
    catch(e){setNotice(`Command not confirmed: ${e.message}`);}
    finally{setBusy(false);}
  };
  const save=async(e)=>{
    e.preventDefault();setBusy(true);setNotice("");
    try {const saved=await api.saveDeviceControl(deviceId,draft);setControl(saved);setDraft(saved.settings);setNotice(saved.settings.auto_capture?"Saved. Automatic capture waits one full interval before its next request.":"Saved. Automatic capture is stopped; a request already in progress can finish.");}
    catch(e){setNotice(`Settings not saved: ${e.message}`);}
    finally{setBusy(false);}
  };
  return <section className={`device-panel ${alarm && !stale?"device-panel-alarm":""}`} aria-labelledby="device-heading">
    <div className="section-heading"><div><span className="eyebrow">DEVICE OPERATIONS</span><h2 id="device-heading">Smoke, gas & automatic capture</h2><p>Local buzzer works independently of cloud AI and Wi-Fi.</p></div>
      <strong className="device-state">{stale?"Readings unavailable / stale":reading?.sensor_alarm?"SMOKE / GAS ALARM":reading?.test_alarm?"TEST ALARM":reading?.warming_up?"Sensors warming up":"Monitoring"}</strong></div>
    {error && <p aria-live="polite" className="camera-error">{error}</p>}
    <div className="device-readings">
      <div><span>MQ-2</span><strong>{reading?`${reading.mq2_mv} mV`:"—"}</strong><small>ADC after voltage divider</small></div>
      <div><span>MQ-135</span><strong>{reading?`${reading.mq135_mv} mV`:"—"}</strong><small>ADC after voltage divider</small></div>
      <div><span>Buzzer</span><strong>{stale?"Unknown":reading?.silenced?"Silenced for up to 60 s":alarm?"Alarm pattern active":"Idle"}</strong><small>{control?.telemetry_at?fmtTime(control.telemetry_at):"No telemetry received"}</small></div>
      <div><span>Telegram</span><strong>{control?.notification_status || "No alarm yet"}</strong><small>Deduplicated episodes; failed delivery retries while active.</small></div>
    </div>
    <div className="device-actions">
      <button type="button" disabled={disabled} onClick={()=>command("test_alarm")}>Test alarm · 10 s</button>
      <button type="button" disabled={disabled} onClick={()=>command("silence")}>Silence · 60 s</button>
      <button type="button" disabled={disabled} onClick={()=>command("resume")}>Resume buzzer</button>
      <span>{control?.last_command?`${control.last_command.action}: ${control.last_command.status}`:""}</span>
    </div>
    {!control?.safety_supported && control?.connected && <p className="camera-action-note">Upload the new MQ-2 / MQ-135 firmware to enable telemetry and alarm controls.</p>}
    {draft && <form className="device-settings" onSubmit={save}>
      <div className="device-schedule">
        <label className="device-toggle"><input type="checkbox" checked={draft.auto_capture} onChange={e=>change("auto_capture",e.target.checked)} />Automatic capture</label>
        <label>Every (seconds)<input type="number" required min="15" max="3600" value={draft.interval_seconds} onChange={e=>change("interval_seconds",Number(e.target.value))}/></label>
        <label>Capture mode<select value={draft.capture_mode} onChange={e=>change("capture_mode",e.target.value)}><option value="analysis">Photo + AI + parking update</option><option value="snapshot">Photo only</option></select></label>
        <span>Running: {control.settings.auto_capture?`${control.settings.interval_seconds} s · ${control.settings.capture_mode}`:"Off"}</span>
      </div>
      <p className="camera-action-note">Default interval: 60 seconds. Photo + AI uses the configured provider on each scan. Missed or busy intervals are skipped. Manual Test camera and Analyze AI remain available.</p>
      {control.schedule_error && <p role="alert" className="camera-error">{control.schedule_error}</p>}
      <details><summary>Sensor thresholds & warm-up</summary><div className="device-thresholds">{FIELDS.map(([key,label,min,max])=><label key={key}>{label}<input type="number" required min={min} max={max} value={draft[key]} onChange={e=>change(key,Number(e.target.value))}/></label>)}</div>
        <p className="camera-action-note">These are demonstration thresholds, not calibrated ppm or confirmed fire detection. Set above stable clean-air readings. Startup delay does not replace the sensor manufacturer's conditioning period.</p></details>
      <div className="device-actions"><button type="submit" disabled={busy}>Save device settings</button><span>{!control.safety_supported?"Sensor configuration pending firmware update":configApplied?"Sensor settings acknowledged by device":"Waiting for device configuration acknowledgement"}</span></div>
    </form>}
    {notice && <p role="status" className="device-notice">{notice}</p>}
    {control?.events?.length>0 && <details><summary>Recent alarm events</summary><ul>{control.events.map(e=><li key={e.id}>{fmtTime(e.at)} — {e.kind.replaceAll("_"," ")}</li>)}</ul></details>}
  </section>;
}
