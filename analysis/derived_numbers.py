#!/usr/bin/env python3
"""Derived shares and key-life figures quoted in the paper's text.

pipeline.py writes the tables, figures and numbers.tex. This script computes the
further figures that the text quotes and that are simple functions of the
pipeline's output tables. Standard library only.

    python3 derived_numbers.py out_14d [../results/prototype]

It prints the figures and writes out_14d/derived_numbers.json.
"""
import csv
import json
import os
import statistics
import sys

out = sys.argv[1] if len(sys.argv) > 1 else "out_14d"
proto = sys.argv[2] if len(sys.argv) > 2 else os.path.join(out, "..", "..", "results", "prototype")

rows = list(csv.DictReader(open(os.path.join(out, "per_log_rates.csv"))))
for r in rows:
    for k in ("prog_false", "prog_true", "signed_per_day", "grow_per_day"):
        r[k] = float(r[k])
    r["heavy"] = r["heavy"] == "True"
busy = [r for r in rows if r["heavy"]]
other = [r for r in rows if not r["heavy"]]

res = {}
tot = sum(r["signed_per_day"] for r in rows)
sb = sum(r["signed_per_day"] for r in busy)
so = sum(r["signed_per_day"] for r in other)
go = sum(r["grow_per_day"] for r in other)
gb = sum(r["grow_per_day"] for r in busy)
res["busy_share_of_accepted"] = sb / tot
res["other_share_of_accepted"] = so / tot
res["other_repeat_share"] = 1 - go / so

# concentration of repeats among the other logs
rep = sorted(other, key=lambda r: -r["prog_false"])
top5 = rep[:5]
rep_all = sum(r["prog_false"] for r in other)
res["top5_origins"] = [r["origin"] for r in top5]
res["top5_share_of_repeats"] = sum(r["prog_false"] for r in top5) / rep_all
res["top5_share_of_other_accepted"] = sum(r["signed_per_day"] for r in top5) / so
rest = rep[5:]
res["repeat_share_without_top5"] = sum(r["prog_false"] for r in rest) / sum(
    r["prog_false"] + r["prog_true"] for r in rest)
shares = [r["prog_false"] / (r["prog_false"] + r["prog_true"]) for r in other
          if r["prog_false"] + r["prog_true"] > 0]
res["per_log_repeat_share_median"] = statistics.median(shares)
res["logs_repeat_share_above_half"] = sum(s > 0.5 for s in shares)
res["logs_repeat_share_below_tenth"] = sum(s < 0.1 for s in shares)
res["logs_never_repeating"] = sum(s == 0 for s in shares)

# logs named by an object identifier (the convention of Merkle Tree Certificates)
oid = [r for r in rows if r["origin"].startswith("oid/")]
res["oid_logs"] = len(oid)
res["oid_logs_among_top5"] = sum(r["origin"].startswith("oid/") for r in top5)
res["oid_share_of_other_accepted"] = sum(r["signed_per_day"] for r in oid if not r["heavy"]) / so
res["oid_share_of_other_growth"] = sum(r["grow_per_day"] for r in oid if not r["heavy"]) / go

# key life
fw = {r["window"]: float(r["leaves_per_day"]) for r in csv.DictReader(
    open(os.path.join(out, "freshness_window.csv")))}
dd = [r for r in csv.DictReader(open(os.path.join(out, "design_demand.csv")))
      if r["block"] == "64" and r["min_interval_s"] == "60" and r["adversarial_logs"] == "0"][0]
design = float(dd["leaves_per_day"])
d_o = fw["1h"]
n_b = len(busy)
anchors = n_b * 288
waste = design - d_o - anchors          # leaves abandoned at restarts
K = 2 ** 25


def years(per_day):
    return K / per_day / 365.25


