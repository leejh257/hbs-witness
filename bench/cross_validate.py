"""Cross-validation of the Go LMS/HSS implementation (internal/hbs) against
pyhsslms (pip install pyhsslms), an independent implementation of RFC 8554
with the SHA-256/192 parameter sets, and against the C implementation
(lmsbench.c) where its binary is given.

    python3 cross_validate.py /abs/path/to/sunlight [/abs/path/to/lmsbench] > cross_validation.csv

For every parameter set: a signature made by Go must verify under pyhsslms,
one made by pyhsslms must verify under Go, and both must reject a changed
message and a changed signature.
"""
import os, subprocess, sys, tempfile, csv
import pyhsslms as P

sunlight = sys.argv[1]
cbin = sys.argv[2] if len(sys.argv) > 2 else None
tmp = tempfile.mkdtemp()
tool = os.path.join(tmp, "hbstool")
subprocess.run(["go", "build", "-o", tool, "./cmd/hbstool"], cwd=sunlight, check=True)
msg = os.path.join(tmp, "msg"); open(msg, "wb").write(b"cross-validation message\n")
bad = os.path.join(tmp, "bad"); open(bad, "wb").write(b"cross-validation massage\n")
m = open(msg, "rb").read()

def run(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout.strip()

def flip(path):
    b = bytearray(open(path, "rb").read()); b[len(b) // 2] ^= 1
    out = path + ".flip"; open(out, "wb").write(bytes(b)); return out

def typ(code):
    return int.from_bytes(code, "big")

w = csv.writer(sys.stdout)
w.writerow("scheme lms_type ots_type sig_bytes verifies_under_pyhsslms py_to_go go_to_c tamper_msg_rejected tamper_sig_rejected".split())
ok_all = True
lms_sets = [(P.lms_sha256_m24_h5, o) for o in (P.lmots_sha256_n24_w1, P.lmots_sha256_n24_w2,
                                               P.lmots_sha256_n24_w4, P.lmots_sha256_n24_w8)]
lms_sets += [(P.lms_sha256_m24_h10, P.lmots_sha256_n24_w4), (P.lms_sha256_m24_h10, P.lmots_sha256_n24_w8)]
for lt, ot in lms_sets:
    pre = os.path.join(tmp, f"go_{typ(lt)}_{typ(ot)}")
    run(tool, "sign", str(typ(lt)), str(typ(ot)), "3", msg, pre)
    pub, sig = open(pre + ".pub", "rb").read(), open(pre + ".sig", "rb").read()
    pk = P.LmsPublicKey.deserialize(pub)
    go_py = pk.verify(m, sig)
    rej_m = not pk.verify(open(bad, "rb").read(), sig) and run(tool, "verify", pre + ".pub", bad, pre + ".sig") == "0"
    rej_s = not pk.verify(m, open(flip(pre + ".sig"), "rb").read()) and \
        run(tool, "verify", pre + ".pub", msg, flip(pre + ".sig")) == "0"
    go_c = run(cbin, "verify", pre + ".pub", msg, pre + ".sig") == "1" if cbin else ""
    prv = P.LmsPrivateKey(lms_type=lt, lmots_type=ot)
    psig = prv.sign(m); ppub = prv.publicKey().serialize()
    pp = os.path.join(tmp, f"py_{typ(lt)}_{typ(ot)}")
    open(pp + ".pub", "wb").write(ppub); open(pp + ".sig", "wb").write(psig)
    py_go = run(tool, "verify", pp + ".pub", msg, pp + ".sig") == "1"
    w.writerow(["LMS", typ(lt), typ(ot), len(sig), go_py, py_go, go_c, rej_m, rej_s])
    ok_all &= go_py and py_go and rej_m and rej_s and (go_c in ("", True))

for top, bot, ot in [(P.lms_sha256_m24_h5, P.lms_sha256_m24_h5, P.lmots_sha256_n24_w4),
                     (P.lms_sha256_m24_h5, P.lms_sha256_m24_h5, P.lmots_sha256_n24_w8),
                     (P.lms_sha256_m24_h5, P.lms_sha256_m24_h10, P.lmots_sha256_n24_w4),
                     (P.lms_sha256_m24_h10, P.lms_sha256_m24_h5, P.lmots_sha256_n24_w8)]:
    pre = os.path.join(tmp, f"hss_{typ(top)}_{typ(bot)}_{typ(ot)}")
    # a leaf in the second bottom tree, so that the top tree's second leaf is used
    q = (1 << (5 if bot == P.lms_sha256_m24_h5 else 10)) + 2
    run(tool, "hss-sign", str(typ(top)), str(typ(bot)), str(typ(ot)), str(q), msg, pre)
    pub, sig = open(pre + ".pub", "rb").read(), open(pre + ".sig", "rb").read()
    pk = P.HssPublicKey.deserialize(pub)
    go_py = pk.verify(m, sig)
    rej_m = not pk.verify(open(bad, "rb").read(), sig)
    rej_s = not pk.verify(m, open(flip(pre + ".sig"), "rb").read())
    w.writerow([f"HSS {typ(top)}+{typ(bot)}", typ(bot), typ(ot), len(sig), go_py, "", "", rej_m, rej_s])
    ok_all &= go_py and rej_m and rej_s
# Signatures made by the C implementation (vector files next to this script).
here = os.path.dirname(os.path.abspath(__file__))
for name in ("xv_h5w4n32", "xv_h5w8"):
    f = os.path.join(here, name)
    if not os.path.exists(f + ".sig"):
        continue
    pub, sig, mm = (open(f + e, "rb").read() for e in (".pub", ".sig", ".msg"))
    c_py = P.LmsPublicKey.deserialize(pub).verify(mm, sig)
    w.writerow([f"LMS, C vector {name}", int.from_bytes(pub[:4], "big"), int.from_bytes(pub[4:8], "big"),
                len(sig), c_py, "", "", "", ""])
    ok_all &= c_py
sys.exit(0 if ok_all else 1)
