"""Smoke test for refresh_mta.py + adapter + model + EDA. NOTHING here is real MTA data: the API is replaced by a
mock that returns invented hourly ridership / LIRR occupancy (with an invented snow effect), and the LIRR column
names are invented too. It proves the plumbing works end to end; run `refresh_mta.py inspect` for the real columns.

    python test_mta.py ../../../data/pipeline.db
"""
import os, re, sqlite3, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import refresh_mta

src = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data" / "pipeline.db")
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "fixture.db")
con_src, con = sqlite3.connect(src), sqlite3.connect(db)
w = pd.read_sql_query("select * from weather_historical", con_src)
w.to_sql("weather_historical", con, index=False)
pd.read_sql_query("select * from weather_6h_features", con_src).to_sql("weather_6h_features", con, index=False)
w["time_nyc"] = pd.to_datetime(w["time_nyc"])
wq = w[w.borough == "Queens"].set_index("time_nyc")
rng = np.random.default_rng(1)

def pattern(ts):
    h = ts.hour.values
    rush = np.exp(-0.5 * ((h - 8) / 1.6) ** 2) + np.exp(-0.5 * ((h - 17.5) / 1.8) ** 2)
    base = np.where(ts.dayofweek.values < 5, 0.15 + rush, 0.15 + 0.4 * np.exp(-0.5 * ((h - 14) / 4) ** 2))
    snow = wq["snowfall_1h_in"].reindex(ts).fillna(0).values
    return base * (1 - 0.35 * np.minimum(snow, 0.5) / 0.5)

def fake_get_json(dataset, params):
    where = params.get("$where", "")
    m = re.findall(r"'(\d{4}-\d\d-\d\dT[\d:]+)'", where)
    if not m:                                              # LIRR column-detection sample
        ts = pd.date_range("2025-11-03 06:00", periods=50, freq="h")
        return [{"departure_time": t.isoformat(), "trip_id": str(i), "max_occupancy_pct": "40"} for i, t in enumerate(ts)]
    ts = pd.date_range(m[0], pd.Timestamp(m[1]) - pd.Timedelta(hours=1), freq="h")
    p = pattern(ts)
    if "$group" in params:                                 # subway: server-side hourly sum
        return [{"transit_timestamp": t.strftime("%Y-%m-%dT%H:%M:%S.000"), "ridership": str(int(8000 * v * rng.normal(1, .05)))}
                for t, v in zip(ts, p)]
    return [{"departure_time": (t + pd.Timedelta(minutes=10 * k)).isoformat(),                       # LIRR: 3 trips/hour
             "max_occupancy_pct": str(round(min(100, 100 * v * rng.normal(1, .08)), 1))}
            for t, v in zip(ts, p) for k in range(3)]

refresh_mta.get_json = fake_get_json
refresh_mta.DB_PATH = Path(db)
refresh_mta.main(["collect", "--source", "both", "--start", "2025-11-01", "--end", "2026-11-29"])

# car traffic fixture (as in test_adapter.py)
x = wq[wq.index >= "2025-11-01"]
h = x.index.hour.values
rush = np.exp(-0.5 * ((h - 8) / 1.5) ** 2) + np.exp(-0.5 * ((h - 17.5) / 1.8) ** 2)
speed = np.clip(28 - 9 * rush - 25 * x.snowfall_1h_in.values + rng.normal(0, 1.2, len(x)), 3, None)
c = sqlite3.connect(db)
pd.DataFrame({"hour": x.index.strftime("%Y-%m-%d %H:%M:%S"), "borough": "Queens", "mean_speed": speed,
              "mean_travel_time": 100.0, "valid_observations": 300}).to_sql("traffic_historical", c, index=False)
c.close()

here = Path(__file__).resolve().parent
for cmd in (["main.py", "--db", db, "--traffic-boroughs", "Queens", "--out", os.path.join(tmp, "o")],
            ["mta_weather_eda.py", db, "--out", os.path.join(tmp, "o")]):
    r = subprocess.run([sys.executable, str(here / cmd[0])] + cmd[1:], capture_output=True, text=True, cwd=here)
    print(r.stdout[-3200:], r.stderr[-1500:])
    assert r.returncode == 0, "run failed"
print("OK")
