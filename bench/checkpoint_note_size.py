"""Size in bytes of a signed-note checkpoint with k witness cosignatures, when the log and
all witnesses use the same signature scheme (writes checkpoint_note_size.csv).

A signature line is "\u2014 <name> <base64(key id (4 bytes) || signature)>\\n"; a cosignature
puts an 8-byte timestamp before the signature. The checkpoint body, with the blank line
after it, has 110 bytes, and key names have 29 characters.

    python3 checkpoint_note_size.py > checkpoint_note_size.csv
"""
import csv, sys

BODY, NAME = 110, 29
SIG = {"Ed25519": 64, "LMS n24 w4 h20": 1260 + 24 * 20, "LMS n24 w8 h20": 660 + 24 * 20,
       "LMS n24 w8 h25": 660 + 24 * 25, "HSS n24 w8 h10+15": 1972,
       "ML-DSA-44": 2420, "SLH-DSA-128s": 7856}

def b64(n):
    return 4 * ((n + 2) // 3)

def line(payload):
    return len("\u2014 ".encode()) + NAME + 1 + b64(4 + payload) + 1

w = csv.writer(sys.stdout, lineterminator="\n")
ks = (0, 3, 8, 16)
w.writerow(["scheme"] + [f"k={k}" for k in ks])
for name, sig in SIG.items():
    w.writerow([name] + [BODY + line(sig) + k * line(8 + sig) for k in ks])
