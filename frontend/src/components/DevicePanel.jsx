import "./DevicePanel.css";
import { useEffect, useState } from "react";
import { api, fmtTime } from "../api.js";

const DEFAULT_DEVICE = import.meta.env.VITE_CAMERA_ID || "garage-1";
const FIELDS = [
  ["mq2_threshold_mv", "MQ-2 alarm threshold (ADC mV)",100,2400],
  ["hysteresis_mv", "Reset hysteresis (mV)",20,500],
  ["warmup_seconds", "Startup warm-up (seconds)",30,3600],
  ["trigger_seconds", "High reading hold (seconds)",1,30],
  ["clear_seconds", "Clear reading hold (seconds)",3,120],
];
const PCB_DEFAULTS = {temperature_threshold_c:60,temperature_hysteresis_c:5,float_wet_level:0,
  float_debounce_ms:1000,float_clear_ms:3000,servo_closed_angle:10,servo_raised_angle:100,servo_travel_ms:2000};
const PCB_FIELDS = [
  ["temperature_threshold_c","Temperature alarm (°C)",30,100,.5],
  ["temperature_hysteresis_c","Temperature reset hysteresis (°C)",1,20,.5],
  ["float_debounce_ms","Water input debounce (ms)",200,5000],
  ["float_clear_ms","Dry hold before gate reset (ms)",1000,30000],
  ["servo_closed_angle","Gate closed angle (degrees)",0,180],
  ["servo_raised_angle","Gate raised angle (degrees)",0,180],
  ["servo_travel_ms","Gate travel estimate (ms)",500,10000],
];
const GATE_LABELS = {unknown:"Unknown",raising:"Raising",closing:"Lowering",
  raised_assumed:"Raised (estimated)",closed_assumed:"Closed (estimated)",fault:"PWM fault"};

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
        setControl(result); setDraft(previous=>previous || {...PCB_DEFAULTS,...result.settings});setError("");setClock(Date.now());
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
  const pcb=control?.safety_version>=2 || reading?.hardware_profile==="pcb-v2.1.1-float";
  const alarm=reading?.sensor_alarm || reading?.test_alarm || reading?.flood_alarm || reading?.flood_test;
  const fire=reading?.sensor_alarm;
  const flood=reading?.flood_alarm;
  const buzzerEnabled=reading?.buzzer_enabled!==false;
  const lcdEnabled=reading?.lcd_enabled!==false;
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
    <div className="section-heading"><div><span className="eyebrow">DEVICE OPERATIONS</span><h2 id="device-heading">Fire, flood & automatic capture</h2><p>{!buzzerEnabled && !lcdEnabled?"Local sensing and gate control run on the device. Telegram alerts need Wi-Fi and the backend.":"Local sensing, LCD, buzzer and flood gate operate independently of cloud AI and Wi-Fi."}</p></div>
      <strong className="device-state">{stale?"Readings unavailable / stale":fire?(flood?"FIRE + FLOOD ALERT":"SMOKE / TEMPERATURE ALERT"):reading?.test_alarm?"TEST ALARM":reading?.flood_test?"FLOOD TEST":flood?"FLOOD ALERT":pcb && !reading?.temperature_valid?"Temperature sensor unavailable":reading?.warming_up?"MQ-2 warming up":"Monitoring"}</strong></div>
    {error && <p aria-live="polite" className="camera-error">{error}</p>}
    <div className="device-readings">
      <div><span>MQ-2</span><strong>{reading?`${reading.mq2_mv} mV`:"—"}</strong><small>ADC after voltage divider</small></div>
      {!pcb && reading?.mq135_mv!=null && <div><span>MQ-135 (legacy firmware)</span><strong>{reading.mq135_mv} mV</strong><small>Removed from the PCB float build</small></div>}
      <div><span>DS18B20 temperature</span><strong>{stale?"Unknown":reading?.temperature_valid?`${reading.temperature_c.toFixed(1)} °C`:"Sensor missing / invalid"}</strong><small>GPIO41 · temperature alarm also works during MQ warm-up</small></div>
      <div><span>Water input</span><strong>{stale || !reading?.float_ready?"Unknown":reading.float_wet?"Wet":"Dry"}</strong><small>GPIO42 · digital HIGH/LOW · raw level {reading?.float_level??"—"}</small></div>
      <div><span>Flood gate</span><strong>{stale?"Unknown":GATE_LABELS[reading?.gate_state] || "Unknown"}</strong><small>GPIO14 · command {reading?.gate_angle??"—"}° · no position feedback</small></div>
      <div><span>LCD 16×2</span><strong>{stale?"Unknown":!lcdEnabled?"Disabled":reading?.lcd_ok?"Connected":pcb?"Not detected":"Firmware update needed"}</strong><small>{!lcdEnabled?"Not used in the Telegram demo":"SDA21 / SCL47 · I²C backpack"}</small></div>
      <div><span>Buzzer</span><strong>{stale?"Unknown":!buzzerEnabled?"Disabled":reading?.silenced?"Silenced for up to 60 s":fire || reading?.test_alarm || (flood && (reading?.gate_state!=="raised_assumed" || !reading?.servo_ok))?"Alarm pattern active":"Idle"}</strong><small>{!buzzerEnabled?"Alerts use Telegram":"GPIO40 via transistor"} · {control?.telemetry_at?fmtTime(control.telemetry_at):"No telemetry received"}</small></div>
      <div><span>Telegram</span><strong>{control?.notification_status || "No alarm yet"}</strong><small>Deduplicated episodes; failed delivery retries while active.</small></div>
    </div>
    <div className="device-actions">
      <button type="button" disabled={disabled} onClick={()=>command("test_alarm")}>{buzzerEnabled?"Test alarm · 10 s":"Test fire · Telegram"}</button>
      {buzzerEnabled && <><button type="button" disabled={disabled} onClick={()=>command("silence")}>Silence · 60 s</button>
      <button type="button" disabled={disabled} onClick={()=>command("resume")}>Resume buzzer</button></>}
      <button type="button" disabled={disabled || !pcb || !reading?.servo_ok} onClick={()=>command("test_flood")}>{buzzerEnabled?"Test flood · moves gate":"Test flood · Telegram + gate"}</button>
      <button type="button" disabled={disabled || !pcb || !reading?.servo_ok || !reading?.float_ready || reading?.float_wet || flood || reading?.flood_test} onClick={()=>command("reset_gate")}>Lower gate · dry only</button>
      <span>{control?.last_command?`${control.last_command.action}: ${control.last_command.status}${control.last_command.reason?` — ${control.last_command.reason}`:""}`:""}</span>
    </div>
    <p className="camera-action-note">{buzzerEnabled?"Fire never raises the flood gate. Flood sound stops after the configured raising time; the gate stays raised until a dry-only reset. Positions are timed estimates. Test flood simulates water for 10 seconds and moves the gate.":"Fire never raises the flood gate. Tests simulate an alert for 10 seconds and send a labelled Telegram message. Test flood also moves the gate, which stays raised until a dry-only reset. Positions are timed estimates."}</p>
    {!pcb && <p className="camera-action-note">Upload the PCB float / LCD firmware to enable DS18B20, flood and gate controls. Existing camera capture stays available.</p>}
    {draft && <form className="device-settings" onSubmit={save}>
      <div className="device-schedule">
        <label className="device-toggle"><input type="checkbox" checked={draft.auto_capture} onChange={e=>change("auto_capture",e.target.checked)} />Automatic capture</label>
        <label>Every (seconds)<input type="number" required min="15" max="3600" value={draft.interval_seconds} onChange={e=>change("interval_seconds",Number(e.target.value))}/></label>
        <label>Capture mode<select value={draft.capture_mode} onChange={e=>change("capture_mode",e.target.value)}><option value="analysis">Photo + AI + parking update</option><option value="snapshot">Photo only</option></select></label>
        <span>Running: {control.settings.auto_capture?`${control.settings.interval_seconds} s · ${control.settings.capture_mode}`:"Off"}</span>
      </div>
      <p className="camera-action-note">Default interval: 60 seconds. Photo + AI uses the configured provider on each scan. Missed or busy intervals are skipped. Manual Test camera and Analyze AI remain available.</p>
      {control.schedule_error && <p role="alert" className="camera-error">{control.schedule_error}</p>}
      <details><summary>Sensor thresholds & warm-up</summary><div className="device-thresholds">{[...FIELDS,...(!pcb && reading?.mq135_mv!=null?[["mq135_threshold_mv","MQ-135 legacy threshold (mV)",100,2400]]:[]),...PCB_FIELDS].map(([key,label,min,max,step=1])=><label key={key}>{label}<input type="number" required min={min} max={max} step={step} value={draft[key]} onChange={e=>change(key,Number(e.target.value))}/></label>)}
        <label>Water alarm input level<select aria-label="Water alarm input level" value={draft.float_wet_level} onChange={e=>change("float_wet_level",Number(e.target.value))}><option value={0}>LOW · wet input</option><option value={1}>HIGH · wet input</option></select></label></div>
        <p className="camera-action-note">These are demonstration thresholds, not calibrated ppm or confirmed fire detection. Set above stable clean-air readings. Startup delay does not replace the sensor manufacturer's conditioning period.</p></details>
      <p className="camera-action-note">Verify the water input with known dry and wet samples. A red resistive probe connected directly to GPIO42 provides only a digital experiment: it must cross the input threshold to change state. Changing servo angles can move the gate immediately: calibrate with its linkage disconnected. A missing DS18B20 is reported as a fault and cannot clear an existing fire alarm.</p>
      <div className="device-actions"><button type="submit" disabled={busy}>Save device settings</button><span>{!control.safety_supported?"Sensor configuration pending firmware update":configApplied?"Sensor settings acknowledged by device":"Waiting for device configuration acknowledgement"}</span></div>
    </form>}
    {notice && <p role="status" className="device-notice">{notice}</p>}
    {control?.events?.length>0 && <details><summary>Recent alarm events</summary><ul>{control.events.map(e=><li key={e.id}>{fmtTime(e.at)} — {e.kind.replaceAll("_"," ")}</li>)}</ul></details>}
  </section>;
}
