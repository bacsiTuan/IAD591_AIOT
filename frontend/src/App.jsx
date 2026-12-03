import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import Status from "./pages/Status.jsx";
import History from "./pages/History.jsx";
import Subscriptions from "./pages/Subscriptions.jsx";

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <h1>🅿️ Smart Parking</h1>
        <nav>
          <NavLink to="/" end>
            Live status
          </NavLink>
          <NavLink to="/history">Car history</NavLink>
          <NavLink to="/subscriptions">Monthly passes</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Status />} />
          <Route path="/history" element={<History />} />
          <Route path="/history/:plate" element={<History />} />
          <Route path="/subscriptions" element={<Subscriptions />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
