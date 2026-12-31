#!/usr/bin/env python3
"""
Witness workload data collector (standard library only, Python 3.8+).

What it records, as append-only CSV files in the output folder:
  1. witness_metrics.csv  - per-log counters from a public witness's Prometheus page
                            (default: Geomys Navigli staging witness), every --metrics-every seconds
       sunlight_witness_add_checkpoint_requests_total{origin, progress, error}
       sunlight_witness_log_entries_total{origin}
       sunlight_witness_known_logs
  2. rekor_checkpoints.csv - Rekor public log tree size / root hash, every --rekor-every seconds
  3. errors.log            - any fetch or parse error (the collector keeps running)

Usage:
  python3 witness_data_collector.py --out ./witness_data
  python3 witness_data_collector.py --out ./witness_data --days 14 --contact you@example.org

Stop with Ctrl+C at any time; the CSV files are valid up to the last line written.
"""
import argparse, csv, json, os, re, sys, time, urllib.request
from datetime import datetime, timezone

METRICS_URL = "https://navigli.sunlight.geomys.org/metrics"
REKOR_URL = "https://rekor.sigstore.dev/api/v1/log"
KEEP = ("sunlight_witness_add_checkpoint_requests_total",
        "sunlight_witness_log_entries_total",
        "sunlight_witness_known_logs")
LINE_RE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{(.*)\})?\s+([-+0-9.eEinfNa]+)(\s+\d+)?$')
LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url, ua, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def parse_metrics(text):
    rows = []
    for line in text.splitlines():
        if not line or line.startswith("#") or not line.startswith(KEEP):
            continue
        m = LINE_RE.match(line.strip())
        if not m:
            continue
        name, _, labels, value = m.group(1), m.group(2), m.group(3) or "", m.group(4)
        if name not in KEEP:
            continue
        lab = dict(LABEL_RE.findall(labels))
        rows.append([name, lab.get("origin", ""), lab.get("progress", ""), lab.get("error", ""), value])
    return rows


def append(path, header, rows):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


def log_error(out, msg):
    with open(os.path.join(out, "errors.log"), "a", encoding="utf-8") as f:
        f.write(f"{now_utc()}\t{msg}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="./witness_data")
    ap.add_argument("--days", type=float, default=14.0, help="how long to run")
    ap.add_argument("--metrics-every", type=int, default=600, help="seconds between witness metric scrapes (default 10 min)")
    ap.add_argument("--rekor-every", type=int, default=60, help="seconds between Rekor polls (default 1 min); 0 disables")
    ap.add_argument("--metrics-url", default=METRICS_URL)
    ap.add_argument("--contact", default="", help="e-mail put in the User-Agent so operators can reach you")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    ua = "hbs-witness-research/1.0" + (f" (+mailto:{a.contact})" if a.contact else "")
    end = time.time() + a.days * 86400
    next_m = next_r = 0.0
    print(f"collecting into {os.path.abspath(a.out)} until {datetime.fromtimestamp(end).isoformat(timespec='minutes')}")
    try:
        while time.time() < end:
            t = time.time()
            if t >= next_m:
                next_m = t + a.metrics_every
                try:
                    rows = parse_metrics(fetch(a.metrics_url, ua))
                    ts = now_utc()
                    append(os.path.join(a.out, "witness_metrics.csv"),
                           ["timestamp_utc", "metric", "origin", "progress", "error", "value"],
                           [[ts] + r for r in rows])
                    print(f"{ts} metrics: {len(rows)} rows")
                except Exception as e:
                    log_error(a.out, f"metrics {type(e).__name__}: {e}")
            if a.rekor_every and t >= next_r:
                next_r = t + a.rekor_every
                try:
                    j = json.loads(fetch(REKOR_URL, ua))
                    sth = j.get("signedTreeHead", "")
                    append(os.path.join(a.out, "rekor_checkpoints.csv"),
                           ["timestamp_utc", "tree_id", "tree_size", "root_hash", "checkpoint_first_line"],
                           [[now_utc(), j.get("treeID", ""), j.get("treeSize", ""), j.get("rootHash", ""),
                             sth.splitlines()[0] if sth else ""]])
                except Exception as e:
                    log_error(a.out, f"rekor {type(e).__name__}: {e}")
            time.sleep(max(1.0, min(next_m, next_r if a.rekor_every else next_m) - time.time()))
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()
