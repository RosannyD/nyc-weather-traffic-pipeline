"""How much do snow, rain and freezing temperatures move subway / LIRR crowding (and car travel time)?

Mirrors the team's weather EDA: compares each hour with the typical value for that day-of-week and hour, then
averages the difference by weather condition. Run after refresh_mta.py has filled the tables.

    python mta_weather_eda.py ../../../data/pipeline.db            # prints + saves outputs/mta_weather_effects.csv
    python mta_weather_eda.py ../../../data/pipeline.db --write-db # also writes table mta_weather_effects
"""
import argparse
import os
import sqlite3

import numpy as np
import pandas as pd

from pipeline_adapter import load_from_pipeline_db


def weather_effects(df):
    rows = []
    cond = {"snow": df["snow_mm"] > 0.2,
            "rain": (df["rain_mm"] > 0.2) & (df["snow_mm"] <= 0.2),
            "freezing, dry": (df["temp_c"] <= 0) & (df["snow_mm"] <= 0.2) & (df["rain_mm"] <= 0.2)}
    cond["clear/mild"] = ~(cond["snow"] | cond["rain"] | cond["freezing, dry"])
    how = df.index.dayofweek * 24 + df.index.hour
    rush = (df.index.dayofweek < 5) & (np.isin(df.index.hour, [7, 8, 9, 16, 17, 18]))
    for col in [c for c in df.columns if c.startswith("tt_")]:
        typical = df[col].groupby(how).transform("median")
        anomaly = (df[col] / typical - 1) * 100
        for period, mask in (("all hours", np.ones(len(df), bool)), ("rush hours", rush)):
            for name, c in cond.items():
                sel = c.values & mask & anomaly.notna().values
                rows.append({"mode": col[3:], "period": period, "condition": name, "hours": int(sel.sum()),
                             "mean_vs_typical_pct": anomaly[sel].mean() if sel.any() else np.nan})
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--weather-borough", default="Queens")
    ap.add_argument("--write-db", action="store_true")
    ap.add_argument("--out", default="outputs")
    a = ap.parse_args()
    out = weather_effects(load_from_pipeline_db(a.db, a.weather_borough))
    os.makedirs(a.out, exist_ok=True)
    out.to_csv(f"{a.out}/mta_weather_effects.csv", index=False)
    print("mean % difference vs typical for that day-of-week/hour (car: minutes; subway/LIRR: crowding index):")
    print(out.pivot_table(index=["mode", "period"], columns="condition", values="mean_vs_typical_pct")
          .map(lambda v: f"{v:+.1f}").to_string())
    print("\nhours per condition (all hours):\n",
          out[out.period == "all hours"].pivot_table(index="mode", columns="condition", values="hours").astype(int).to_string())
    if a.write_db:
        con = sqlite3.connect(a.db)
        out.to_sql("mta_weather_effects", con, if_exists="replace", index=False)
        con.close()


if __name__ == "__main__":
    main()
