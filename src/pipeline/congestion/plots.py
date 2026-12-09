import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd



def plot_scenario(res, origin_ts, path):
    fig, ax = plt.subplots(figsize=(7, 4))
    names = [r.label.split(" (")[0] for r in res.values()]
    pct = [r.pct for r in res.values()]
    err = [[r.pct - r.pct_lo for r in res.values()], [r.pct_hi - r.pct for r in res.values()]]
    bars = ax.bar(names, pct, yerr=err, capsize=6, color=["#d1495b" if p > 0 else "#2e8b57" for p in pct])
    for b, p in zip(bars, pct):
        ax.text(b.get_x() + b.get_width() / 2, p + (3 if p >= 0 else -6), f"{p:+.0f}%", ha="center", fontweight="bold")
    ax.axhline(0, color="k", lw=0.8)
    ax.set_ylabel("Predicted travel-time change in 6 h (%)")
    ax.set_title(f"Predicted congestion change from {origin_ts:%a %b %d %H:%M} (bars: 80% range)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_backtest(fc, origin_ts, path, days=4):
    start, end = origin_ts - pd.Timedelta(days=days / 2), origin_ts + pd.Timedelta(days=days / 2)
    fig, axes = plt.subplots(len(fc.modes), 1, figsize=(10, 2.6 * len(fc.modes) + 1.2), sharex=True, squeeze=False)
    axes = axes[:, 0]
    for ax, m in zip(axes, fc.modes):
        s = fc.backtest_series(m, start, end)
        ax.fill_between(s["target_time"], s["lo"], s["hi"], color="#9ecae1", alpha=0.5, label="80% range")
        ax.plot(s["target_time"], s["actual"], color="k", lw=1.2, label="actual (t+6h)")
        ax.plot(s["target_time"], s["pred"], color="#d1495b", lw=1.2, label="predicted (made 6h earlier)")
        ax.set_ylabel(f"{m} (min)")
        ax.axvline(origin_ts + pd.Timedelta(hours=6), color="gray", ls="--", lw=0.8)
    axes[0].legend(ncol=3, loc="upper left", fontsize=8)
    axes[0].set_title("Backtest: predictions made six hours ahead vs what actually happened (held-out data)")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
