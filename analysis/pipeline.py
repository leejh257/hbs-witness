#!/usr/bin/env python3
"""Witness workload pipeline: collector CSVs -> every table, figure and number of the paper.

Usage:
  python3 pipeline.py --metrics witness_metrics.csv --rekor rekor_checkpoints.csv \
      --qpd witness_log_qpd.csv --out out/ [--emulate REPS --emulator witness_emulator.py]

Inputs are the two files written by witness_data_collector.py (any number of days, any
number of collector restarts) and the union of the witness-network log lists (origin, qpd).

Outputs (in --out):
  per_log_rates.csv     per log: cosigned requests, tree-growing requests, per day, qpd use
  per_log_daily.csv     per log and UTC day (complete days only)
  class_summary.csv     heavy (qpd >= 86400) vs other logs, with M2 saving and day-to-day range
  sector_lifetime.csv   years an LMS tree of height H lasts for the non-heavy logs, with/without M2
  errors_per_day.csv    rejected requests per day by error
  qpd_overrun.csv       logs that sent more requests than their declared qpd
  rekor_growth.csv      Rekor v1 tree growth summary (+ rekor_daily.csv)
  witness_restarts.csv, gauge_crosscheck.csv, freshness_window.csv, reservation_demand.csv,
  anchor_demand.csv
  emulator_observed.csv, emulator_block_sweep.csv (with --emulate) safety and leaf use
  numbers.tex           \\newcommand macros for every number the manuscript quotes
  fig_rates.png, fig_daily.png, fig_rekor.png
"""
import argparse, json, os, sys
import numpy as np
import pandas as pd

HEAVY_QPD = 86400          # one request per second: the "busy log" class of the log lists
REQ = "sunlight_witness_add_checkpoint_requests_total"


def restart_times(df, keys, n_anchor=5):
    """Scrape times at which the witness had restarted since the previous scrape: a majority
    of the busiest series (which reappear within seconds of a restart) fell at that scrape."""
    top = df.groupby(keys).value.max().nlargest(n_anchor).index
    falls = []
    for k in top:
        g = df[(df[keys] == pd.Series(k, index=keys)).all(axis=1)].sort_values("t")
        falls.append(set(g.t[g.value.diff() < 0]))
    cand = sorted(set().union(*falls))
    return [t for t in cand if sum(t in f for f in falls) > n_anchor / 2]


def _naive(ts):
    """UTC times as timezone-free numpy datetimes."""
    return pd.DatetimeIndex(pd.to_datetime(list(ts), utc=True)).tz_localize(None).to_numpy()


def counter_increments(df, keys, restarts):
    """Per series, the increments between consecutive scrapes. The counters are cumulative
    since the witness started, and a series is exported only once it has counted something.
    So: within one run of the witness the increment is the difference; the first value seen
    in a new run (after a restart) counts in full; so does the first value of a series that
    was absent from the collector's first scrape. Only a series present at the first scrape
    has an unknown baseline there. What a run counted after its last scrape is lost."""
    df = df.sort_values("t")
    t0 = df.t.min()
    rs = _naive(restarts)
    out = []
    for k, g in df.groupby(keys, sort=False):
        v = g.value.to_numpy(float)
        ep = np.searchsorted(rs, _naive(g.t), side="right")
        d = np.empty(len(v))
        d[0] = v[0] if (g.t.iloc[0] > t0) else np.nan
        dv = np.diff(v)
        new_run = (ep[1:] != ep[:-1]) | (dv < 0)            # a fall inside a run: treat as restart
        d[1:] = np.where(new_run, v[1:], dv)
        part = g[keys + ["t"]].copy()
        part["inc"] = d
        part["reset"] = np.r_[False, new_run]
        part["odd_fall"] = np.r_[False, (dv < 0) & (ep[1:] == ep[:-1])]
        out.append(part[~np.isnan(d)])
    return pd.concat(out, ignore_index=True)


