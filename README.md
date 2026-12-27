# SensorAsk: AI Sensor Dashboard

SensorAsk lets users ask plain-English questions about a simulated three-station sensor network. A Flask backend uses Groq tool calling to answer with SQLite data and optional chart controls.

**Live demo:** https://sensor-ask.onrender.com
**Data:** simulated readings, clearly labeled in the UI.

## Features
- Monitoring dashboard with station cards, latest readings and status
- Station, metric and time-range filters
- Unit-aware chart with time-of-day anomaly markers
- Chat examples and SQL tool-use details
- Security-event summaries
- Responsive light/dark UI and loading, empty and error states

## Architecture

```mermaid
flowchart LR
  Browser["React + Vite dashboard"]
  Flask["Flask API"]
  SQLite[("SQLite readings")]
  Groq["Groq API"]

  Browser -->|"REST /api/*"| Flask
  Browser -->|"Ask question"| Flask
  Flask -->|"Tool calls"| Groq
  Flask -->|"Read-only SQL"| SQLite
  Groq -->|"Tool arguments / answer"| Flask
```

The frontend is built into `web/dist` and served by Flask on Render.

## Local setup

Requires Python 3 and Node.js 20+.

```bash
python -m pip install -r requirements.txt
cd web
npm ci
npm run build
cd ..
```

Set `LLM_API_KEY` for chat and live evaluation:

| Platform | Command |
|---|---|
| PowerShell | `$env:LLM_API_KEY="your_key"` |
| Command Prompt | `set LLM_API_KEY=your_key` |
| macOS/Linux | `export LLM_API_KEY=your_key` |

Start the app:

```bash
python app.py
```

Open http://localhost:5000. Dashboard and tests work without an API key; chat requires it.

## Testing

```bash
python -m pytest -q
cd web
npm run build
cd ..
```

Live model evaluation only runs when `LLM_API_KEY` is already set:

```bash
python eval.py
```

Without a key, it exits successfully and prints a skip message. GitHub Actions runs tests and the frontend build; it does not run live evaluation or use repository secrets.

## Screenshots

<!-- Add dashboard screenshot -->
![SensorAsk dashboard screenshot placeholder](docs/dashboard-placeholder.png)

<!-- Add chat screenshot -->
![SensorAsk chat screenshot placeholder](docs/chat-placeholder.png)

## Security

- Model-written SQL is limited to read-only `readings` queries and approved columns/functions.
- Query, literal-value and result limits are enforced.
- User-facing exceptions are generic; server logs contain operational detail.
- Chat history accepts user messages only, reducing forged assistant/system history.
- Rate limiting is proxy-aware and stale entries expire.
- Security headers are added to responses.
- Structured, sanitized events cover tool calls, blocked queries, rate-limit hits and errors.

## Known limitations
- Security-event storage is process-local and resets on restart.
- Rate-limit state is also process-local and may not be shared across Render instances.
- Live chat depends on Groq availability and an externally configured API key.
- Readings are seeded/simulated, not live sensor telemetry.
- The local SQLite database is used directly for dashboard and evaluation.
- The single-page bundle may emit a Vite bundle-size advisory.
