import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import Status from "./pages/Status.jsx";
import History from "./pages/History.jsx";
import Subscriptions from "./pages/Subscriptions.jsx";
import ParkingConfig from "./pages/ParkingConfig.jsx";
import DeviceOperations from "./pages/DeviceOperations.jsx";

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="brand-mark" aria-hidden="true">P</span><div><h1>Smart Parking</h1><span>AIoT control center</span></div></div>
        <nav>
          <NavLink to="/" end>
            Overview
          </NavLink>
          <NavLink to="/history">Car history</NavLink>
          <NavLink to="/subscriptions">Monthly passes</NavLink>
          <NavLink to="/configuration">Parking area</NavLink>
          <NavLink to="/devices">Devices</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Status />} />
          <Route path="/history" element={<History />} />
          <Route path="/history/:plate" element={<History />} />
          <Route path="/subscriptions" element={<Subscriptions />} />
          <Route path="/configuration" element={<ParkingConfig />} />
          <Route path="/devices" element={<DeviceOperations />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
