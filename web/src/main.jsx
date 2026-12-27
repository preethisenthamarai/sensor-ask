import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import "./style.css";

const stations = ["north", "south", "east"];
const metrics = { temperature_c: "Temperature (°C)", humidity_pct: "Humidity (%)", pm25: "PM2.5 (µg/m³)", battery_v: "Battery (V)" };

function App() {
  const [view, setView] = useState({ station: "north", metric: "temperature_c" });
  const [data, setData] = useState([]);
  const [chat, setChat] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [securityEvents, setSecurityEvents] = useState({ counts: {}, recent: [] });

  useEffect(() => {
    let current = true;
    fetch(`/api/series?${new URLSearchParams(view)}`)
      .then(r => r.json()).then(d => current && setData(Array.isArray(d) ? d : [])).catch(() => current && setData([]));
    return () => { current = false; };
  }, [view]);

  useEffect(() => {
    fetch("/api/security-events")
      .then(r => r.json()).then(setSecurityEvents).catch(() => setSecurityEvents({ counts: {}, recent: [] }));
  }, []);

  async function send(e) {
    e.preventDefault();
    const question = text.trim();
    if (!question) return;
    setBusy(true); setText("");
    const history = chat.filter(m => !m.failed).map(({ role, content }) => ({ role, content }));
    setChat(c => [...c, { role: "user", content: question }]);
    let reply;
    try {
      const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history }) });
      const d = await r.json();
      reply = { role: "assistant", content: d.answer || d.error, queries: d.queries, failed: !d.answer };
      if (d.chart) setView(d.chart);
    } catch {
      reply = { role: "assistant", content: "Could not reach the server. Check that app.py is running.", failed: true };
    }
    setChat(c => [...c, reply]); setBusy(false);
  }

  const select = (key, options) => (
    <select aria-label={key} value={view[key]} onChange={e => setView({ ...view, [key]: e.target.value })}>
      {options.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
    </select>
  );

  return (
    <main>
      <section>
        <h1>SensorAsk</h1>
        <p>Two weeks of simulated readings from three stations.</p>
        {select("station", stations.map(s => [s, s]))} {select("metric", Object.entries(metrics))}
        <ResponsiveContainer width="100%" height={320}>
          <LineChart data={data}>
            <XAxis dataKey="ts" tickFormatter={t => t.slice(5, 10)} minTickGap={30} />
            <YAxis domain={["auto", "auto"]} />
            <Tooltip contentStyle={{ color: "#000" }} />
            <Line dataKey="value" stroke="#0a8f76"
              dot={props => props.payload?.anomaly
                ? <circle key={props.key} cx={props.cx} cy={props.cy} r={4} fill="#d84a4a" stroke="#fff" />
                : <circle key={props.key} cx={props.cx} cy={props.cy} r={0} />}
              isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </section>
      <section className="security-events">
        <h2>Security events</h2>
        <p>{Object.entries(securityEvents.counts).map(([name, count]) => `${name}: ${count}`).join(" · ") || "No recent events"}</p>
        {securityEvents.recent.length > 0 && (
          <ul>{securityEvents.recent.slice(-5).map((event, i) =>
            <li key={i}>{event.event}{event.reason ? ` — ${event.reason}` : ""}</li>)}</ul>
        )}
      </section>
      <section>
        <h2>Ask the data</h2>
        {!chat.length && <p>Try “Which station has the worst air?” then “Chart it”.</p>}
        <div aria-live="polite">
          {chat.map((m, i) => (
            <div key={i} className={m.role}>
              {m.content}
              {m.queries?.length > 0 && <details><summary>SQL used</summary><pre>{m.queries.join("\n\n")}</pre></details>}
            </div>
          ))}
        </div>
        <form onSubmit={send}>
          <input aria-label="Question" maxLength={500} value={text} onChange={e => setText(e.target.value)} />
          <button disabled={busy}>{busy ? "Checking…" : "Ask"}</button>
        </form>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
