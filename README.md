# SensorAsk
React dashboard plus an LLM agent (Flask, SQLite) that answers questions about simulated sensor data.
The agent has three tools: read-only SQL, anomaly detection and chart control.

## Run
1. `pip install -r requirements.txt`
2. `cd web && npm install && npm run build && cd ..`
3. Set `LLM_API_KEY` (free key: https://console.groq.com/keys)
   - Mac/Linux: `export LLM_API_KEY=your_key`
   - Windows PowerShell: `$env:LLM_API_KEY="your_key"`
4. `python app.py`, then open http://localhost:5000

Tests: `pytest`. Model accuracy: `python eval.py`.
If the model is retired, set `LLM_MODEL` to another tool-capable model.
