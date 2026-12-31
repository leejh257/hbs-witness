"""Write the input of TestLMSReplay from the pipeline's per-log rates.

    python3 make_replay_logs.py out_14d/per_log_rates.csv replay_logs.json
"""
import json
import sys

import pandas as pd

d = pd.read_csv(sys.argv[1])
d = d[d.signed_per_day > 0]
logs = [{"origin": r.origin, "signed": float(r.signed_per_day), "grow": float(r.grow_per_day),
         "busy": bool(r.heavy)} for r in d.itertuples()]
json.dump(logs, open(sys.argv[2], "w"))
print(len(logs), "logs,", sum(l["busy"] for l in logs), "busy")
