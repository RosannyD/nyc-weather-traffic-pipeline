"""NYC six-hour congestion-change forecaster: Car vs Subway (E) vs LIRR on Jamaica -> Midtown.
Run from this folder (src/pipeline/congestion):

    python main.py                                   # synthetic data, auto-picked snowy test-year scenario
    python main.py --db ../../../data/pipeline.db    # team pipeline data (backtest on the last 20%)
    python main.py --db ../../../data/pipeline.db --live   # forecast for the latest data hour
    python main.py --data my_hourly.csv --train-end "2024-12-31 23:00"
"""
import argparse
import os

import pandas as pd

from config import HORIZON_H, MODES, TRAIN_END
from data import load_data
from model import CongestionForecaster
from pipeline_adapter import latest_forecast, load_from_pipeline_db
from plots import plot_backtest, plot_scenario
import recommend
from recommend import forecast_card


def pick_origin(fc_model, train_end):
    f = fc_model.fc_full
    cand = f[(f.index > train_end) & f.index.hour.isin([7, 10, 12]) & (f.index.dayofweek < 5) & (f["snow_mm"] >= 0.3)]
    if cand.empty:
        cand = f[f.index > train_end].dropna()
    s = cand["snow_mm"].sort_values()
    return s.index[len(s) // 2]      # a typical (median) storm, not the extreme one


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", help="CSV of real hourly data (schema in data.py); default = synthetic")
    ap.add_argument("--when", help="forecast origin, e.g. '2025-02-10 12:00' (default: auto-pick)")
    ap.add_argument("--db", help="team SQLite pipeline (data/pipeline.db) instead of synthetic data")
    ap.add_argument("--live", action="store_true", help="with --db: train on all data, forecast from the newest hour")
    ap.add_argument("--residual", action="store_true", help="experimental: predict the gap from the typical value instead of the raw level")
    ap.add_argument("--calibrate", action="store_true", help="calibrate the 80%% range on a held-back slice of the training data")
    ap.add_argument("--no-car", action="store_true", help="with --db: ignore traffic_historical, model subway/LIRR only")
    ap.add_argument("--route-miles", type=float, default=12.0, help="only scales minutes, not percent change")
    ap.add_argument("--weather-borough", default="Queens")
    ap.add_argument("--traffic-boroughs", default="Queens,Manhattan")
    ap.add_argument("--train-end", default=None, help="default: 80/20 chronological split (synthetic: " + TRAIN_END + ")")
    ap.add_argument("--out", default="outputs")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    if a.db:
        df = load_from_pipeline_db(a.db, a.weather_borough, tuple(a.traffic_boroughs.split(",")), a.route_miles,
                                  include_car=not a.no_car)
        default_end = df.index[int(len(df) * 0.8)]
    else:
        df, default_end = load_data(a.data), pd.Timestamp(TRAIN_END)
    primary = next(c for c in df.columns if c.startswith("tt_"))      # first mode that has data
    if a.live:
        default_end = df[primary].last_valid_index()
    train_end = pd.Timestamp(a.train_end) if a.train_end else default_end
    if a.db:
        if "tt_car" in df.columns:
            recommend.ROUTE_NAME = f"{a.traffic_boroughs.replace(',', ' + ')} (borough-average DOT speeds)"
            MODES["car"]["label"] = "Car (borough-average speed)"
        else:
            recommend.ROUTE_NAME = "Jamaica corridor (subway + LIRR crowding)"
        MODES["subway"].update(kind="crowding", label="Subway crowding (corridor ridership vs peak)")
        MODES["lirr"].update(kind="crowding", label="LIRR crowding (avg max trip occupancy)")
    print(f"Data: {df.index.min():%Y-%m-%d} to {df.index.max():%Y-%m-%d} ({len(df):,} hourly rows); "
          f"train <= {train_end:%Y-%m-%d}, test after")

    fc = CongestionForecaster(HORIZON_H, residual=a.residual, calibrate=a.calibrate).fit(df, train_end)

    if not a.live:
        metrics = fc.evaluate(train_end + pd.Timedelta(hours=1))
        metrics.to_csv(f"{a.out}/metrics.csv")
        pd.set_option("display.width", 200, "display.max_columns", 20, "display.float_format", "{:.2f}".format)
        print("\nHeld-out accuracy (error of the 6h-ahead forecast; lower is better):")
        print(metrics.T.to_string())

    if a.live:
        origin = df[primary].last_valid_index()
        wx, target = latest_forecast(a.db, a.weather_borough, df.loc[origin, "snow_depth_cm"])
        print(f"Live: latest data hour {origin}; weather forecast valid {target}")
        if abs((target - origin).total_seconds()) > 9 * 3600:
            print("WARNING: weather_6h_features is not ~6h after the newest data hour; "
                  "refresh both (refresh_traffic.py and the weather fetch) before trusting this forecast.")
        res = fc.predict(df, origin, forecast=wx)
    else:
        origin = pd.Timestamp(a.when) if a.when else pick_origin(fc, train_end)
        res = fc.predict(df, origin)
        wx = fc.fc_full.loc[origin]
    print("\n" + forecast_card(res, origin, HORIZON_H, wx))

    plot_scenario(res, origin, f"{a.out}/scenario_forecast.png")
    if not a.live:
        plot_backtest(fc, origin, f"{a.out}/backtest.png")
    print(f"\nSaved figures/metrics to {a.out}/")


if __name__ == "__main__":
    main()
