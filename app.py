"""SensorAsk: ask plain-English questions about sensor data; an LLM agent answers using SQL."""
import json, math, os, random, sqlite3, statistics, time
from datetime import datetime, timedelta
import requests
from flask import Flask, jsonify, request

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensors.db")
URL = os.getenv("LLM_URL", "https://api.groq.com/openai/v1/chat/completions")
MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
SCHEMA = "readings(ts TEXT 'YYYY-MM-DD HH:MM:SS', station TEXT, temperature_c REAL, humidity_pct REAL, pm25 REAL, battery_v REAL)"
TOOLS = [{"type": "function", "function": {
    "name": "run_sql", "description": "Run one read-only SQLite SELECT. Table: " + SCHEMA,
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}]
METRICS = ["temperature_c", "humidity_pct", "pm25", "battery_v"]
STATIONS = ["north", "south", "east"]


def tool(name, description):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "required": ["station", "metric"], "properties": {
            "station": {"type": "string", "enum": STATIONS}, "metric": {"type": "string", "enum": METRICS}}}}}


TOOLS += [tool("find_anomalies", "Find unusual readings (over 2.5 standard deviations from the mean)."),
          tool("show_chart", "Show a station's metric on the user's dashboard chart.")]


def series(station, metric, path=DB):
    if station not in STATIONS or metric not in METRICS:
        raise ValueError("Unknown station or metric")
    con = sqlite3.connect(path)
    rows = con.execute(f"SELECT ts, {metric} FROM readings WHERE station=? ORDER BY ts", (station,)).fetchall()
    con.close()
    return [{"ts": t, "value": v} for t, v in rows]


def find_anomalies(station, metric, path=DB):
    data = series(station, metric, path)
    mean = statistics.fmean(d["value"] for d in data)
    sd = statistics.pstdev(d["value"] for d in data)
    odd = [d for d in data if sd and abs(d["value"] - mean) > 2.5 * sd]
    return {"mean": round(mean, 2), "count": len(odd), "examples": odd[:10]}


def seed(path=DB, days=14):
    """Create simulated hourly readings for three stations."""
    rng = random.Random(42)
    con = sqlite3.connect(path)
    con.execute("DROP TABLE IF EXISTS readings")
    con.execute("CREATE TABLE readings(ts TEXT, station TEXT, temperature_c REAL, humidity_pct REAL, pm25 REAL, battery_v REAL)")
    start = datetime(2026, 12, 1)
    for h in range(days * 24):
        ts = str(start + timedelta(hours=h))
        wave = math.sin((h % 24 - 8) / 24 * 2 * math.pi)
        for i, name in enumerate(["north", "south", "east"]):
            con.execute("INSERT INTO readings VALUES (?,?,?,?,?,?)", (
                ts, name, round(27 + 4 * wave + i + rng.gauss(0, .5), 1),
                round(70 - 12 * wave + rng.gauss(0, 2), 1),
                round(max(5, 40 + 15 * i + rng.gauss(0, 8)), 1),
                round(12.6 - (h % 72) * .01 - rng.random() * .05, 2)))
    con.commit()
    con.close()


def run_sql(query, path=DB):
    """Run a model-written query safely: read-only, SELECT only, time and row limits."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
    con.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    deadline = time.time() + 2
    con.set_progress_handler(lambda: time.time() > deadline, 1000)
    try:
        cur = con.execute(query)
        return {"columns": [c[0] for c in cur.description], "rows": cur.fetchmany(50)}
    except (sqlite3.Error, sqlite3.Warning, TypeError) as e:
        return {"error": str(e)}
    finally:
        con.close()


def call_llm(messages):
    r = requests.post(URL, timeout=30, headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
                      json={"model": MODEL, "messages": messages, "tools": TOOLS, "temperature": 0})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


def ask(question, llm=call_llm, path=DB, history=()):
    """Agent loop: the model calls run_sql until it can answer (max 5 turns)."""
    messages = [
        {"role": "system", "content": "Answer questions about sensor data. Always use run_sql for numbers and never guess. "
         "Data is simulated, from 2026-12-01 to 2026-12-14. pm25 is in µg/m³. If the data cannot answer, say so."},
        *history, {"role": "user", "content": question}]
    queries, chart = [], None
    for _ in range(5):
        msg = llm(messages)
        calls = msg.get("tool_calls")
        if not calls:
            return {"answer": msg.get("content") or "No answer returned.", "queries": queries, "chart": chart}
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            try:
                name = c["function"]["name"]
                args = json.loads(c["function"]["arguments"])
                if name == "run_sql":
                    queries.append(args["query"])
                    result = run_sql(args["query"], path)
                elif name == "find_anomalies":
                    result = find_anomalies(args["station"], args["metric"], path)
                elif name == "show_chart":
                    series(args["station"], args["metric"], path)
                    chart, result = args, {"shown": True}
                else:
                    result = {"error": "Unknown tool"}
            except (ValueError, KeyError, TypeError):
                result = {"error": "Invalid tool arguments"}
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(result)})
    return {"answer": "I could not finish within 5 steps. Try a simpler question.", "queries": queries, "chart": chart}


app = Flask(__name__, static_folder="web/dist", static_url_path="")
hits = {}


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.get("/api/series")
def series_route():
    try:
        return jsonify(series(request.args.get("station"), request.args.get("metric")))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.post("/api/ask")
def ask_route():
    now = time.time()
    recent = [t for t in hits.get(request.remote_addr, []) if now - t < 60]
    if len(recent) >= 10:
        return jsonify(error="Too many questions. Wait a minute and try again."), 429
    hits[request.remote_addr] = recent + [now]
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    question = str(body.get("question", "")).strip()
    if not question or len(question) > 500:
        return jsonify(error="Type a question of up to 500 characters."), 400
    past = body.get("history")
    history = [{"role": m["role"], "content": str(m.get("content", ""))[:1000]}
               for m in (past if isinstance(past, list) else [])[-6:]
               if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    try:
        return jsonify(ask(question, history=history))
    except KeyError:
        return jsonify(error="Set LLM_API_KEY, then restart the app."), 500
    except requests.RequestException as e:
        return jsonify(error=f"The model request failed: {e}"), 502


if not os.path.exists(DB):
    seed()

if __name__ == "__main__":
    app.run(port=5000)
