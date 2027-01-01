"""Run TLC on Witness.tla for every policy and fault set; write model_check.csv.

    python3 run.py /path/to/tla2tools.jar
"""
import csv, os, re, subprocess, sys, tempfile, shutil
jar = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
B = dict(Procs="{p1, p2}", B=2, MaxBlocks=4, MaxSig=5)
cases = [  # name, policy, procs, ambiguous, restore, alloc in backup, clone, invariants[, counters outside the backup]
    ("reserve: crash, ambiguous commit, two replicas, restore", "reserve", 2, 1, 1, 0, 0, ["SafeRelease", "SafeSign"]),
    ("reserve, allocator restored with the store (A1 violated)", "reserve", 2, 1, 1, 1, 0, ["SafeRelease"]),
    ("reserve, process memory cloned (A4 violated)", "reserve", 2, 1, 0, 0, 1, ["SafeRelease"]),
    ("M1: crash, ambiguous commit, two replicas", "cas", 2, 1, 0, 0, 0, ["SafeRelease"]),
    ("M1: same, stronger property (no leaf signed twice)", "cas", 2, 1, 0, 0, 0, ["SafeSign"]),
    ("M1 with restore", "cas", 2, 1, 1, 0, 0, ["SafeRelease"]),
    ("local counter, one process: crash, ambiguous commit", "local", 1, 1, 0, 0, 0, ["SafeRelease", "SafeSign"]),
    ("local counter, two replicas", "local", 2, 1, 0, 0, 0, ["SafeRelease"]),
    ("local counter, one process, restore", "local", 1, 1, 1, 0, 0, ["SafeRelease"]),
    ("local counter outside the backup, one process, restore", "local", 1, 1, 1, 0, 0, ["SafeRelease", "SafeSign"], 1),
    ("local counter outside the backup, two replicas", "local", 2, 1, 1, 0, 0, ["SafeRelease"], 1),
    ("static sectors, two replicas, restore", "sector", 2, 1, 1, 0, 0, ["SafeRelease"]),
    ("static sectors, counters outside the backup: crash, ambiguous commit, two replicas, restore", "sector", 2, 1, 1, 0, 0, ["SafeRelease", "SafeSign"], 1),
]
tf = lambda x: "TRUE" if x else "FALSE"
rows = []
for name, pol, procs, amb, res, aib, clone, invs, *ext in cases:
    d = tempfile.mkdtemp()
    shutil.copy(os.path.join(here, "Witness.tla"), d)
    cfg = f"""SPECIFICATION Spec
CONSTANTS
  p1 = p1
  p2 = p2
  Procs = {'{p1, p2}' if procs == 2 else '{p1}'}
  B = {B['B']}
  MaxBlocks = {B['MaxBlocks']}
  MaxSig = {B['MaxSig']}
  Policy = "{pol}"
  AllowAmbiguous = {tf(amb)}
  AllowRestore = {tf(res)}
  AllocInBackup = {tf(aib)}
  CtrInBackup = {tf(not ext)}
  AllowClone = {tf(clone)}
""" + "".join(f"INVARIANT {i}\n" for i in invs)
    open(os.path.join(d, "Witness.cfg"), "w").write(cfg)
    env = {k: v for k, v in os.environ.items() if k != "JAVA_TOOL_OPTIONS"}
    out = subprocess.run(["java", "-XX:+UseParallelGC", "-cp", jar, "tlc2.TLC", "-workers", "2", "-deadlock", "Witness"],
                         cwd=d, capture_output=True, text=True, env=env).stdout
    m = re.search(r"(\d+) states generated, (\d+) distinct states found", out)
    viol = re.search(r"Invariant (\w+) is violated", out)
    ok = "Model checking completed. No error has been found" in out
    depth = re.search(r"The depth of the complete state graph search is (\d+)", out)
    trace = len(re.findall(r"^State \d+:", out, flags=re.M)) if viol else ""
    if not (ok or viol):
        print(out[-3000:]); raise SystemExit("TLC failed: " + name)
    rows.append(dict(case=name, policy=pol, processes=procs, invariants=" and ".join(invs),
                     result="holds" if ok else f"violated ({viol.group(1)})",
                     distinct_states=m.group(2) if m else "", depth=depth.group(1) if depth else "",
                     counterexample_states=trace))
    print(rows[-1])
    shutil.rmtree(d)
with open(os.path.join(here, "model_check.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
