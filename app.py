"""SensorAsk: ask plain-English questions about sensor data; an LLM agent answers using SQL."""
import ipaddress
import json
import logging
import math
import os
import random
import sqlite3
import statistics
import time
import re
from collections import deque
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
MAX_SQL_LENGTH = 1000
MAX_SQL_VALUE_LENGTH = 200
ALLOWED_SQL_FUNCTIONS = {"count", "min", "max", "avg", "sum", "round", "abs", "length", "lower", "upper"}
ALLOWED_SQL_COLUMNS = {"ts", "station", *METRICS}
logger = logging.getLogger("sensorask")
if not logger.handlers:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
security_events = deque(maxlen=100)


def log_event(event, **fields):
    safe_fields = {key: fields[key] for key in ("reason", "action", "tool", "kind")
                   if key in fields}
    record = {"event": event, **safe_fields}
    logger.info(json.dumps(record, sort_keys=True, default=str))
    if event in {"blocked_query", "rate_limit_hit", "error"}:
        security_events.append(record)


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
    baseline = time_of_day_baseline(data)
    odd = []
    for reading in data:
        hour = datetime.fromisoformat(reading["ts"]).hour
        mean, sd = baseline[hour]
        if sd and abs(reading["value"] - mean) > 2.5 * sd:
            odd.append(reading)
    return {"mean": round(statistics.fmean(d["value"] for d in data), 2),
            "count": len(odd), "examples": odd[:10]}


def time_of_day_baseline(data):
    hourly = {}
    for reading in data:
        hourly.setdefault(datetime.fromisoformat(reading["ts"]).hour, []).append(reading["value"])
    return {hour: (statistics.fmean(values), statistics.pstdev(values))
            for hour, values in hourly.items()}


def mark_time_of_day_anomalies(data):
    baseline = time_of_day_baseline(data)
    marked = []
    for reading in data:
        hour = datetime.fromisoformat(reading["ts"]).hour
        mean, sd = baseline[hour]
        marked.append({**reading,
                       "anomaly": bool(sd and abs(reading["value"] - mean) > 2.5 * sd)})
    return marked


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
    if not isinstance(query, str) or not query.strip():
        log_event("blocked_query", reason="empty")
        return {"error": "Invalid SQL"}
    if len(query) > MAX_SQL_LENGTH:
        log_event("blocked_query", reason="query_too_long")
        return {"error": "Invalid SQL"}
    literals = re.findall(r"'(?:''|[^'])*'", query)
    if any(len(literal) - 2 > MAX_SQL_VALUE_LENGTH for literal in literals):
        log_event("blocked_query", reason="value_too_long")
        return {"error": "Invalid SQL"}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    allowed_actions = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}

    def authorize(action, arg1, arg2, *_):
        if action not in allowed_actions:
            log_event("blocked_query", reason="disallowed_action", action=action)
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            if arg1 != "readings" or (arg2 not in ALLOWED_SQL_COLUMNS and arg2 != ""):
                log_event("blocked_query", reason="disallowed_table_or_column")
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() not in ALLOWED_SQL_FUNCTIONS:
            log_event("blocked_query", reason="disallowed_function")
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    con.set_authorizer(authorize)
    deadline = time.time() + 2
    con.set_progress_handler(lambda: time.time() > deadline, 1000)
    try:
        cur = con.execute(query)
        return {"columns": [c[0] for c in cur.description], "rows": cur.fetchmany(50)}
    except (sqlite3.Error, sqlite3.Warning, TypeError) as exc:
        logger.exception("SQLite query failed")
        log_event("blocked_query", reason="sqlite_error")
        return {"error": "Invalid or blocked SQL"}
    finally:
        con.close()


def call_llm(messages):
    r = requests.post(URL, timeout=30, headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
                      json={"model": MODEL, "messages": messages, "tools": TOOLS, "temperature": 0})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


