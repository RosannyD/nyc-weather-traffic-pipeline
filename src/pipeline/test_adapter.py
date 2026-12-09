"""Smoke test for the pipeline.db adapter. The uploaded pipeline.db has no traffic_historical table, so this builds a
temporary copy with the team's REAL weather tables and FAKE traffic speeds that only mimic the table's schema.
It checks the plumbing (units, joins, training, live forecast), not real-world accuracy.

    python test_adapter.py ../../../data/pipeline.db
"""
import os, shutil, sqlite3, subprocess, sys, tempfile
import numpy as np
import pandas as pd

src = sys.argv[1] if len(sys.argv) > 1 else "../../../data/pipeline.db"
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "fixture.db")
con_src, con = sqlite3.connect(src), sqlite3.connect(db)
for tbl in ("weather_historical", "weather_6h_features"):
    pd.read_sql_query(f"select * from {tbl}", con_src).to_sql(tbl, con, index=False)

w = pd.read_sql_query("select * from weather_historical", con_src)
w["time_nyc"] = pd.to_datetime(w["time_nyc"])
rng = np.random.default_rng(0)
rows = []
for b in ("Queens", "Manhattan"):
    x = w[(w.borough == b) & (w.time_nyc >= "2025-11-01")].copy()
    h = x.time_nyc.dt.hour.values
    rush = np.exp(-0.5 * ((h - 8) / 1.5) ** 2) + np.exp(-0.5 * ((h - 17.5) / 1.8) ** 2)
    speed = 28 - 9 * rush - 25 * x.snowfall_1h_in.values - 30 * x.rain_1h_in.values + rng.normal(0, 1.2, len(x))
    rows.append(pd.DataFrame({"hour": x.time_nyc.dt.strftime("%Y-%m-%d %H:%M:%S"), "borough": b,
                              "mean_speed": np.clip(speed, 3, None), "mean_travel_time": 100.0,
                              "valid_observations": rng.integers(200, 400, len(x))}))
pd.concat(rows).to_sql("traffic_historical", con, index=False)
con.commit(); con.close()

for extra in ([], ["--live"]):
    r = subprocess.run([sys.executable, "main.py", "--db", db, "--out", os.path.join(tmp, "out")] + extra,
                       capture_output=True, text=True)
    print(r.stdout[-2500:], r.stderr[-1500:])
    assert r.returncode == 0, "run failed"
shutil.rmtree(tmp)
print("OK")
