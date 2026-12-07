import sqlite3
import pandas as pd

DB_PATH = "data/pipeline.db"

conn = sqlite3.connect(DB_PATH)

hist = pd.read_sql("SELECT * FROM weather_historical", conn)
fcst_cols = [c[1] for c in conn.execute("PRAGMA table_info(weather_6h_features)").fetchall()]
fcst = pd.read_sql("SELECT * FROM weather_6h_features", conn)
conn.close()

ts = pd.to_datetime(hist["time_nyc"])
hist["year"] = ts.dt.year
hist["month"] = ts.dt.month
hist["hour"] = ts.dt.hour
hist["is_weekday"] = ts.dt.day_of_week < 5
hist["is_rush_hour"] = hist["is_weekday"] & (
    hist["hour"].between(7, 10) | hist["hour"].between(16, 19)
)

print("=== 1. RUSH HOUR VS. NON-RUSH HOUR SEVERE WEATHER RATES (WEEKDAYS) ===")
wkdy = hist[hist["is_weekday"]]
rush_summary = (
    wkdy.groupby("is_rush_hour", as_index=False)
    .agg(
        hours=("time_nyc", "count"),
        avg_temp_f=("temp_f", "mean"),
        avg_precip_1h_in=("precip_1h_in", "mean"),
        max_precip_3h_in=("precip_3h_in", "max"),
        high_precip_pct=("high_precip_flag", lambda s: round(100 * s.mean(), 2)),
        high_wind_pct=("high_wind_flag", lambda s: round(100 * s.mean(), 2)),
        freezing_pct=("freezing_flag", lambda s: round(100 * s.mean(), 2)),
    )
)
rush_summary["window"] = rush_summary["is_rush_hour"].map(
    {True: "Weekday Rush (7-10a, 4-7p)", False: "Weekday Off-Peak"}
)
print(rush_summary.drop(columns=["is_rush_hour"]).to_string(index=False))

print("\n=== 2. BOROUGH RUSH-HOUR RISK RATES ===")
borough_rush = (
    wkdy[wkdy["is_rush_hour"]]
    .groupby("borough", as_index=False)
    .agg(
        rush_hours=("time_nyc", "count"),
        precip_3h_mean=("precip_3h_in", "mean"),
        high_precip_pct=("high_precip_flag", lambda s: round(100 * s.mean(), 2)),
        high_wind_pct=("high_wind_flag", lambda s: round(100 * s.mean(), 2)),
        freezing_pct=("freezing_flag", lambda s: round(100 * s.mean(), 2)),
        snow_hours=("snowfall_1h_in", lambda s: int((s > 0).sum())),
    )
    .sort_values("high_precip_pct", ascending=False)
)
print(borough_rush.to_string(index=False))

print("\n=== 3. MONTHLY SEASONALITY (ALL BOROUGHS COMBINED) ===")
monthly = (
    hist.groupby("month", as_index=False)
    .agg(
        avg_temp_f=("temp_f", "mean"),
        avg_precip_1h_in=("precip_1h_in", "mean"),
        high_precip_pct=("high_precip_flag", lambda s: round(100 * s.mean(), 2)),
        high_wind_pct=("high_wind_flag", lambda s: round(100 * s.mean(), 2)),
        freezing_pct=("freezing_flag", lambda s: round(100 * s.mean(), 2)),
    )
)
print(monthly.to_string(index=False))

print("\n=== 4. RISK FLAG CO-OCCURRENCE (SHARE OF ALL HISTORICAL ROWS) ===")
flags = hist[["high_precip_flag", "high_wind_flag", "freezing_flag"]]
print((flags.mean() * 100).round(2).rename("pct_of_rows").to_frame())
print("\nAny active flag (%):", round(100 * (flags.sum(axis=1) > 0).mean(), 2))
print("2+ active flags (%):", round(100 * (flags.sum(axis=1) >= 2).mean(), 2))

print("\n=== 5. SCHEMA & MEAN COMPARISON WITH weather_6h_features ===")
print("weather_6h_features columns:", fcst_cols)
print("weather_6h_features row count:", len(fcst))
shared_num = [
    c for c in ["temp_f", "feels_like_f", "humidity_pct", "precip_1h_in", "precip_3h_in", "wind_speed_mph", "wind_gust_mph"]
    if c in hist.columns and c in fcst.columns
]
if shared_num:
    comp = pd.DataFrame({
        "hist_mean": hist[shared_num].mean(),
        "fcst_mean": fcst[shared_num].mean(),
        "hist_max": hist[shared_num].max(),
        "fcst_max": fcst[shared_num].max(),
    }).round(3)
    print(comp)

