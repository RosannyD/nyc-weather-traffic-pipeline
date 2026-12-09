"""Bridge between the team's SQLite pipeline (data/pipeline.db) and the congestion model.

Reads   weather_historical   hourly weather per borough (2021-12 ->)
        traffic_historical   hourly mean speed per borough (written by refresh_traffic.py)
        weather_6h_features  latest ~6h-ahead weather forecast per borough (for live predictions)
        subway_hourly        hourly corridor ridership  (written by refresh_mta.py)  -> crowding index
        lirr_hourly          hourly trip-level max occupancy (refresh_mta.py)       -> crowding index
Returns the hourly frame the model expects (see data.py): snow_mm, rain_mm, temp_c, snow_depth_cm and one
column per mode that has data: tt_car (minutes), tt_subway / tt_lirr (crowding index, NOT minutes), dem_*.
"""
import sqlite3

import numpy as np
import pandas as pd

IN_TO_MM = 25.4
IN_TO_CM = 2.54


def _connect(db_path):
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def _snow_cover(snow_mm, temp_c):
    """Snow depth (cm) from hourly snowfall: slow decay, fast melt above freezing (same rule as data.py)."""
    depth, out = 0.0, []
    for s, t in zip(np.nan_to_num(snow_mm), np.nan_to_num(temp_c, nan=5.0)):
        depth = depth * 0.985 + s
        if t > 1.0:
            depth *= 0.90
        out.append(min(depth, 40.0))
    return np.array(out)


def _read_optional(con, sql, params=()):
    """Return a DataFrame, or None when the table does not exist yet."""
    try:
        return pd.read_sql_query(sql, con, params=params)
    except (pd.errors.DatabaseError, sqlite3.OperationalError):
        return None


def _crowding_index(series, weekday_mask, floor=5.0):
    """100 * value / 95th percentile of weekday hours. The floor keeps overnight hours from producing huge % changes."""
    scale = series[weekday_mask].quantile(0.95)
    return (100 * series / scale).clip(lower=floor)


def load_from_pipeline_db(db_path="data/pipeline.db", weather_borough="Queens",
                          traffic_boroughs=("Queens", "Manhattan"), route_miles=12.0, include_car=True):
    """Hourly model input from pipeline.db. Car travel time = route_miles / observation-weighted mean speed
    (percent change does not depend on route_miles). Subway and LIRR are crowding indexes from refresh_mta.py."""
    con = _connect(db_path)
    try:
        w = pd.read_sql_query("SELECT * FROM weather_historical WHERE borough = ?", con, params=(weather_borough,))
        marks = ",".join("?" * len(traffic_boroughs))
        t = (_read_optional(con, f"SELECT hour, mean_speed, valid_observations FROM traffic_historical "
                                 f"WHERE borough IN ({marks})", tuple(traffic_boroughs)) if include_car else None)
        sub = _read_optional(con, "SELECT hour, ridership FROM subway_hourly")
        lirr = _read_optional(con, "SELECT hour, mean_occupancy, trips FROM lirr_hourly")
    finally:
        con.close()
    have = {"car": t is not None and not t.empty, "subway": sub is not None and not sub.empty,
            "lirr": lirr is not None and not lirr.empty}
    if not any(have.values()):
        raise RuntimeError("No mode data found. Run refresh_traffic.py (traffic_historical) and/or "
                           "refresh_mta.py collect (subway_hourly, lirr_hourly) first.")

    # --- weather (inches/F -> mm/C). Snowfall is inches of snow (Open-Meteo, precipitation_unit=inch); ~10:1 ratio.
    w["time_nyc"] = pd.to_datetime(w["time_nyc"])
    w = w.drop_duplicates("time_nyc").set_index("time_nyc").sort_index()
    df = pd.DataFrame(index=w.index)
    df["temp_c"] = (w["temp_f"] - 32) * 5 / 9
    df["rain_mm"] = w["rain_1h_in"] * IN_TO_MM
    df["snow_mm"] = w["snowfall_1h_in"] * IN_TO_CM
    df = df.asfreq("h").interpolate(limit=3)
    df["snow_depth_cm"] = _snow_cover(df["snow_mm"].values, df["temp_c"].values)
    df.index.name = "timestamp"
    weekday = pd.Series(df.index.dayofweek < 5, index=df.index)

    if have["car"]:
        t["hour"] = pd.to_datetime(t["hour"])
        t["sw"] = t["mean_speed"] * t["valid_observations"]
        g = t.groupby("hour")[["sw", "valid_observations"]].sum()
        speed = (g["sw"] / g["valid_observations"]).clip(lower=2.0)
        df["tt_car"] = (route_miles / speed * 60).reindex(df.index)
    if have["subway"]:
        r = sub.assign(hour=pd.to_datetime(sub["hour"])).groupby("hour")["ridership"].sum().reindex(df.index)
        df["dem_subway"] = r
        df["tt_subway"] = _crowding_index(r, weekday)
    if have["lirr"]:
        x = lirr.assign(hour=pd.to_datetime(lirr["hour"])).groupby("hour").agg(
            occ=("mean_occupancy", "mean"), trips=("trips", "sum")).reindex(df.index)
        occ = x["occ"] * 100 if x["occ"].max() <= 1.5 else x["occ"]          # fraction of capacity -> percent
        pct = occ if occ.max() <= 100.5 else 100 * occ / occ.quantile(0.95)    # % of capacity
        df["dem_lirr"] = x["trips"]
        df["tt_lirr"] = pct.clip(lower=5.0)

    tt_cols = [c for c in df.columns if c.startswith("tt_")]
    valid = df[tt_cols].notna().any(axis=1)
    df = df.loc[valid.idxmax(): valid[::-1].idxmax()].copy()
    for c in tt_cols:
        df[c] = df[c].interpolate(limit=3)
    return df


def latest_forecast(db_path="data/pipeline.db", borough="Queens", last_depth_cm=0.0):
    """Forecast dict for model.predict(forecast=...) from weather_6h_features, plus its target timestamp.
    The table stores 3-hour totals; they are converted to per-hour rates."""
    con = _connect(db_path)
    try:
        f = pd.read_sql_query("SELECT * FROM weather_6h_features WHERE borough = ?", con, params=(borough,))
    finally:
        con.close()
    if f.empty:
        raise RuntimeError(f"weather_6h_features has no row for {borough}")
    r = f.iloc[0]
    snow, temp = float(r["snow_3h_mm"]) / 3, (float(r["temp_f"]) - 32) * 5 / 9
    depth = last_depth_cm
    for _ in range(6):                      # carry snow cover forward 6h under the forecast conditions
        depth = depth * 0.985 + snow
        if temp > 1.0:
            depth *= 0.90
    fc = {"snow_mm": snow, "rain_mm": float(r["rain_3h_mm"]) / 3, "temp_c": temp, "snow_depth_cm": min(depth, 40.0)}
    return fc, pd.Timestamp(str(r["time_nyc"])[:19])
