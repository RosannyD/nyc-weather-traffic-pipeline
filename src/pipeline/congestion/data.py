"""Data loading + a synthetic hourly data generator for the Jamaica -> Midtown corridor.

Real data schema (hourly, one row per hour, index = timestamp):
    snow_mm, rain_mm, temp_c, snow_depth_cm            weather (e.g. NOAA, Central Park / JFK)
    tt_car, tt_subway, tt_lirr                         typical door-to-door minutes on the corridor
    dem_car, dem_subway, dem_lirr                      demand index (vehicle counts / ridership)
"""
import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from config import MODES, DATA_START, DATA_END

_HOLIDAYS = USFederalHolidayCalendar().holidays(start="2020-01-01", end="2035-12-31").values


def is_holiday(idx):
    return np.isin(idx.normalize().values, _HOLIDAYS).astype(int)


def offday(idx):
    """1 on weekends and US federal holidays (off-peak commute pattern)."""
    return ((idx.dayofweek.values >= 5) | (is_holiday(idx) == 1)).astype(int)


def demand_profile(idx):
    h = idx.hour.values.astype(float)
    am = np.exp(-0.5 * ((h - 8.0) / 1.3) ** 2)
    pm = np.exp(-0.5 * ((h - 17.5) / 1.6) ** 2)
    mid = 0.35 * np.exp(-0.5 * ((h - 13.0) / 3.5) ** 2)
    weekday = np.clip(am + pm + mid + 0.08, 0, 1.1)
    weekend = 0.12 + 0.45 * np.exp(-0.5 * ((h - 14.0) / 4.0) ** 2)
    return np.where(offday(idx) == 1, weekend, weekday)


def simulate_weather(idx, rng):
    n = len(idx)
    doy, hour = idx.dayofyear.values, idx.hour.values
    temp = 12.5 - 12.5 * np.cos(2 * np.pi * (doy - 15) / 365.25) + 3.5 * np.sin(2 * np.pi * (hour - 9) / 24)
    ar = np.zeros(n)
    for i in range(1, n):
        ar[i] = 0.98 * ar[i - 1] + rng.normal(0, 0.6)
    temp = temp + ar

    precip = np.zeros(n)
    remaining, intensity = 0, 0.0
    for i in range(n):
        if remaining <= 0 and rng.random() < 0.015:
            storm = rng.random() < 0.08            # occasional big storm: longer + heavier
            remaining = rng.geometric(1 / (14 if storm else 7))
            intensity = rng.gamma(1.5, 1.0) * (2.5 if storm else 1.0)
        if remaining > 0:
            precip[i] = intensity * rng.uniform(0.6, 1.4)
            remaining -= 1

    snow = np.where(temp < 1.0, precip, 0.0)
    rain = np.where(temp < 1.0, 0.0, precip)
    depth = np.zeros(n)
    for i in range(1, n):
        depth[i] = depth[i - 1] * 0.985 + snow[i]
        if temp[i] > 1.0:
            depth[i] *= 0.90
    return pd.DataFrame({"snow_mm": snow, "rain_mm": rain, "temp_c": temp,
                         "snow_depth_cm": np.minimum(depth, 40)}, index=idx)


def generate_synthetic(start=DATA_START, end=DATA_END, seed=42):
    """Hourly synthetic data with realistic structure: rush hours, weekends/holidays,
    snow/rain (incl. lingering snow cover), autocorrelated noise and random incidents."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, end, freq="h", name="timestamp")
    df = simulate_weather(idx, rng)
    d = demand_profile(idx)
    snow, rain, depth = df["snow_mm"].values, df["rain_mm"].values, df["snow_depth_cm"].values

    for mode, p in MODES.items():
        mult = (1 + p["rush"] * d
                + p["snow"] * np.minimum(snow, 6) * (1 + 0.7 * d)
                + p["snow_depth"] * np.minimum(depth, 15)
                + p["rain"] * np.minimum(rain, 6) * (1 + 0.4 * d))
        ar, inc = np.zeros(len(idx)), np.zeros(len(idx))
        for i in range(1, len(idx)):
            ar[i] = 0.8 * ar[i - 1] + rng.normal(0, p["noise"])
            inc[i] = inc[i - 1] * 0.6
            if rng.random() < p["incident_p"]:
                inc[i] += rng.uniform(0.1, 0.4) * p["incident_size"]
        df[f"tt_{mode}"] = np.round(p["base_min"] * mult * (1 + ar + inc), 2)
        drop = 1 - p["dem_drop"] * np.minimum(snow, 4) / 4
        df[f"dem_{mode}"] = np.round(100 * d * drop * rng.normal(1, 0.05, len(idx)), 2)
    return df


def load_data(path=None, cache="data/nyc_corridor_hourly.csv"):
    import os
    path = path or (cache if os.path.exists(cache) else None)
    if path is None:
        df = generate_synthetic()
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        df.to_csv(cache)
        return df
    df = pd.read_csv(path, index_col="timestamp", parse_dates=True).asfreq("h")
    need = ["snow_mm", "rain_mm", "temp_c", "snow_depth_cm"]
    missing = [c for c in need if c not in df.columns]
    if missing or not any(f"tt_{m}" in df.columns for m in MODES):
        raise ValueError(f"{path}: need columns {need} and at least one tt_<mode> ({list(MODES)}); missing {missing}")
    return df.interpolate(limit=3)
