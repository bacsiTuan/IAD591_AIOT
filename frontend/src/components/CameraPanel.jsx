import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtTime } from "../api.js";

const DEFAULT_DEVICE = import.meta.env.VITE_CAMERA_ID || "garage-1";
const ERRORS = {
  device_capture_failed: "The camera could not take a photo. Please try again.",
  image_timeout: "The camera did not send its photo in time.",
  image_storage_unavailable: "The photo arrived, but could not be saved. Please try again.",
  invalid_image: "The camera sent an invalid image.",
  image_too_large: "The photo exceeds the camera upload limit.",
};

function CameraIcon({ className = "", size = 24 }) {
  return <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M8 5.5 9.5 3h5L16 5.5h3A2.5 2.5 0 0 1 21.5 8v10a2.5 2.5 0 0 1-2.5 2.5H5A2.5 2.5 0 0 1 2.5 18V8A2.5 2.5 0 0 1 5 5.5Z" stroke="currentColor" strokeWidth="1.6"/>
    <circle cx="12" cy="12.5" r="4" stroke="currentColor" strokeWidth="1.6"/>
  </svg>;
}

export default function CameraPanel({ onAnalysisComplete, deviceId = DEFAULT_DEVICE, analysisMode="fixed" }) {
  const DEVICE = deviceId;
  const [camera, setCamera] = useState(null);
  const [photo, setPhoto] = useState(null);
  const [dimensions, setDimensions] = useState("");
  const [busy, setBusy] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [photoError, setPhotoError] = useState("");
  const [reachable, setReachable] = useState(false);
  const [loading, setLoading] = useState(true);
  const mounted = useRef(false);
  const active = useRef(null);
  const photoRef = useRef(null);
  const wake = useRef(null);
  const captureController = useRef(null);
  const analysisController = useRef(null);
  const analysisActive = useRef(false);
  const pending = useRef(false);

  const testCamera = useCallback(async () => {
    if (active.current || analysisActive.current || !camera?.connected || camera.pending) return;
    active.current = { id: null, started: Date.now() };
    setBusy(true);
    setError("");
    setMessage("Sending a capture command…");
    const controller = new AbortController();
    captureController.current = controller;
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const result = await api.testCamera(DEVICE, controller.signal);
      if (!mounted.current) return;
      active.current = { id: result.request_id, started: Date.now() };
      setMessage("Camera is taking a photo…");
      wake.current?.();
    } catch (err) {
      if (!mounted.current) return;
      active.current = null;
      setBusy(false);
      setMessage("");
      setError(err.status === 409 ? "A photo is already in progress. Please wait."
        : err.status === 404 ? "The camera disconnected. Wait for it to reconnect."
          : "The capture command could not be confirmed. Check camera status before trying again.");
    } finally {
      clearTimeout(timeout);
    }
  }, [camera]);

  const analyzePhoto = async () => {
    const selected = photoRef.current;
    if (!selected?.blob || analysisActive.current || active.current || camera?.pending) return;
    analysisActive.current = true;
    setAnalyzing(true);
    setError("");
    setMessage("Analyzing the displayed photo…");
    const controller = new AbortController();
    analysisController.current = controller;
    const timeout = setTimeout(() => controller.abort(), 240000);
    try {
      const analysis = await api.analyzePhoto(selected.blob, selected.request_id, controller.signal);
      if (!mounted.current) return;
      const refreshed = await onAnalysisComplete?.();
      if (!mounted.current) return;
      setMessage(refreshed === false
        ? "Analysis saved. Refresh data to load the updated parking layout."
        : analysis.mode==="curbside" ? "Curbside analysis complete. Observed gaps and 3D view updated." : "AI analysis complete. Parking layout updated.");
    } catch (err) {
      if (!mounted.current) return;
      setMessage("");
      setError(err.status === 502
        ? "AI analysis failed. The previous parking status is kept. Please try again."
        : "Analysis could not be confirmed. Refresh data to check parking status before trying again.");
      // An interrupted response may still have committed; read status without retrying the scan.
      await onAnalysisComplete?.();
    } finally {
      clearTimeout(timeout);
      analysisActive.current = false;
      if (mounted.current) {
        setAnalyzing(false);
        wake.current?.();
      }
    }
  };

  useEffect(() => {
    mounted.current = true;
    const controller = new AbortController();
    let timer;
    let running = false;
    let rerun = false;

    const poll = async () => {
      clearTimeout(timer);
      if (running) { rerun = true; return; }
      running = true;
      const pollController = new AbortController();
      const abort = () => pollController.abort();
      controller.signal.addEventListener("abort", abort, { once: true });
      const timeout = setTimeout(abort, 8000);
      let stateReceived = false;
      try {
        const state = await api.cameraState(DEVICE, pollController.signal);
        if (!mounted.current || controller.signal.aborted) return;
        stateReceived = true;
        setCamera(state);
        pending.current = Boolean(state.pending);
        setReachable(true);
        setConnectionError("");
        setLoading(false);
        const latest = state.latest_image;
        if (!analysisActive.current && latest && latest.request_id !== photoRef.current?.request_id) {
          const blob = await api.cameraImage(DEVICE, latest.request_id, pollController.signal);
          if (!mounted.current || controller.signal.aborted) return;
          const next = { ...latest, blob, url: URL.createObjectURL(blob) };
          const decoded = new Image();
          decoded.src = next.url;
          try {
            await decoded.decode();
          } catch {
            URL.revokeObjectURL(next.url);
            throw new Error("The new photo could not be displayed.");
          }
          if (!mounted.current || controller.signal.aborted || analysisActive.current) {
            URL.revokeObjectURL(next.url);
            return;
          }
          const previous = photoRef.current;
          photoRef.current = next;
          setPhotoError("");
          setDimensions(`${decoded.naturalWidth} × ${decoded.naturalHeight}`);
          setPhoto(next);
          if (previous) URL.revokeObjectURL(previous.url);
        }
        const request = active.current;
        if (request?.id) {
          const result = state.last_capture;
          if (result?.request_id === request.id && result.status === "error") {
            setError(ERRORS[result.code] || "The camera could not complete this capture.");
            setMessage("");
            active.current = null;
            setBusy(false);
          } else if (state.latest_image?.request_id === request.id) {
            setError("");
            setMessage("New photo received and saved.");
            active.current = null;
            setBusy(false);
          } else if (Date.now() - request.started > 45000) {
            setError("No photo received yet. Check the camera connection before trying again.");
            setMessage("");
            active.current = null;
            setBusy(false);
          }
        }
      } catch (err) {
        if (!mounted.current || controller.signal.aborted) return;
        setLoading(false);
        // A concurrent capture may have replaced the image after the metadata read.
        if (!stateReceived) {
          setReachable(false);
          setConnectionError(err.status === 503 ? "Camera access is not configured on the local dashboard server."
            : "Camera status is unavailable. Reconnecting…");
        } else if (err.status !== 404) {
          setPhotoError("The latest photo could not be loaded. The previous photo is kept while we retry.");
        }
        if (active.current && Date.now() - active.current.started > 45000) {
          active.current = null;
          setBusy(false);
          setMessage("");
        }
      } finally {
        clearTimeout(timeout);
        controller.signal.removeEventListener("abort", abort);
        running = false;
        if (mounted.current && !controller.signal.aborted) {
          timer = setTimeout(poll, rerun ? 0 : (active.current || pending.current) ? 900 : 5000);
          rerun = false;
        }
      }
    };
    wake.current = poll;
    poll();
    return () => {
      mounted.current = false;
      controller.abort();
      captureController.current?.abort();
      analysisController.current?.abort();
      clearTimeout(timer);
      wake.current = null;
      if (photoRef.current) URL.revokeObjectURL(photoRef.current.url);
      photoRef.current = null;
    };
  }, []);

  const connected = Boolean(camera?.connected && reachable);
  const waiting = busy || Boolean(camera?.pending);
  const stateLabel = loading ? "Connecting" : connectionError ? "Unavailable"
    : connected ? "Online" : "Offline";

  return <section className="camera-panel" aria-labelledby="camera-heading">
    <div className="camera-panel-heading">
      <div><span className="eyebrow">PHYSICAL PARKING LOT</span><h2 id="camera-heading">Latest camera photo</h2></div>
      <span className={`connection-badge ${connected ? "is-online" : ""}`}><span />{stateLabel}</span>
    </div>
    <div className="camera-content">
      <div className="camera-image-stage" aria-busy={waiting || analyzing}>
        {photo ? <img className="camera-photo" src={photo.url} alt="Latest photo received from the parking camera"
          onError={() => { setPhotoError("The photo could not be displayed. Refresh the dashboard to retry."); }} />
          : <div className="camera-placeholder"><CameraIcon size={44} /><strong>{loading ? "Connecting to your camera…" : "Your next photo appears here"}</strong>
            <p>{connected ? "Press Test camera to take the first photo." : "The latest saved photo will appear when available."}</p></div>}
        {photo && <span className="photo-label"><span />LATEST SNAPSHOT</span>}
        {busy && <div className="camera-capture-overlay"><span className="spinner" />Waiting for a new photo…</div>}
        {analyzing && <div className="camera-analysis-label"><span className="spinner" />Analyzing this photo…</div>}
      </div>
      <aside className="camera-controls">
        <div className="camera-control-icon"><CameraIcon size={27} /></div>
        <h3>A real view of your garage.</h3>
        <p>Take a fresh photo from the ESP32 camera and compare it with the 3D parking layout.</p>
        <button className="camera-test-button" onClick={testCamera} disabled={!connected || waiting || loading || analyzing}>
          {waiting ? <span className="spinner" /> : <CameraIcon size={19} />}{busy ? "Capturing…" : camera?.pending ? "Camera busy" : "Test camera"}
        </button>
        <button className="camera-analyze-button" onClick={analyzePhoto} disabled={!photo || waiting || analyzing}>
          {analyzing ? <span className="spinner" /> : <span aria-hidden="true">✦</span>}{analyzing ? "Analyzing…" : "Analyze AI"}
        </button>
        <p className="camera-action-note">{analysisMode==="curbside"?"Analyze the displayed photo to survey vehicles, visible gaps and hidden road. Gap surveys do not open billing sessions.":"Analyze the displayed photo to update parking spaces, plates and sessions. Parking changes trigger the configured Telegram notifications."}</p>
        <dl className="camera-details">
          <div><dt>Camera</dt><dd>{DEVICE}</dd></div>
          <div><dt>Photo received</dt><dd>{photo ? fmtTime(photo.received_at) : "No photo yet"}</dd></div>
          <div><dt>Image</dt><dd>{photo ? `${dimensions ? `${dimensions} · ` : ""}${(photo.image_bytes / 1024).toFixed(1)} KB` : "—"}</dd></div>
        </dl>
        {!connected && !loading && !error && <div className="camera-offline-note">Camera is offline. Its last saved photo stays available.</div>}
        <div className="camera-feedback" aria-live="polite">
          {connectionError || error || photoError ? <p className="camera-error" role="alert">{connectionError || error || photoError}</p> : message && <p className="camera-success">{message}</p>}
        </div>
      </aside>
    </div>
  </section>;
}
