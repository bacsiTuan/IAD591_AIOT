import { useEffect, useState } from "react";
import { api } from "../api.js";
import DevicePanel from "../components/DevicePanel.jsx";

export default function DeviceOperations() {
  const [layout, setLayout] = useState(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setLayout(null);
    api.layout(controller.signal).then(value => {
      if (!controller.signal.aborted) setLayout(value);
    }).catch(() => {
      if (!controller.signal.aborted) setError("Could not load the active parking camera. Please retry.");
    });
    return () => controller.abort();
  }, [reload]);

  return <section className="dashboard-page">
    <div className="page-heading">
      <div><span className="eyebrow">HARDWARE & AUTOMATION</span>
        <h2 className="page-title">Device operations</h2>
        <p>Monitor temperature, smoke and flood levels; operate the demo gate and configure automatic camera capture.</p>
      </div>
    </div>
    {error ? <div className="error" role="alert">{error} <button onClick={() => setReload(value => value + 1)}>Retry</button></div>
      : layout ? <DevicePanel key={layout.device_id || "default"} deviceId={layout.device_id || undefined} />
        : <p role="status">Loading device controls…</p>}
  </section>;
}
