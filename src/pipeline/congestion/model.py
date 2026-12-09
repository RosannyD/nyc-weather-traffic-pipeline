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


MIN_BASE = 20.0      # crowding modes: % change is measured against at least this index value
CALIB_FRAC = 0.15    # share of the newest training rows held back to calibrate the uncertainty range
MIN_CALIB = 300      # skip calibration when there are fewer calibration rows than this


def _gbm(quantile=None):
    kw = dict(learning_rate=0.06, max_iter=350, max_depth=6, min_samples_leaf=40,
              l2_regularization=1.0, random_state=0)
    if quantile is not None:
        kw.update(loss="quantile", quantile=quantile)
    return HistGradientBoostingRegressor(**kw)


def pct_change(pred, now, floor=0.0):
    """% change; `floor` stops a near-zero starting value (an empty overnight train) from exploding it."""
    return (pred - now) / np.maximum(now, floor) * 100


class CongestionForecaster:
    def __init__(self, horizon=HORIZON_H, residual=False, calibrate=False):
        self.h = horizon
        self.residual = residual        # optional: learn the gap from the typical value for that hour (did not help on real data)
        self.calibrate = calibrate      # optional: re-scale the 80% range on a held-back slice (helps when conditions are stable)

    def _floor(self, m):
        return MIN_BASE if MODES[m].get("kind", "time") == "crowding" else 0.0

    def _base(self, X):
        """Value the model's output is added to: the typical value at the target hour (fallback: now)."""
        if not self.residual:
            return np.zeros(len(X))
        return X["hist_tt_target"].fillna(X["tt_now"]).fillna(0.0).values

    def _point(self, m, X):
        return self._base(X) + self.models[m]["point"].predict(X[self.cols[m]])

    # ---------------------------------------------------------------- training
    def fit(self, df, train_end):
        train_end = pd.Timestamp(train_end)
        self.modes = [m for m in MODES if f"tt_{m}" in df.columns]   # modes with data
        self.fc_full = simulate_forecast(df, self.h)
        self.hist, self.X, self.y, self.models, self.cols, self.margin = {}, {}, {}, {}, {}, {}
        for m in self.modes:
            self.hist[m] = hist_tables(df.loc[:train_end], m)
            X = build_features(df, m, self.hist[m], self.fc_full, self.h)
            y = df[f"tt_{m}"].shift(-self.h)
            ok = (X.index <= train_end - pd.Timedelta(hours=self.h)) & y.notna().values \
                 & X["tt_lag24"].notna().values & X["f_snow_mm"].notna().values
            self.X[m], self.y[m] = X, y
            # skip features with no data at all (e.g. demand when only travel times are available)
            self.cols[m] = [c for c in X.columns if X.loc[ok, c].notna().any()]
            base = pd.Series(self._base(X), index=X.index)
            yr = (y - base)                                   # what the models learn (gap from typical if residual)
            Xtr = X.loc[ok, self.cols[m]]
            point = _gbm().fit(Xtr, yr[ok])

            # interval models: fit on the older part, calibrate the range on the newest part
            ok_idx = X.index[ok]
            n_cal = int(len(ok_idx) * CALIB_FRAC) if self.calibrate else 0
            self.margin[m] = 0.0
            if n_cal >= MIN_CALIB:
                split = ok_idx[len(ok_idx) - n_cal]
                fit_m = ok & (X.index <= split)
                cal_m = ok & (X.index > split + pd.Timedelta(hours=self.h))
            else:
                fit_m, cal_m = ok, None
            Xf = X.loc[fit_m, self.cols[m]]
            lo_m, hi_m = _gbm(0.10).fit(Xf, yr[fit_m]), _gbm(0.90).fit(Xf, yr[fit_m])
            self.models[m] = {"point": point, "lo": lo_m, "hi": hi_m}
            if cal_m is not None and cal_m.sum() >= MIN_CALIB:
                Xc = X.loc[cal_m, self.cols[m]]
                lo_c, hi_c = lo_m.predict(Xc), hi_m.predict(Xc)
                score = np.maximum(lo_c - yr[cal_m].values, yr[cal_m].values - hi_c)
                n = len(score)
                self.margin[m] = float(np.quantile(score, min(1.0, np.ceil((n + 1) * 0.8) / n)))
        return self

    def _predict_rows(self, m, X):
        base = self._base(X)
        Xc = X[self.cols[m]]
        pt = base + self.models[m]["point"].predict(Xc)
        lo = base + self.models[m]["lo"].predict(Xc) - self.margin[m]
        hi = base + self.models[m]["hi"].predict(Xc) + self.margin[m]
        return pt, np.minimum(lo, pt), np.maximum(hi, pt)

    # -------------------------------------------------------------- evaluation
    def evaluate(self, test_start):
        rows = []
        for m in self.modes:
            X, y = self.X[m], self.y[m]
            te = (X.index >= pd.Timestamp(test_start)) & y.notna().values & X["f_snow_mm"].notna().values \
                 & X["tt_now"].notna().values & X["hist_tt_target"].notna().values   # need a real "now" to compare with
            Xt, yt = X[te], y[te]
            fl = self._floor(m)
            pt, lo, hi = self._predict_rows(m, Xt)
            now, hist = Xt["tt_now"].values, Xt["hist_tt_target"].values
            true_pct, pred_pct = pct_change(yt.values, now, fl), pct_change(pt, now, fl)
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
            fl = self._floor(m)
            out[m] = ModeForecast(m, cfg["label"], now, pt, lo, hi, pct_change(pt, now, fl),
                                  pct_change(lo, now, fl), pct_change(hi, now, fl), self._drivers(m, x, pt, now))
        return out

    def _drivers(self, m, x, pred, now):
        """Counterfactual attribution: re-predict with one factor group neutralised.
        Groups overlap (they're correlated), so the numbers are approximate, not additive."""
        fl = self._floor(m)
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
        return {k: float(pct_change(pred, now, fl) - pct_change(self._point(m, v)[0], now, fl)) for k, v in cf.items()}
