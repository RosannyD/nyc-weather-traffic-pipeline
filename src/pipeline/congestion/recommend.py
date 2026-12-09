"""Turn model output into the user-facing forecast card + prediction-based recommendations."""
import pandas as pd

from config import MODES, ROUTE_NAME

FLAT = 3.0      # |change| below this (%) is "about the same"
ACT = 10.0      # change at/above this (%) triggers advice


def kind(mode):
    return MODES[mode].get("kind", "time")      # "time" = minutes; "crowding" = index (subway/LIRR from open data)


def headline(pct):
    if pct >= FLAT:
        return "Congestion expected to increase"
    if pct <= -FLAT:
        return "Congestion expected to decrease"
    return "Congestion expected to stay about the same"


def _time_context(target_ts):
    off = target_ts.dayofweek >= 5
    h = target_ts.hour
    if not off and 6 <= h <= 9:
        kind = "morning rush hour"
    elif not off and 15 <= h <= 19:
        kind = "evening rush hour"
    else:
        kind = "weekend" if off else "off-peak hours"
    return f"{target_ts.strftime('%A %I:%M %p').replace(' 0', ' ')} ({kind})"


def _weather_text(fc):
    parts = []
    if fc["snow_mm"] >= 0.3 or fc["snow_depth_cm"] >= 1.0:
        parts.append(f"snowfall ({fc['snow_mm']:.1f} mm/h, ~{fc['snow_depth_cm']:.0f} cm on the ground)")
    if fc["rain_mm"] >= 0.3:
        parts.append(f"rain ({fc['rain_mm']:.1f} mm/h)")
    return " and ".join(parts) if parts else "no significant precipitation"


def explain(res_mode, fc, target_ts):
    names = {"weather": f"Weather: {_weather_text(fc)}",
             "timing": f"Time of day / day of week, historical pattern & demand: {_time_context(target_ts)}"}
    lines = []
    for k, v in sorted(res_mode.drivers.items(), key=lambda kv: -abs(kv[1])):
        if abs(v) >= 1.0:
            lines.append(f"  {v:+5.0f} pts  {names[k]}")
    return lines or ["  no single factor moves the forecast by more than 1 point"]


def recommend(res):
    car = res.get("car")
    recs = []
    if car is None:
        pass                                      # transit-only run: nothing to say about driving
    elif car.pct >= ACT:
        recs.append(f"Driving is predicted to be {car.pct:.0f}% slower in six hours. "
                    "Consider leaving earlier than planned, before conditions worsen.")
        alts = []
        for m in ("subway", "lirr"):
            if m not in res or kind(m) != "time":
                continue
            r = res[m]
            if r.predicted_min < car.predicted_min:
                smaller = ", with a smaller predicted change" if r.pct < car.pct else ""
                alts.append(f"{MODES[m]['short']}: {r.predicted_min:.0f} min predicted vs "
                            f"{car.predicted_min:.0f} min by car (likely under {r.p90_min:.0f} min){smaller}")
        others = [m for m in res if m != "car"]
        if alts:
            recs.append("Faster alternatives per the forecast: " + "; ".join(alts) + ".")
        elif not others:
            recs.append("Only driving data is loaded; add subway/LIRR data to compare modes.")
        elif all(kind(m) == "crowding" for m in others):
            recs.append("Subway/LIRR are measured as crowding, not minutes, so this forecast cannot say "
                        "whether they would be faster than driving.")
        else:
            recs.append("No other mode is predicted to beat driving, so departure time is the main lever.")
    elif car.pct <= -ACT:
        recs.append(f"Driving is predicted to be {abs(car.pct):.0f}% faster in six hours; "
                    "if your trip is flexible, waiting is likely to pay off.")
    else:
        recs.append("No major change in driving conditions is predicted; no action needed.")
    for m in ("subway", "lirr"):
        if m not in res:
            continue
        p, nm = res[m].pct, MODES[m]["short"]
        if kind(m) == "crowding" and abs(p) >= ACT:
            recs.append(f"{nm} crowding is predicted to {'rise' if p > 0 else 'fall'} {abs(p):.0f}%: "
                        f"expect {'fuller' if p > 0 else 'lighter'} trains.")
        elif kind(m) == "time" and p >= ACT:
            recs.append(f"{nm} is also predicted to slow by {p:.0f}%: allow extra time.")
    return recs


def forecast_card(res, origin_ts, horizon, fc):
    target = origin_ts + pd.Timedelta(hours=horizon)
    car = res.get("car") or next(iter(res.values()))     # headline mode
    L = ["=" * 78,
         f"TRAFFIC FORECAST  |  {ROUTE_NAME}",
         f"Now: {origin_ts:%a %Y-%m-%d %H:%M}   ->   Forecast for: {target:%a %Y-%m-%d %H:%M} (next {horizon} hours)",
         "=" * 78, "",
         f"  {car.pct:+.0f}%   {headline(car.pct)}  ({car.mode})", "",
         f"  {'Mode':<44}{'Now':>7}{'In 6h':>8}{'Change':>9}   80% range",
         "  " + "-" * 82]
    for r in res.values():
        u = "m" if kind(r.mode) == "time" else " "
        L.append(f"  {r.label:<44}{r.current_min:>6.0f}{u}{r.predicted_min:>7.0f}{u}{r.pct:>+8.0f}%   "
                 f"{r.pct_lo:+.0f}% to {r.pct_hi:+.0f}%")
    L += ["", f"Expected weather at {target:%H:%M}: {_weather_text(fc)}", "",
          f"Why (approximate, overlapping contributions to the {car.mode} forecast):"]
    L += explain(car, fc, target)
    L += ["", "Suggested action:"] + [f"  - {r}" for r in recommend(res)] + ["=" * 78]
    return "\n".join(L)
