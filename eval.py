"""Score the real model on questions with known answers. Needs LLM_API_KEY."""
import os
import re
import sqlite3
import time
from app import DB, ask

if not os.getenv("LLM_API_KEY"):
    print("SKIPPED: LLM_API_KEY is not set.")
    raise SystemExit(0)

CASES = [("Which station has the highest average PM2.5?", "SELECT station FROM readings GROUP BY station ORDER BY AVG(pm25) DESC LIMIT 1")]
for s in ["north", "south", "east"]:
    for label, col in [("temperature", "temperature_c"), ("PM2.5", "pm25"), ("humidity", "humidity_pct")]:
        CASES.append((f"What is the maximum {label} at the {s} station?", f"SELECT MAX({col}) FROM readings WHERE station='{s}'"))

con = sqlite3.connect(DB)
passed = 0
for question, sql in CASES:
    expected = con.execute(sql).fetchone()[0]
    answer = ask(question)["answer"].lower()
    if isinstance(expected, str):
        ok = expected in answer
    else:
        ok = any(abs(float(n) - expected) < 0.05 for n in re.findall(r"\d+(?:\.\d+)?", answer))
    passed += ok
    print("PASS" if ok else "FAIL", question, "->", answer)
    time.sleep(10)  # stay within free-tier limits
print(f"{passed}/{len(CASES)} correct")
