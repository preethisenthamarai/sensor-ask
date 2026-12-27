import { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import "./style.css";

const stations = ["north", "south", "east"];
const metrics = {
  temperature_c: { label: "Temperature", unit: "°C" },
  humidity_pct: { label: "Humidity", unit: "%" },
  pm25: { label: "PM2.5", unit: "µg/m³" },
  battery_v: { label: "Battery", unit: "V" },
};
const ranges = { "24h": 24, "72h": 72, "7d": 168, "14d": 336 };
const examples = [
  "Which station has the worst air?",
  "Are there any unusual PM2.5 readings?",
  "Show the east station temperature",
];

function App() {
  const [view, setView] = useState({ station: "north", metric: "temperature_c" });
  const [range, setRange] = useState("7d");
  const [data, setData] = useState([]);
  const [stationsData, setStationsData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [chat, setChat] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [securityEvents, setSecurityEvents] = useState({ counts: {}, recent: [] });
  const [theme, setTheme] = useState(() => localStorage.getItem("sensorask-theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("sensorask-theme", theme);
  }, [theme]);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    Promise.all([
      fetch(`/api/series?${new URLSearchParams(view)}`).then(r => r.ok ? r.json() : Promise.reject()),
      fetch("/api/stations").then(r => r.ok ? r.json() : Promise.reject()),
      fetch("/api/security-events").then(r => r.ok ? r.json() : Promise.reject()),
    ]).then(([series, summaries, events]) => {
      if (!current) return;
      setData(Array.isArray(series) ? series : []);
      setStationsData(Array.isArray(summaries) ? summaries : []);
      setSecurityEvents(events);
    }).catch(() => current && setError("Could not load monitoring data."))
      .finally(() => current && setLoading(false));
    return () => { current = false; };
  }, [view]);

  const filteredData = useMemo(() => {
    if (!data.length) return [];
    const latest = new Date(data[data.length - 1].ts).getTime();
    const cutoff = latest - ranges[range] * 60 * 60 * 1000;
    return data.filter(reading => new Date(reading.ts).getTime() >= cutoff);
  }, [data, range]);

  async function send(questionText = text) {
    const question = questionText.trim();
    if (!question) return;
    setBusy(true);
    setText("");
    setChat(c => [...c, { role: "user", content: question }]);
    try {
      const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history: chat.filter(m => m.role === "user").map(({ role, content }) => ({ role, content })) }) });
      const d = await r.json();
      setChat(c => [...c, { role: "assistant", content: d.answer || d.error || "No answer returned.",
        queries: d.queries, failed: !d.answer }]);
      if (d.chart) setView(d.chart);
    } catch {
      setChat(c => [...c, { role: "assistant", content: "Could not reach the server.", failed: true }]);
    } finally {
      setBusy(false);
    }
  }

  const metric = metrics[view.metric];

  return (
    <div className="app-shell">
      <header>
        <div>
          <p className="eyebrow">Simulated sensor network</p>
          <h1>SensorAsk</h1>
        </div>
        <button className="theme-button" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
          {theme === "dark" ? "☀ Light" : "☾ Dark"}
        </button>
      </header>

      {error && <div className="error-banner" role="alert">{error}</div>}

      <section aria-labelledby="stations-title">
        <div className="section-heading"><h2 id="stations-title">Stations</h2><span>Latest simulated readings</span></div>
        {loading ? <div className="loading">Loading stations…</div> : (
          <div className="station-grid">
            {stationsData.map(item => (
              <article className="station-card" key={item.station}>
                <div className="card-heading">
                  <h3>{item.station}</h3>
                  <span className={`status ${item.status}`}>{item.status}</span>
                </div>
                <dl>
                  {Object.entries(metrics).map(([key, meta]) => (
                    <div key={key}><dt>{meta.label}</dt>
                      <dd>{item.latest[key]?.toFixed?.(1) ?? "—"} <small>{meta.unit}</small></dd></div>
                  ))}
                </dl>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="chart-panel" aria-labelledby="chart-title">
        <div className="section-heading chart-heading">
          <h2 id="chart-title">Readings</h2>
          <div className="filters">
            <label>Station
              <select value={view.station} onChange={e => setView({ ...view, station: e.target.value })}>
                {stations.map(station => <option key={station} value={station}>{station}</option>)}
              </select>
            </label>
            <label>Metric
              <select value={view.metric} onChange={e => setView({ ...view, metric: e.target.value })}>
                {Object.entries(metrics).map(([key, meta]) => <option key={key} value={key}>{meta.label}</option>)}
              </select>
            </label>
            <label>Range
              <select value={range} onChange={e => setRange(e.target.value)}>
                {Object.keys(ranges).map(option => <option key={option} value={option}>{option}</option>)}
              </select>
            </label>
          </div>
        </div>
        {loading ? <div className="loading">Loading chart…</div> : filteredData.length ? (
          <div className="chart-unit">{metric.label} ({metric.unit})</div>
        ) : <div className="empty">No readings in this range.</div>}
        {filteredData.length > 0 && (
          <ResponsiveContainer width="100%" height={340}>
            <LineChart data={filteredData}>
              <XAxis dataKey="ts" tickFormatter={t => t.slice(5, 16)} minTickGap={40} />
              <YAxis domain={["auto", "auto"]} unit={` ${metric.unit}`} />
              <Tooltip />
              <Line dataKey="value" stroke="var(--accent)" dot={props => props.payload?.anomaly
                ? <circle cx={props.cx} cy={props.cy} r={5} fill="var(--danger)" stroke="var(--surface)" />
                : <circle cx={props.cx} cy={props.cy} r={0} />} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        )}
      </section>

      <div className="bottom-grid">
        <section className="chat-panel" aria-labelledby="chat-title">
          <h2 id="chat-title">Ask the data</h2>
          <div className="examples" aria-label="Example questions">
            {examples.map(example => <button key={example} onClick={() => send(example)} disabled={busy}>{example}</button>)}
          </div>
          <div className="messages" aria-live="polite">
            {!chat.length && <p className="empty">Choose an example or ask your own question.</p>}
            {chat.map((message, i) => (
              <div className={`message ${message.role}`} key={i}>
                {message.content}
                {message.queries?.length > 0 && <details><summary>SQL used</summary><pre>{message.queries.join("\n\n")}</pre></details>}
              </div>
            ))}
          </div>
          <form onSubmit={e => { e.preventDefault(); send(); }}>
            <label htmlFor="question">Question</label>
            <div className="chat-form">
              <input id="question" maxLength={500} value={text} onChange={e => setText(e.target.value)} />
              <button type="submit" disabled={busy}>{busy ? "Checking…" : "Ask"}</button>
            </div>
          </form>
        </section>

        <section className="security-events" aria-labelledby="security-title">
          <h2 id="security-title">Security events</h2>
          <p>{Object.entries(securityEvents.counts).map(([name, count]) => `${name}: ${count}`).join(" · ") || "No recent events"}</p>
          {securityEvents.recent.length > 0 && (
            <ul>{securityEvents.recent.slice(-5).map((event, i) =>
              <li key={i}>{event.event}{event.reason ? ` — ${event.reason}` : ""}</li>)}</ul>
          )}
        </section>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
