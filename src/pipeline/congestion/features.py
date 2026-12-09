"""Feature engineering: everything the model knows at time t about time t + 6h."""
import numpy as np
import pandas as pd

from config import HORIZON_H
from data import offday

WEATHER = ["snow_mm", "rain_mm", "temp_c", "snow_depth_cm"]


def simulate_forecast(df, horizon=HORIZON_H, seed=7):
    """Imperfect weather forecast for t+horizon, aligned at row t.
    Real use: replace with NWS/NOAA forecast values for the target hour."""
    rng = np.random.default_rng(seed)
    fc = df[WEATHER].rolling(3, center=True, min_periods=1).mean().shift(-horizon)   # timing error
    for c in ("snow_mm", "rain_mm", "snow_depth_cm"):
        fc[c] = fc[c] * np.exp(rng.normal(0, 0.35, len(fc)))                          # intensity error
    fc["temp_c"] = fc["temp_c"] + rng.normal(0, 1.5, len(fc))
    return fc


def hist_tables(train_df, mode):
    """Typical travel time / demand per (hour, weekday-vs-offday). Fit on training data only."""
    dem = train_df[f"dem_{mode}"].values if f"dem_{mode}" in train_df else np.nan   # demand is optional
    g = pd.DataFrame({"h": train_df.index.hour, "o": offday(train_df.index),
                      "tt": train_df[f"tt_{mode}"].values, "dem": dem})
    return g.groupby(["h", "o"]).mean()


def _lookup(g, col, hours, offs):
    return g[col].reindex(pd.MultiIndex.from_arrays([hours, offs], names=["h", "o"])).values


def build_features(df, mode, hist, forecast, horizon=HORIZON_H):
    idx = df.index
    tidx = idx + pd.Timedelta(hours=horizon)
    off_now, off_t = offday(idx), offday(tidx)
    h_now, h_t = idx.hour.values, tidx.hour.values
    tt = df[f"tt_{mode}"]

    X = pd.DataFrame(index=idx)
    # time context now and at the target time (t + 6h)
    X["hour_sin"], X["hour_cos"] = np.sin(2 * np.pi * h_now / 24), np.cos(2 * np.pi * h_now / 24)
    X["dow_now"], X["off_now"] = idx.dayofweek.values, off_now
    X["am_rush_now"] = ((h_now >= 6) & (h_now <= 9) & (off_now == 0)).astype(int)
    X["pm_rush_now"] = ((h_now >= 15) & (h_now <= 19) & (off_now == 0)).astype(int)
    X["t_hour_sin"], X["t_hour_cos"] = np.sin(2 * np.pi * h_t / 24), np.cos(2 * np.pi * h_t / 24)
    X["t_dow"], X["t_off"] = tidx.dayofweek.values, off_t
    X["t_am_rush"] = ((h_t >= 6) & (h_t <= 9) & (off_t == 0)).astype(int)
    X["t_pm_rush"] = ((h_t >= 15) & (h_t <= 19) & (off_t == 0)).astype(int)
    # weather now and forecast for the target time
    fc = forecast.reindex(idx)
    for w in WEATHER:
        X[w] = df[w].values
        X["f_" + w] = fc[w].values
    # current state of the mode
    X["tt_now"] = tt.values
    for lag in (1, 3, 6, 24):
        X[f"tt_lag{lag}"] = tt.shift(lag).values
    X["tt_roll6"] = tt.rolling(6).mean().values
    X["dem_now"] = df[f"dem_{mode}"].values if f"dem_{mode}" in df else np.nan
    # historical patterns
    X["hist_tt_target"] = _lookup(hist, "tt", h_t, off_t)
    X["hist_tt_now"] = _lookup(hist, "tt", h_now, off_now)
    X["hist_dem_target"] = _lookup(hist, "dem", h_t, off_t)
    X["hist_dem_now"] = _lookup(hist, "dem", h_now, off_now)
    X["tt_vs_typical"] = X["tt_now"] - X["hist_tt_now"]
    return X