print("\n=== 6. AM VS. PM WEEKDAY RUSH HOUR BREAKDOWN ===")
wkdy = hist[hist["is_weekday"]].copy()
wkdy["rush_period"] = "Off-Peak"
wkdy.loc[wkdy["hour"].between(7, 10), "rush_period"] = "AM Rush (7-10a)"
wkdy.loc[wkdy["hour"].between(16, 19), "rush_period"] = "PM Rush (4-7p)"

period_summary = (
    wkdy.groupby("rush_period", as_index=False)
    .agg(
        hours=("time_nyc", "count"),
        avg_temp_f=("temp_f", "mean"),
        precip_3h_mean=("precip_3h_in", "mean"),
        precip_3h_p95=("precip_3h_in", lambda s: s.quantile(0.95)),
        wind_gust_mean=("wind_gust_mph", "mean"),
        wind_gust_p95=("wind_gust_mph", lambda s: s.quantile(0.95)),
        high_precip_pct=("high_precip_flag", lambda s: round(100 * s.mean(), 2)),
        high_wind_pct=("high_wind_flag", lambda s: round(100 * s.mean(), 2)),
        freezing_pct=("freezing_flag", lambda s: round(100 * s.mean(), 2)),
    )
)
print(period_summary.to_string(index=False))

print("\n=== 7. BOROUGH x RUSH PERIOD SEVERE WEATHER ===")
borough_period = (
    wkdy[wkdy["rush_period"] != "Off-Peak"]
    .groupby(["borough", "rush_period"], as_index=False)
    .agg(
        high_precip_pct=("high_precip_flag", lambda s: round(100 * s.mean(), 2)),
        high_wind_pct=("high_wind_flag", lambda s: round(100 * s.mean(), 2)),
        freezing_pct=("freezing_flag", lambda s: round(100 * s.mean(), 2)),
        max_gust_mph=("wind_gust_mph", "max"),
    )
    .sort_values(["rush_period", "high_wind_pct"], ascending=[True, False])
)
print(borough_period.to_string(index=False))

print("\n=== 8. FEATURE & FLAG CORRELATION MATRIX (ALL HISTORICAL ROWS) ===")
corr_cols = [
    c for c in [
        "temp_f",
        "feels_like_f",
        "humidity_pct",
        "precip_1h_in",
        "precip_3h_in",
        "snowfall_1h_in",
        "wind_speed_mph",
        "wind_gust_mph",
        "high_precip_flag",
        "high_wind_flag",
        "freezing_flag",
    ]
    if c in hist.columns
]
corr_matrix = hist[corr_cols].corr(numeric_only=True).round(3)
print(corr_matrix.to_string())

print("\n=== 9. HIGHEST CORRELATION PAIRS (|r| >= 0.30, EXCLUDING SELF) ===")
pairs = []
for i, c1 in enumerate(corr_cols):
    for c2 in corr_cols[i + 1:]:
        r = corr_matrix.loc[c1, c2]
        if abs(r) >= 0.30:
            pairs.append((c1, c2, r, abs(r)))
pairs.sort(key=lambda x: x[3], reverse=True)
if pairs:
    pairs_df = pd.DataFrame(pairs, columns=["var_1", "var_2", "pearson_r", "abs_r"]).drop(columns=["abs_r"])
    print(pairs_df.to_string(index=False))
else:
    print("No pairs with |r| >= 0.30")

print("\n=== 10. PERSISTING EDA SUMMARY TABLES TO data/pipeline.db ===")
conn = sqlite3.connect(DB_PATH)
try:
    rush_summary.drop(columns=["is_rush_hour"]).to_sql(
        "weather_eda_rush_summary", conn, if_exists="replace", index=False
    )
    borough_rush.to_sql(
        "weather_eda_borough_rush", conn, if_exists="replace", index=False
    )
    monthly.to_sql(
        "weather_eda_monthly", conn, if_exists="replace", index=False
    )
    flag_summary = (
        (flags.mean() * 100)
        .round(2)
        .reset_index()
        .rename(columns={"index": "flag_name", 0: "pct_of_rows"})
    )
    flag_summary.to_sql(
        "weather_eda_flag_summary", conn, if_exists="replace", index=False
    )
    period_summary.to_sql(
        "weather_eda_rush_period", conn, if_exists="replace", index=False
    )
    borough_period.to_sql(
        "weather_eda_borough_period", conn, if_exists="replace", index=False
    )
    corr_matrix.reset_index().rename(columns={"index": "feature"}).to_sql(
        "weather_eda_correlations", conn, if_exists="replace", index=False
    )
    if pairs:
        pairs_df.to_sql(
            "weather_eda_top_correlations", conn, if_exists="replace", index=False
        )
    conn.commit()
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'weather_eda_%' ORDER BY name"
        ).fetchall()
    ]
    print("Saved EDA tables:", tables)
finally:
    conn.close()