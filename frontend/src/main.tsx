import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import "./styles.css";
import Dashboard from "./pages/Dashboard";
import Videos from "./pages/Videos";
import VideoDetail from "./pages/VideoDetail";
import Events from "./pages/Events";
import Sequences from "./pages/Sequences";
import Hypotheses from "./pages/Hypotheses";
import HypothesisDetail from "./pages/HypothesisDetail";
import Backtests from "./pages/Backtests";
import BacktestDetail from "./pages/BacktestDetail";
import Review from "./pages/Review";
import Data from "./pages/Data";
import Search from "./pages/Search";
import Lab from "./pages/Lab";
import Pipeline from "./pages/Pipeline";
import MarkIt from "./pages/MarkIt";

const NAV: [string, string][] = [
  ["/", "Dashboard"], ["/videos", "Videos"], ["/events", "Event Explorer"], ["/sequences", "Sequences"],
  ["/hypotheses", "Hypotheses"], ["/lab", "Strategy Lab"], ["/pipeline", "Pipeline"], ["/mark", "Mark it"], ["/backtests", "Backtests"], ["/data", "Market Data"], ["/review", "Human Review"],
  ["/search", "Search"],
];

function App() {
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">Trading Video Intelligence<small>claims → hypotheses → independent tests</small></div>
        <nav className="nav">
          {NAV.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}
        </nav>
      </aside>
      <main className="main">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/videos" element={<Videos />} />
          <Route path="/videos/:id" element={<VideoDetail />} />
          <Route path="/events" element={<Events />} />
          <Route path="/sequences" element={<Sequences />} />
          <Route path="/hypotheses" element={<Hypotheses />} />
          <Route path="/hypotheses/:id" element={<HypothesisDetail />} />
          <Route path="/lab" element={<Lab />} />
          <Route path="/pipeline" element={<Pipeline />} />
          <Route path="/mark" element={<MarkIt />} />
          <Route path="/backtests" element={<Backtests />} />
          <Route path="/backtests/:id" element={<BacktestDetail />} />
          <Route path="/data" element={<Data />} />
          <Route path="/review" element={<Review />} />
          <Route path="/search" element={<Search />} />
        </Routes>
      </main>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><BrowserRouter><App /></BrowserRouter></React.StrictMode>,
);