def ask(question, llm=call_llm, path=DB, history=()):
    """Agent loop: the model calls run_sql until it can answer (max 5 turns)."""
    safe_history = []
    for message in history:
        if isinstance(message, dict) and message.get("role") == "user":
            safe_history.append({"role": "user", "content": str(message.get("content", ""))[:1000]})
    messages = [
        {"role": "system", "content": "Answer questions about sensor data. Always use run_sql for numbers and never guess. "
         "Data is simulated, from 2026-12-01 to 2026-12-14. pm25 is in µg/m³. If the data cannot answer, say so."},
        *safe_history[-6:], {"role": "user", "content": question}]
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
                    log_event("tool_call", tool=name)
                    result = run_sql(args["query"], path)
                elif name == "find_anomalies":
                    log_event("tool_call", tool=name)
                    result = find_anomalies(args["station"], args["metric"], path)
                elif name == "show_chart":
                    log_event("tool_call", tool=name)
                    series(args["station"], args["metric"], path)
                    chart, result = args, {"shown": True}
                else:
                    log_event("tool_call", tool="unknown")
                    result = {"error": "Unknown tool"}
            except (ValueError, KeyError, TypeError):
                result = {"error": "Invalid tool arguments"}
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(result)})
    return {"answer": "I could not finish within 5 steps. Try a simpler question.", "queries": queries, "chart": chart}


app = Flask(__name__, static_folder="web/dist", static_url_path="")
hits = {}


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'"
    return response


def client_ip():
    remote = request.remote_addr or "unknown"
    if os.getenv("RENDER") or os.getenv("RENDER_EXTERNAL_URL"):
        forwarded = request.headers.get("X-Forwarded-For", "")
        candidates = [part.strip() for part in forwarded.split(",") if part.strip()]
        if candidates:
            try:
                ipaddress.ip_address(candidates[-1])
                return candidates[-1]
            except ValueError:
                pass
    return remote


def prune_hits(now):
    for address in list(hits):
        hits[address] = [t for t in hits[address] if now - t < 60]
        if not hits[address]:
            del hits[address]


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.get("/api/series")
def series_route():
    try:
        data = series(request.args.get("station"), request.args.get("metric"))
        return jsonify(mark_time_of_day_anomalies(data))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.get("/api/security-events")
def security_events_route():
    counts = {}
    for event in security_events:
        counts[event["event"]] = counts.get(event["event"], 0) + 1
    return jsonify({"counts": counts, "recent": list(security_events)[-20:]})


@app.get("/api/stations")
def stations_route():
    summaries = []
    for station in STATIONS:
        values = {}
        anomalies = {}
        for metric in METRICS:
            data = series(station, metric)
            values[metric] = data[-1]["value"] if data else None
            anomalies[metric] = mark_time_of_day_anomalies(data)[-1]["anomaly"] if data else False
        status = "alert" if (values["battery_v"] is not None and values["battery_v"] < 11.8
                             or values["pm25"] is not None and values["pm25"] > 55
                             or anomalies["pm25"]) else "normal"
        summaries.append({"station": station, "latest": values,
                          "status": status, "anomalies": anomalies,
                          "timestamp": series(station, "temperature_c")[-1]["ts"]})
    return jsonify(summaries)


@app.post("/api/ask")
def ask_route():
    now = time.time()
    prune_hits(now)
    address = client_ip()
    recent = hits.get(address, [])
    if len(recent) >= 10:
        log_event("rate_limit_hit")
        return jsonify(error="Too many questions. Wait a minute and try again."), 429
    hits[address] = recent + [now]
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    question = str(body.get("question", "")).strip()
    if not question or len(question) > 500:
        return jsonify(error="Type a question of up to 500 characters."), 400
    past = body.get("history")
    history = [{"role": "user", "content": str(m.get("content", ""))[:1000]}
               for m in (past if isinstance(past, list) else [])[-6:]
               if isinstance(m, dict) and m.get("role") == "user"]
    try:
        return jsonify(ask(question, history=history))
    except KeyError:
        log_event("error", kind="missing_api_key")
        return jsonify(error="Set LLM_API_KEY, then restart the app."), 500
    except requests.RequestException:
        logger.exception("Model request failed")
        log_event("error", kind="model_request")
        return jsonify(error="The model request is temporarily unavailable."), 502
    except Exception:
        logger.exception("Unexpected ask error")
        log_event("error", kind="unexpected")
        return jsonify(error="The request could not be completed."), 500


if not os.path.exists(DB):
    seed()

if __name__ == "__main__":
    app.run(port=5000)
