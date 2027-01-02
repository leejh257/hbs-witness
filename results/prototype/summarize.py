"""Summaries of the prototype experiments: one CSV per JSONL file.

    python3 summarize.py            (in results/prototype)
"""
import json, csv, collections, statistics as st, pathlib

here = pathlib.Path(__file__).parent

def fault(name):
    rows = [json.loads(l) for l in open(here / f"{name}.jsonl")]
    g = collections.OrderedDict()
    for r in rows:
        g.setdefault((r["Policy"], r["Fault"]), []).append(r)
    with open(here / f"{name}_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("policy fault reps requests lms_signed lms_reused_M2 leaves_used violations "
                   "runs_with_violation cosigs_verified bad_sigs crashes block_allocs".split())
        for (p, fl), rs in g.items():
            s = lambda k: sum(r[k] for r in rs)
            w.writerow([p, fl, len(rs), s("Requests"), s("Signed"), s("Reused"), s("LeavesUsed"), s("Violations"),
                        sum(r["Violations"] > 0 for r in rs), s("Verified"), s("BadSigs"), s("Crashes"), s("Allocs")])
    return rows

def latency(name="latency_sessions"):
    """<name>.jsonl -> <name>_summary.csv (one row per mode, store, check)."""
    T975 = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571, 7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262}
    rows = [json.loads(l) for l in open(here / f"{name}.jsonl")]
    g = collections.OrderedDict()
    for r in rows:
        if "mean_latency_ms" in r:
            g.setdefault((r["mode"], r["store"] or "memory", r["verify_before_release"]), []).append(r)
    out = []
    for (mode, store, chk), rs in g.items():
        m = [r["mean_latency_ms"] for r in rs]
        n = len(m)
        sd = st.stdev(m) if n > 1 else 0.0
        hb = max(rs[0]["cosig_line_bytes"]) if rs[0]["anchored"] == 0 else None
        # exact mean response size: anchors add one hash-based line each
        resp = rs[0]["mean_response_bytes"]
        if rs[0]["anchored"]:
            line = next(r for r in rows if "cosig_line_bytes" in r and r["mode"].startswith("Ed25519+HSS H10+H15 w8"))["cosig_line_bytes"][-1]
            resp = round(3398 + rs[0]["anchored"] * line / rs[0]["requests"], 1)
        out.append(dict(mode=mode, store=store, verify_before_release=chk, sessions=n, requests=rs[0]["requests"],
                        response_bytes=resp, stored_note_bytes=rs[0]["stored_note_bytes"],
                        mean_ms=round(st.mean(m), 3), sd_ms=round(sd, 3),
                        ci95_half_ms=round(T975.get(n, 1.96) * sd / n ** 0.5, 3) if n > 1 else "",
                        min_ms=round(min(m), 3), max_ms=round(max(m), 3),
                        p99_ms_median=round(st.median(r["p99_latency_ms"] for r in rs), 2)))
    with open(here / f"{name}_summary.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
    if name != "latency_sessions":
        return out
    ready = collections.defaultdict(list)
    for r in rows:
        if "tree_ready_s" in r:
            ready[r["mode"]].append(r["tree_ready_s"])
    with open(here / "hss_tree_generation.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["configuration", "runs", "bottom_tree_ready_s_mean", "min", "max"])
        for k, v in ready.items():
            w.writerow([k, len(v), round(st.mean(v), 2), round(min(v), 2), round(max(v), 2)])
    return out

def proc(name="proc_kill"):
    """Two witness processes killed at random moments: one row per policy."""
    rows = [json.loads(l) for l in open(here / f"{name}.jsonl")]
    g = collections.OrderedDict()
    for r in rows:
        g.setdefault(r["Policy"], []).append(r)
    with open(here / f"{name}_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("policy runs seconds_per_run kills requests responses cosignatures distinct_leaves violations "
                   "runs_with_violation bad_sigs duplicates refused unreachable blocks".split())
        for p, rs in g.items():
            s = lambda k: sum(r[k] for r in rs)
            w.writerow([p, len(rs), rs[0]["Seconds"], s("Kills"), s("Requests"), s("Responses"), s("Cosigs"), s("Leaves"),
                        s("Violations"), sum(r["Violations"] > 0 for r in rs), s("BadSigs"), s("Duplicates"),
                        s("Refused"), s("Unreachable"), s("Blocks")])
    return rows

if (here / "proc_kill.jsonl").exists():
    rows = proc()
    print("proc_kill runs", len(rows), "kills", sum(r["Kills"] for r in rows), "cosignatures", sum(r["Cosigs"] for r in rows),
          "bad", sum(r["BadSigs"] for r in rows))

tot = 0
for n in ["fault_experiment", "fault_experiment_hss", "fault_experiment_anchor", "fault_experiment_ext", "fault_experiment_range", "fault_experiment_harestore", "fault_experiment_tree"]:
    rows = fault(n)
    v = sum(r["Verified"] for r in rows)
    print(n, "runs", len(rows), "verified", v, "bad", sum(r["BadSigs"] for r in rows))
    tot += v
print("total verified", tot)

if (here / "latency_sessions.jsonl").exists():
    out = latency()
    cell = {(o["mode"], o["store"], o["verify_before_release"]): o for o in out}
    print("\nlatency (memory plain/checked, sqlite plain/checked), response bytes, p99 memory plain")
    for mode in dict.fromkeys(o["mode"] for o in out):
        f = lambda st_, c: cell.get((mode, st_, c), {}).get("mean_ms", float("nan"))
        print(f"{mode[:58]:58s} {f('memory', False):.2f} {f('memory', True):.2f} {f('sqlite', False):.2f} {f('sqlite', True):.2f}"
              f"  {cell[(mode, 'memory', False)]['response_bytes']}  p99 {cell[(mode, 'memory', False)]['p99_ms_median']}")
    ci = lambda st_: max((o["ci95_half_ms"] for o in out if o["store"] == st_ and o["ci95_half_ms"] != ""), default="")
    print("max CI half-width memory", ci("memory"), "sqlite", ci("sqlite"))

if (here / "latency_range_sessions.jsonl").exists():
    print("\nstate of a single tree, own sessions (mean ms, CI half-width)")
    for o in latency("latency_range_sessions"):
        print(f"{o['mode'][:45]:45s} {o['store']:7s} checked={o['verify_before_release']!s:5s} {o['mean_ms']:.3f} +- {o['ci95_half_ms']}")
