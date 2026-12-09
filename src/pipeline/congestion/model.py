"""Six-hour-ahead travel-time model (one gradient-boosting model set per mode)."""
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from config import MODES, HORIZON_H
from features import WEATHER, build_features, hist_tables, simulate_forecast


@dataclass
class ModeForecast:
    mode: str
    label: str
    current_min: float
    predicted_min: float
    p10_min: float
    p90_min: float
    pct: float            # congestion change, % = (pred - now) / now * 100
    pct_lo: float
    pct_hi: float
    drivers: dict         # factor -> approx. percentage points of the change it explains


def _gbm(quantile=None):
    kw = dict(learning_rate=0.06, max_iter=350, max_depth=6, min_samples_leaf=40,
              l2_regularization=1.0, random_state=0)
    if quantile is not None:
        kw.update(loss="quantile", quantile=quantile)
    return HistGradientBoostingRegressor(**kw)


def pct_change(pred, now):
    return (pred - now) / now * 100


class CongestionForecaster:
    def __init__(self, horizon=HORIZON_H):
        self.h = horizon

    # ---------------------------------------------------------------- training
    def fit(self, df, train_end):
        train_end = pd.Timestamp(train_end)
        self.modes = [m for m in MODES if f"tt_{m}" in df.columns]   # modes with data
        self.fc_full = simulate_forecast(df, self.h)
        self.hist, self.X, self.y, self.models, self.cols = {}, {}, {}, {}, {}
        for m in self.modes:
            self.hist[m] = hist_tables(df.loc[:train_end], m)
            X = build_features(df, m, self.hist[m], self.fc_full, self.h)
            y = df[f"tt_{m}"].shift(-self.h)
            ok = (X.index <= train_end - pd.Timedelta(hours=self.h)) & y.notna().values \
                 & X["tt_lag24"].notna().values & X["f_snow_mm"].notna().values
            self.X[m], self.y[m] = X, y
            # skip features with no data at all (e.g. demand when only travel times are available)
            self.cols[m] = [c for c in X.columns if X.loc[ok, c].notna().any()]
            Xtr = X.loc[ok, self.cols[m]]
            self.models[m] = {"point": _gbm().fit(Xtr, y[ok]),
                              "lo": _gbm(0.10).fit(Xtr, y[ok]),
                              "hi": _gbm(0.90).fit(Xtr, y[ok])}
        return self

    def _predict_rows(self, m, X):
        X = X[self.cols[m]]
        pt = self.models[m]["point"].predict(X)
        lo = np.minimum(self.models[m]["lo"].predict(X), pt)
        hi = np.maximum(self.models[m]["hi"].predict(X), pt)
        return pt, lo, hi

    # -------------------------------------------------------------- evaluation
    def evaluate(self, test_start):
        rows = []
        for m in self.modes:
            X, y = self.X[m], self.y[m]
            te = (X.index >= pd.Timestamp(test_start)) & y.notna().values & X["f_snow_mm"].notna().values
            Xt, yt = X[te], y[te]
            pt, lo, hi = self._predict_rows(m, Xt)
            now, hist = Xt["tt_now"].values, Xt["hist_tt_target"].values
            true_pct, pred_pct = pct_change(yt.values, now), pct_change(pt, now)
            snow = (Xt["f_snow_mm"] > 0.5).values
            rows.append({
                "mode": m, "n_test": int(te.sum()),
                "MAE min (model)": np.abs(yt.values - pt).mean(),
                "MAE min (persistence)": np.abs(yt.values - now).mean(),
                "MAE min (hist. avg)": np.abs(yt.values - hist).mean(),
                "MAE %-pts (model)": np.abs(true_pct - pred_pct).mean(),
                "MAE %-pts (persistence)": np.abs(true_pct).mean(),
                "MAE %-pts snow (model)": np.abs(true_pct - pred_pct)[snow].mean() if snow.any() else np.nan,
                "MAE %-pts snow (persistence)": np.abs(true_pct)[snow].mean() if snow.any() else np.nan,
                "80% interval coverage": ((yt.values >= lo) & (yt.values <= hi)).mean(),
            })
        return pd.DataFrame(rows).set_index("mode")

    def backtest_series(self, m, start, end):
        X, y = self.X[m], self.y[m]
        sel = (X.index >= pd.Timestamp(start)) & (X.index <= pd.Timestamp(end)) & y.notna().values
        Xs = X[sel]
        pt, lo, hi = self._predict_rows(m, Xs)
        return pd.DataFrame({"target_time": Xs.index + pd.Timedelta(hours=self.h), "actual": y[sel].values,
                             "pred": pt, "lo": lo, "hi": hi, "now": Xs["tt_now"].values})

    # -------------------------------------------------------------- prediction
    def predict(self, df, ts, forecast=None):
        """Forecast change at ts + horizon for every mode.
        forecast: dict with snow_mm, rain_mm, temp_c, snow_depth_cm expected at ts+horizon.
        If None, the (simulated) historical forecast for that hour is used (backtest mode)."""
        ts = pd.Timestamp(ts)
        window = df.loc[ts - pd.Timedelta(hours=72): ts]
        fc = pd.DataFrame(np.nan, index=window.index, columns=WEATHER)
        fc.iloc[-1] = self.fc_full.loc[ts, WEATHER].values if forecast is None else [forecast[w] for w in WEATHER]
        out = {}
        for m in self.modes:
            cfg = MODES[m]
            x = build_features(window, m, self.hist[m], fc, self.h).iloc[[-1]]
            (pt,), (lo,), (hi,) = self._predict_rows(m, x)
            now = float(x["tt_now"].iloc[0])
            out[m] = ModeForecast(m, cfg["label"], now, pt, lo, hi, pct_change(pt, now),
                                  pct_change(lo, now), pct_change(hi, now), self._drivers(m, x, pt, now))
        return out

    def _drivers(self, m, x, pred, now):
        """Counterfactual attribution: re-predict with one factor group neutralised.
        Groups overlap (they're correlated), so the numbers are approximate, not additive."""
        model = self.models[m]["point"]
        cf = {}
        w = x.copy()
        w[["f_snow_mm", "f_rain_mm", "f_snow_depth_cm"]] = 0.0
        cf["weather"] = w
        t = x.copy()
        for a, b in [("t_hour_sin", "hour_sin"), ("t_hour_cos", "hour_cos"), ("t_off", "off_now"),
                     ("t_am_rush", "am_rush_now"), ("t_pm_rush", "pm_rush_now"), ("t_dow", "dow_now"),
                     ("hist_tt_target", "hist_tt_now"), ("hist_dem_target", "hist_dem_now")]:
            t[a] = x[b].values
        cf["timing"] = t     # calendar + historical congestion/demand pattern at the target hour
        return {k: float(pct_change(pred, now) - pct_change(model.predict(v[self.cols[m]])[0], now)) for k, v in cf.items()}