def load(metrics_path, rekor_path):
    m = pd.read_csv(metrics_path, keep_default_na=False, dtype={"progress": str, "error": str})
    m = m[m.timestamp_utc != "timestamp_utc"]                 # header repeated after a restart
    m["t"] = pd.to_datetime(m.timestamp_utc, utc=True)
    m["value"] = pd.to_numeric(m.value, errors="coerce")
    m = m.dropna(subset=["value"]).drop_duplicates(["t", "metric", "origin", "progress", "error"])
    r = pd.read_csv(rekor_path)
    r = r[r.timestamp_utc != "timestamp_utc"]
    r["t"] = pd.to_datetime(r.timestamp_utc, utc=True)
    r["tree_size"] = pd.to_numeric(r.tree_size, errors="coerce")
    r = r.dropna(subset=["tree_size"]).drop_duplicates("t").sort_values("t")
    return m, r


def complete_days(t_min, t_max):
    first = (t_min + pd.Timedelta(days=1)).normalize() if t_min != t_min.normalize() else t_min
    last = t_max.normalize()                                     # exclusive
    if first >= last:
        return pd.DatetimeIndex([], tz=t_min.tz)
    return pd.date_range(first, last, freq="D", inclusive="left")


def analyse(m, r, qpd, out):
    os.makedirs(out, exist_ok=True)
    N = {}
    a = m[m.metric == REQ]
    span = (a.t.max() - a.t.min()).total_seconds() / 86400
    scrapes = a.t.sort_values().unique()
    gaps = np.diff(scrapes).astype("timedelta64[s]").astype(float)
    N.update(window_days=span, scrapes=len(scrapes), start=str(a.t.min()), end=str(a.t.max()),
             max_gap_min=float(gaps.max() / 60) if len(gaps) else 0.0)

    keys = ["origin", "progress", "error"]
    restarts = restart_times(a, keys)
    inc = counter_increments(a, keys, restarts)
    N["witness_restarts"] = len(restarts)
    N["restarts_per_day"] = len(restarts) / span
    N["odd_falls"] = int(inc.odd_fall.sum())                 # falls not explained by a restart
    pd.DataFrame({"restart_seen_at": restarts}).to_csv(f"{out}/witness_restarts.csv", index=False)
    ok = inc[inc.error == ""]
    per = ok.pivot_table(index="origin", columns="progress", values="inc", aggfunc="sum").fillna(0)
    per = per.rename(columns={"true": "prog_true", "false": "prog_false"})
    for c in ("prog_true", "prog_false"):
        if c not in per:
            per[c] = 0.0
    per["signed_per_day"] = (per.prog_true + per.prog_false) / span
    per["grow_per_day"] = per.prog_true / span                    # leaves needed with M2
    per = per.reset_index().merge(qpd[["origin", "qpd"]], on="origin", how="left")
    per["listed"] = per.qpd.notna()
    per["heavy"] = per.qpd >= HEAVY_QPD
    per["util_signed"] = per.signed_per_day / per.qpd
    per = per[per.signed_per_day > 0].sort_values("signed_per_day", ascending=False)
    per.to_csv(f"{out}/per_log_rates.csv", index=False)

    # daily, complete UTC days only
    days = complete_days(a.t.min(), a.t.max())
    ok = ok.assign(day=ok.t.dt.normalize())
    daily = ok[ok.day.isin(days)].pivot_table(index=["origin", "day"], columns="progress",
                                              values="inc", aggfunc="sum").fillna(0)
    daily = daily.rename(columns={"true": "grow", "false": "noprog"}).reset_index()
    for c in ("grow", "noprog"):
        if c not in daily:
            daily[c] = 0.0
    daily["signed"] = daily.grow + daily.noprog
    daily = daily.merge(qpd[["origin", "qpd"]], on="origin", how="left")
    daily["heavy"] = daily.qpd >= HEAVY_QPD
    daily.to_csv(f"{out}/per_log_daily.csv", index=False)
    N["complete_days"] = len(days)

    rows = []
    for name, sel in (("all", per.index == per.index), ("heavy", per.heavy), ("other", ~per.heavy)):
        s = per[sel]
        row = dict(cls=name, logs=len(s), signed_per_day=s.signed_per_day.sum(),
                   grow_per_day=s.grow_per_day.sum())
        row["m2_saving"] = 1 - row["grow_per_day"] / row["signed_per_day"] if row["signed_per_day"] else np.nan
        if len(days):
            d = daily if name == "all" else daily[daily.heavy == (name == "heavy")]
            tot = d.groupby("day")[["signed", "grow"]].sum().reindex(days, fill_value=0)
            row.update(signed_day_min=tot.signed.min(), signed_day_max=tot.signed.max(),
                       grow_day_min=tot.grow.min(), grow_day_max=tot.grow.max())
        rows.append(row)
    cls = pd.DataFrame(rows)
    cls.to_csv(f"{out}/class_summary.csv", index=False)
    for _, row in cls.iterrows():
        for k in ("logs", "signed_per_day", "grow_per_day", "m2_saving"):
            N[f"{row.cls}_{k}"] = row[k]
        if len(days):
            for k in ("signed_day_min", "signed_day_max", "grow_day_min", "grow_day_max"):
                N[f"{row.cls}_{k}"] = int(row[k])
    first_ok = ok[ok.inc > 0].groupby("origin").t.min()
    N["new_logs"] = int((first_ok > a.t.min() + pd.Timedelta(days=1)).sum())
    N["heavy_idle_logs"] = int((per.heavy & (per.grow_per_day == 0)).sum())

    # LMS tree lifetime for the non-heavy logs
    oth = per[~per.heavy]
    fit_10y = (2 ** 20) / (10 * 365)
    N["other_fit_sector20_10y"] = int((oth.grow_per_day <= fit_10y).sum())
    N["other_max_grow_per_day"] = float(oth.grow_per_day.max()) if len(oth) else 0.0
    lt = []
    for H in (15, 20, 25):
        for m2, col in ((False, "signed_per_day"), (True, "grow_per_day")):
            yrs = 2 ** H / (oth[col].sum() * 365)
            lt.append(dict(H=H, m2=m2, demand_per_day=oth[col].sum(), years=yrs))
            N[f"years_H{H}_{'m2' if m2 else 'nom2'}"] = yrs
    pd.DataFrame(lt).to_csv(f"{out}/sector_lifetime.csv", index=False)

    err = inc[inc.error != ""].groupby("error").inc.sum() / span
    err.rename("per_day").to_csv(f"{out}/errors_per_day.csv")
    N["conflict_409_per_day"] = float(err.get("known tree size doesn't match provided old size", 0.0))
    over = per[per.util_signed > 1][["origin", "qpd", "signed_per_day", "util_signed"]]
    over.to_csv(f"{out}/qpd_overrun.csv", index=False)
    N["qpd_overrun_logs"] = len(over)
    N["qpd_overrun_max"] = float(over.util_signed.max()) if len(over) else 0.0
    N["unknown_log_per_day"] = float(err.get("unknown log", 0.0))

    # Cross-check against the tree-size gauge, which restarts do not disturb: a log whose
    # recorded size changed between two scrapes made at least one tree-growing request.
    gsz = m[m.metric == "sunlight_witness_log_entries_total"].sort_values("t")
    if len(gsz):
        ch = gsz.assign(chg=gsz.groupby("origin").value.diff().fillna(0) != 0)
        lower = ch.groupby("origin").chg.sum().rename("size_changes")
        chk = per.set_index("origin")[["prog_true"]].join(lower, how="left").fillna(0)
        chk["ok"] = chk.prog_true + 1e-9 >= chk.size_changes
        chk.to_csv(f"{out}/gauge_crosscheck.csv")
        N["gauge_check_logs"] = len(chk)
        N["gauge_check_fail"] = int((~chk.ok).sum())
        N["gauge_missing_growth"] = float((chk.size_changes - chk.prog_true).clip(lower=0).sum())

    # M2 with a freshness window T: a stored cosignature is reused only while younger than T.
    # Upper bound on leaves per day and log: growth + min(repeats, 86400/T).
    fr = []
    for label, T in (("unlimited", np.inf), ("24h", 86400), ("6h", 21600), ("1h", 3600), ("10min", 600)):
        rep = (oth.signed_per_day - oth.grow_per_day).clip(lower=0)
        need = oth.grow_per_day + np.minimum(rep, 86400 / T)
        fr.append(dict(window=label, leaves_per_day=need.sum(), max_log_per_day=need.max(),
                       years_H25=2 ** 25 / (need.sum() * 365), years_H20=2 ** 20 / (need.sum() * 365)))
        N[f"fresh_{label}_leaves"] = need.sum(); N[f"fresh_{label}_years"] = 2 ** 25 / (need.sum() * 365)
    pd.DataFrame(fr).to_csv(f"{out}/freshness_window.csv", index=False)

    # Reservation: a process holds one block for all its logs, so every restart abandons
    # at most one block. Worst case per day: growth + B * restarts per day.
    rv = []
    for B in (16, 64, 256, 1024):
        need = oth.grow_per_day.sum() + B * N["restarts_per_day"]
        rv.append(dict(block=B, worst_case_leaves_per_day=need, years_H25=2 ** 25 / (need * 365)))
        N[f"reserve_B{B}_leaves"] = need; N[f"reserve_B{B}_years"] = 2 ** 25 / (need * 365)
    pd.DataFrame(rv).to_csv(f"{out}/reservation_demand.csv", index=False)

    # M3: with a minimum interval D between new cosignatures of a log, a scrape interval of
    # length s admits at most s/D + 1 of them. Lower bound on the tree-growing requests of
    # the other logs that a limit D would have refused.
    step0 = float(np.median(gaps)) if len(gaps) else 600.0
    og = inc[(inc.error == "") & (inc.progress == "true") & inc.origin.isin(oth.origin)]
    for label, D in (("60s", 60), ("300s", 300)):
        over = (og.inc - (step0 / D + 1)).clip(lower=0)
        N[f"mthree_{label}_refused_per_day"] = float(over.sum() / span)
        N[f"mthree_{label}_refused_share"] = float(over.sum() / max(og.inc.sum(), 1))
        N[f"mthree_{label}_logs"] = int(og[over > 0].origin.nunique())

    # Anchor mode for busy logs: at most one hash-based cosignature per log and interval D,
    # and none in a scrape interval without tree growth. Bound per scrape interval:
    # min(tree-growing requests, interval length / D). The time of the last anchor is kept in
    # the store, so a restart adds no anchor.
    step = float(np.median(gaps)) if len(gaps) else 600.0
    hv = inc[(inc.error == "") & (inc.progress == "true") & inc.origin.isin(per[per.heavy].origin)]
    an = []
    for label, D in (("1min", 60), ("5min", 300), ("10min", 600), ("1h", 3600)):
        per_iv = np.minimum(hv.inc, np.maximum(step / D, 1.0)) if D <= step else None
        if per_iv is not None:
            need = per_iv.sum() / span
        else:                                   # D longer than a scrape interval: bound per log and day
            g = hv.groupby("origin").inc.sum() / span
            need = np.minimum(g, 86400 / D).sum()
        both = need + N["fresh_1h_leaves"]
        an.append(dict(interval=label, busy_leaves_per_day=need, years_H25_busy_only=2 ** 25 / (need * 365),
                       with_other_logs_per_day=both, years_H25_all=2 ** 25 / (both * 365),
                       years_H30_all=2 ** 30 / (both * 365)))
        N[f"anchor_{label}_leaves"] = need; N[f"anchor_{label}_years_all"] = 2 ** 25 / (both * 365)
        N[f"anchor_{label}_years_big"] = 2 ** 30 / (both * 365)
    pd.DataFrame(an).to_csv(f"{out}/anchor_demand.csv", index=False)

    # The whole design: other logs with a one-hour freshness window, busy logs with one
    # anchor per five minutes each (every busy log growing in every interval), and one block
    # per restart. An adversarial log is one that takes a new cosignature every D seconds, the M3 limit.
    n_busy = int(per.heavy.sum())
    N["busy_logs_listed"] = n_busy
    N["anchor_5min_max_leaves"] = n_busy * 288
    ds = []
    for B in (16, 64, 256):
        base = N["fresh_1h_leaves"] + n_busy * 288 + B * N["restarts_per_day"]
        N[f"design_B{B}_leaves"] = base
        N[f"design_B{B}_years"] = 2 ** 25 / (base * 365); N[f"design_B{B}_years_big"] = 2 ** 30 / (base * 365)
        for D in (60, 300):
            for k in (0, 1, 2, 5, 10):
                tot = base + k * 86400 / D
                ds.append(dict(block=B, min_interval_s=D, adversarial_logs=k, leaves_per_day=tot,
                               years_H25=2 ** 25 / (tot * 365), years_H30=2 ** 30 / (tot * 365)))
                if B == 64 and k:
                    N[f"design_adv_{D}s_k{k}_years"] = 2 ** 25 / (tot * 365)
    for mult in (2, 5, 10):
        N[f"design_x{mult}_years"] = 2 ** 25 / (N["design_B64_leaves"] * mult * 365)
        N[f"design_x{mult}_years_big"] = 2 ** 30 / (N["design_B64_leaves"] * mult * 365)
    for D in (60, 300):
        N[f"design_adv_{D}s_max_logs"] = int((2 ** 25 / 3650 - N["design_B64_leaves"]) // (86400 / D))
    # How much of the design demand is fixed by the anchor interval, how many busy logs a key
    # of 2^25 leaves carries for ten years, and how long the busy logs alone would take to
    # use up a key if every tree-growing request of theirs were signed.
    N["design_anchor_part"] = round(100 * n_busy * 288 / N["design_B64_leaves"])
    N["design_breakeven_busy_logs"] = int((2 ** 25 / 3650 - N["fresh_1h_leaves"] - 64 * N["restarts_per_day"]) // 288)
    N["busy_exhaust_days"] = int(round(2 ** 25 / N["heavy_grow_per_day"]))
    N["busy_exhaust_years_big"] = 2 ** 30 / (N["heavy_grow_per_day"] * 365)
    N["design_restart_leaves"] = int(round(64 * N["restarts_per_day"]))
    pd.DataFrame(ds).to_csv(f"{out}/design_demand.csv", index=False)

    # Rekor
    dt = r.t.diff().dt.total_seconds() / 60
    ds = r.tree_size.diff()
    one = (dt > 0.5) & (dt < 1.5)                                 # consecutive one-minute polls
    rate = (ds / dt)[one]
    rk = dict(polls=len(r), entries_per_min_median=rate.median(), entries_per_min_mean=rate.mean(),
              grew_share=(ds[one] > 0).mean(), entries_per_day=(r.tree_size.iloc[-1] - r.tree_size.iloc[0])
              / ((r.t.iloc[-1] - r.t.iloc[0]).total_seconds() / 86400), tree_ids=r.tree_id.nunique())
    pd.DataFrame([rk]).to_csv(f"{out}/rekor_growth.csv", index=False)
    rd = r.assign(day=r.t.dt.normalize()).groupby("day").tree_size.agg(["min", "max"])
    rd["added"] = rd["max"] - rd["min"]
    rd.to_csv(f"{out}/rekor_daily.csv")
    N.update({f"rekor_{k}": v for k, v in rk.items()})
    full = rd[rd.index.isin(days)] if len(days) else rd
    N["rekor_day_min_m"] = float(full.added.min() / 1e6); N["rekor_day_max_m"] = float(full.added.max() / 1e6)
    return per, daily, days, r, rate, N


def emulate(per, emu_path, reps, out, N):
    sys.path.insert(0, os.path.dirname(os.path.abspath(emu_path)))
    import witness_emulator as we
    oth = per[~per.heavy & (per.signed_per_day > 0)]
    p = (oth.prog_true / (oth.prog_true + oth.prog_false)).fillna(0)
    logs = list(zip(oth.origin, oth.signed_per_day, p))           # observed rate replaces qpd
    faults = {"none": {}, "crash 1e-3": {"p_crash": 1e-3}, "ambiguous CAS 1e-3": {"p_ambiguous": 1e-3},
              "HA (2 instances)": {"ha": True}, "restore 24h-old snapshot": {"restore_day": 15}}
    rows = []
    for pol in ("A_after", "B_before", "C_cas", "D_cas_res"):
        for fn, fk in faults.items():
            for seed in range(reps):
                res = we.run(we.Config(policy=pol, logs=logs, days=30, seed=seed, **fk))
                res.update(fault=fn)
                rows.append(res)
    E = pd.DataFrame(rows).groupby(["policy", "fault"], sort=False).agg(
        runs=("seed", "size"), violations_mean=("violations", "mean"),
        runs_with_violation=("violations", lambda v: int((v > 0).sum())),
        signatures=("signatures", "mean"), leaves_used=("leaves_used", "mean")).reset_index()
    E.to_csv(f"{out}/emulator_observed.csv", index=False)
    # Block-size sweep for the reservation policy, with crashes at the observed restart rate
    # (the emulator draws a crash per signing request).
    p_restart = N["restarts_per_day"] / max(oth.grow_per_day.sum(), 1)
    N["emu_p_restart"] = p_restart
    sw = []
    for B in (16, 64, 256, 1024):
        rr = [we.run(we.Config(policy="D_cas_res", logs=logs, days=30, seed=seed, p_crash=p_restart,
                               block_size=B)) for seed in range(reps)]
        used = np.mean([x["leaves_used"] for x in rr]); res = np.mean([x["leaves_reserved"] for x in rr])
        sw.append(dict(block=B, violations=np.mean([x["violations"] for x in rr]), leaves_used=used,
                       leaves_reserved=res, reserved_per_used=res / used,
                       years_H25=2 ** 25 / (res / 30 * 365)))
        N[f"emu_B{B}_ratio"] = res / used
    pd.DataFrame(sw).to_csv(f"{out}/emulator_block_sweep.csv", index=False)
    N["emu_D_violations_total"] = float(E[E.policy == "D_cas_res"].violations_mean.sum())
    N["emu_logs"] = len(logs)
    return E


def figures(per, daily, days, r, rate, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter
    import matplotlib.dates as mdates
    try:
        apply_figure_style  # noqa: F821  (loaded by the caller when available)
    except NameError:
        def apply_figure_style(**k):
            plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                                 "savefig.dpi": 400, "savefig.bbox": "tight"})
    apply_figure_style()
    human = FuncFormatter(lambda v, _: f"{v:g}" if v < 1e3 else (f"{v/1e3:g}k" if v < 1e6 else f"{v/1e6:g}M"))
    HEAVY_C, OTHER_C = "#1f5fa8", "#c06a00"
    figs = {}

    # Fig: per-log cosignatures vs tree-growing cosignatures (what M2 saves)
    fig, ax = plt.subplots(figsize=(3.5, 3.0))
    pos_min = per.grow_per_day[per.grow_per_day > 0].min() if (per.grow_per_day > 0).any() else 1.0
    lo = 10 ** np.floor(np.log10(min(0.1, pos_min / 3)))   # floor for logs with no growth (open markers, "0")
    for sel, c, mk, lab in ((per.heavy, HEAVY_C, "o", "busy logs (qpd ≥ 86,400)"),
                            (~per.heavy, OTHER_C, "s", "other logs")):
        s = per[sel]
        pos = s[s.grow_per_day > 0]
        zero = s[s.grow_per_day <= 0]
        ax.scatter(pos.signed_per_day, pos.grow_per_day, s=14, color=c, marker=mk,
                   edgecolor="white", linewidth=0.4, label=lab, zorder=3)
        ax.scatter(zero.signed_per_day, np.full(len(zero), lo), s=14, facecolor="none", edgecolor=c,
                   marker=mk, linewidth=0.8, zorder=3)
    hi = per.signed_per_day.max() * 2
    ax.plot([lo, hi], [lo, hi], color="#6B6B6B", lw=0.8, ls="--", zorder=1, label="y = x (every request grows the tree)")
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.xaxis.set_major_formatter(human)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "0" if abs(v - lo) < 1e-9 else human(v, _)))
    ax.set_yticks([lo] + [t for t in (0.1, 1, 10, 100, 1e3, 1e4, 1e5, 1e6) if lo < t <= hi])
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: ""))
    ax.set_xlabel("Accepted requests per day")
    ax.set_ylabel("Tree-growing requests per day")
    ax.set_title("Most requests of the other logs repeat a size", fontsize=9)
    ax.legend(loc="upper left", fontsize=7, handletextpad=0.3, frameon=False)
    ax.margins(0.04)
    figs["fig_rates.png"] = fig

    # Fig: daily signing demand by class
    if len(days) >= 2:
        fig, axs = plt.subplots(1, 2, figsize=(7.2, 2.6))
        for ax, heavy, c, title in ((axs[0], True, HEAVY_C, "Busy logs: nearly every request grows the tree"),
                                     (axs[1], False, OTHER_C, "Other logs: few requests grow the tree")):
            d = daily[daily.heavy == heavy].groupby("day")[["signed", "grow"]].sum().reindex(days, fill_value=0)
            ax.plot(d.index, d.signed, color=c, marker="o", ms=3, label="all accepted requests")
            ax.plot(d.index, d.grow, color=c, marker="s", ms=3, ls="--", label="tree-growing requests")
            if heavy:
                ax.set_ylim(0, d.signed.max() * 1.15)
            else:
                ax.set_yscale("log")
                ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: ""))
            ax.yaxis.set_major_formatter(human)
            ax.set_title(title, fontsize=9); ax.set_ylabel("Requests per UTC day")
            ax.xaxis.set_major_locator(mdates.DayLocator(interval=max(1, -(-len(days) // 7))))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
            ax.tick_params(axis="x", rotation=45)
            ax.margins(x=0.04)
        axs[0].legend(loc="lower left", fontsize=7, frameon=False)
        figs["fig_daily.png"] = fig

    # Fig: Rekor growth per minute
    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    ax.hist(rate[rate >= 0], bins=60, color="#4a4a4a")
    ax.set_xlabel("Rekor entries added per minute")
    ax.set_ylabel("One-minute polls")
    ax.xaxis.set_major_formatter(human)
    ax.set_title("Rekor adds thousands of entries every minute", fontsize=9)
    ax.margins(0.04)
    figs["fig_rekor.png"] = fig

    for name, fig in figs.items():
        fig.savefig(f"{out}/{name}")
        try:
            check_figure(fig, f"{out}/{name}", final_width_in=fig.get_figwidth(), min_pt=7)  # noqa: F821
        except NameError:
            pass
        plt.close(fig)
    return list(figs)


def write_macros(N, out):
    def name(k):
        for dgt, word in zip("0123456789", "Zero One Two Three Four Five Six Seven Eight Nine".split()):
            k = k.replace(dgt, word)
        k = "".join(ch for ch in k.title() if ch.isalpha())
        return "obs" + k
    def fmt(v):
        if isinstance(v, (bool, np.bool_)):
            return str(v)
        if isinstance(v, (int, np.integer)):
            return f"{v:,}"
        if isinstance(v, (float, np.floating)):
            if np.isnan(v):
                return "n/a"
            if abs(v) < 1:
                return f"{100*v:.1f}\\%" if "saving" in name_ or "share" in name_ else f"{v:.3f}"
            return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.1f}"
        return str(v)
    lines = ["% generated by pipeline.py; do not edit by hand"]
    seen = set()
    for k, v in N.items():
        name_ = k
        n = name(k.replace("H15", "Hfifteen").replace("H20", "Htwenty").replace("H25", "Htwentyfive")
                  .replace("m2", "Mtwo").replace("409", "conflict").replace("10y", "tenyears")
                  .replace("sector20", "sectortwenty").replace("1e", "e"))
        if n in seen:
            continue
        seen.add(n)
        lines.append(f"\\newcommand{{\\{n}}}{{{fmt(v)}}}")
    open(f"{out}/numbers.tex", "w").write("\n".join(lines) + "\n")
    json.dump({k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in N.items()},
              open(f"{out}/numbers.json", "w"), indent=1, default=str)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metrics", required=True); ap.add_argument("--rekor", required=True)
    ap.add_argument("--qpd", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--emulate", type=int, default=0, help="emulator seeds per cell (0 = skip)")
    ap.add_argument("--emulator", default="witness_emulator.py")
    ap.add_argument("--no-figures", action="store_true")
    a = ap.parse_args(argv)
    m, r = load(a.metrics, a.rekor)
    qpd = pd.read_csv(a.qpd)
    per, daily, days, r, rate, N = analyse(m, r, qpd, a.out)
    if a.emulate:
        emulate(per, a.emulator, a.emulate, a.out, N)
    elif os.path.exists(f"{a.out}/numbers.json"):                # keep an earlier emulation's numbers
        old = json.load(open(f"{a.out}/numbers.json"))
        N.update({k: v for k, v in old.items() if k.startswith("emu_")})
    if not a.no_figures:
        figures(per, daily, days, r, rate, a.out)
    write_macros(N, a.out)
    return N


if __name__ == "__main__":
    for k, v in main().items():
        print(f"{k:32s} {v}")
