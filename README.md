# SensorAsk: AI Sensor Dashboard

Ask questions about sensor data in plain English. An LLM agent picks the right tool, queries the data and answers, showing the SQL it used.

**Live demo:** https://sensor-ask.onrender.com
*(Free hosting: the first load after a quiet period can take about a minute.)*

## Features
- **Dashboard:** charts for temperature, humidity, PM2.5 and battery voltage across three stations
- **Chat:** plain-English questions with follow-ups
- **Agent tools:** SQL queries, anomaly detection and chart control
- **Safeguards:** read-only SQL with time and row limits, plus a request limit

## Try asking
- Which station has the worst air?
- Chart it
- Are there any unusual PM2.5 readings at the east station?

## How it works
1. The React app sends your question to a Flask API.
2. The LLM chooses a tool.
3. The server runs the tool on a SQLite database.
4. The model uses the result to answer, and the page updates.

## Tech stack
| Layer | Tools |
|---|---|
| Frontend | React, Recharts, Vite |
| Backend | Python, Flask, Gunicorn |
| Database | SQLite |
| AI | LLM tool calling (Groq API) |
| Hosting | Render |

## Run locally
Requires Python, Node.js and a [Groq API key](https://console.groq.com/keys).

```bash
pip install -r requirements.txt
cd web
npm install
npm run build
cd ..
```

Set your key, then start the app:

| Terminal | Command |
|---|---|
| Windows Command Prompt | `set LLM_API_KEY=your_key` |
| Windows PowerShell | `$env:LLM_API_KEY="your_key"` |
| Mac / Linux | `export LLM_API_KEY=your_key` |

```bash
python app.py
```

Open http://localhost:5000.

## Testing
- `pytest` runs the automated tests (no API key needed).
- `python eval.py` checks the model's answers against known results.

## Note
All sensor readings are simulated.