res["design_leaves_per_day"] = design
res["design_years"] = years(design)
res["anchor_share_of_design_demand"] = anchors / design
res["m2_saving_other_logs_1h"] = 1 - d_o / so
# the same saving without the five logs that send most repeats: per log, the leaf
# demand under a window of one hour is at most its growth plus 24 leaves a day
rest_leaves = sum(r["grow_per_day"] + min(r["signed_per_day"] - r["grow_per_day"], 24.0) for r in rest)
res["m2_saving_other_logs_1h_without_top5"] = 1 - rest_leaves / sum(r["signed_per_day"] for r in rest)
res["years_anchor_only_no_reuse"] = years(so + anchors + waste)
res["years_anchor_only_no_reuse_without_top5"] = years(
    so - sum(r["signed_per_day"] for r in top5) + anchors + waste)
res["days_neither_mechanism"] = K / (tot + waste)
res["days_busy_logs_every_request"] = K / gb

# sensitivity of the key life (reference configuration, 2^25 leaves)
sens = {
    "measured": design,
    "all_17_listed_busy_logs": design + 3 * 288,
    "busy_logs_doubled": design + n_b * 288,
    "other_growth_x2": design + go,
    "other_growth_x10": design + 9 * go,
    "other_logs_x10_same_mix": design + 9 * d_o,
    "restarts_10_per_day": d_o + anchors + 10 * 64,
    "4000_polling_logs_1h": 4000 * 24 + anchors + waste,
    "40000_polling_logs_1h": 40000 * 24 + anchors + waste,
}
sens["only_4_rekor_logs_anchored"] = d_o + 4 * 288 + waste
r = waste / 64                          # observed restarts per day
# RFC 8554, Section 9.2: a new bottom tree at every start, kept in memory only.
# Top tree of height 15 over bottom trees of height 10: 2^25 leaves as well.
for name, starts in (("rfc8554_h15_h10_one_process", r), ("rfc8554_h15_h10_two_replicas", 2 * r),
                     ("rfc8554_h15_h10_ten_restarts", 10.0)):
    sens[name] = d_o + anchors + starts * 1024
sens["blocks_two_replicas"] = d_o + anchors + 2 * waste
# the recommended setting (a block of a whole bottom tree of 1,024 leaves), one process
rec = d_o + anchors + r * 1024
sens["recommended_twice_the_demand"] = 2 * rec
sens["recommended_one_log_at_60s_limit"] = rec + 1440
sens["recommended_two_logs_at_60s_limit"] = rec + 2880
res["recommended_busy_logs_for_ten_years"] = int((K / 3652.5 - d_o - r * 1024) // 288)
res["sensitivity_leaves_per_day"] = sens
res["sensitivity_years"] = {k: years(v) for k, v in sens.items()}

# rate limit: the replay's refusals as a share of the tree-growing requests replayed
rp = os.path.join(proto, "workload_replay.jsonl")
if os.path.exists(rp):
    j = json.loads(open(rp).readline())
    res["replay_rate_limited"] = j["rate_limited"]
    res["replay_rate_limited_logs"] = j["rate_limited_logs"]
    res["replay_rate_limited_share_of_growth"] = j["rate_limited"] / (go * j["days_other"])

# bytes sent by the witness per day, against today's responses
# response sizes: Table "latency" of the paper (19-character witness name)
TODAY, REPLACE, ADD, ANCHOR_LINE = 3398, 2802, 6071, 2673
an = [float(r["busy_leaves_per_day"]) for r in csv.DictReader(
    open(os.path.join(out, "anchor_demand.csv"))) if r["interval"] == "5min"][0]
base = tot * TODAY
res["bytes_replace_vs_today"] = (so * REPLACE + sb * TODAY + an * ANCHOR_LINE) / base - 1
res["bytes_add_vs_today"] = (so * ADD + sb * TODAY + an * ANCHOR_LINE) / base - 1

json.dump(res, open(os.path.join(out, "derived_numbers.json"), "w"), indent=1)
for k, v in res.items():
    print(k, v)
