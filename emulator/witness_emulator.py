"""
Discrete-event emulator of a transparency-log witness that cosigns with a stateful
hash-based signature (LMS/XMSS-style one-time leaves), modelled on the add-checkpoint
flow of Sunlight's witness (sign -> compare-and-swap (CAS) of the per-log record ->
release only if the CAS succeeded; on an ambiguous CAS, drop the cached record).

It tracks leaves only: a safety violation is the release of two cosignatures on
different messages under the same one-time leaf. Signing cost/size come from the
separate benchmarks, not from here.

State-handling policies
  A_after   : leaf counter in a local file, written AFTER the cosignature is released
  B_before  : leaf counter in a local file, written BEFORE signing (store-callback style)
  C_cas     : leaf counter inside the same CAS record as the checkpoint (M1)
  D_cas_res : reservation: every process takes blocks of leaves, for all its logs, from a
              global monotonic allocator kept outside the rollback domain, and holds its
              position in the block in memory only (RFC 10033 5.9); the checkpoint is
              still committed by CAS before release

Optional request handling
  M2 idempotent : a request that does not grow the tree gets the stored cosignature back
  M3 rate cap   : at most one new leaf per log per `rate_cap_s` seconds (else 429, log retries)

Faults
  crash      : process crash at a random step of a request (probability per request)
  ambiguous  : CAS persisted but reported an error (probability per CAS)
  ha         : two witness instances with the same key behind a load balancer
  restore    : at `restore_day`, all persistent state on the witness's storage is
               rolled back to a snapshot `restore_age_h` hours old (allocator excepted)
"""
import random, heapq
from dataclasses import dataclass, field

@dataclass
class Config:
    policy: str = "C_cas"
    m2: bool = True
    m3: bool = False
    rate_cap_s: float = 60.0
    days: float = 30.0
    logs: list = field(default_factory=list)      # list of (name, qpd, p_progress)
    utilization: float = 1.0                       # fraction of declared qpd actually used
    p_crash: float = 0.0
    p_ambiguous: float = 0.0
    ha: bool = False
    restore_day: float = -1.0
    restore_age_h: float = 24.0
    block_size: int = 1024                         # D_cas_res reservation block (leaves)
    sector_size: int = 2 ** 20                     # leaves per log sector (A/B/C)
    seed: int = 0

class Witness:
    def __init__(self, cfg, rng):
        self.cfg, self.rng = cfg, rng
        self.backend = {}        # CAS store: log -> dict(size, cosig_msg, leaf, block, off, t_last)
        self.localfile = [{}, {}]  # per instance: log -> next leaf (A/B)
        self.cache = [{}, {}]      # per instance: in-memory working state, log -> next leaf
        self.alloc_next = 0        # global monotonic block allocator (never rolled back)
        self.inst_block = [None, None]  # D: per instance -> [block, offset], for all logs
        self.released = {}         # (log, leaf) -> message
        self.violations = 0
        self.leaves_used = set()
        self.leaves_reserved = 0
        self.sigs = self.reuse_hits = self.idempotent = self.rejected429 = 0
        self.snapshots = []

    # --- persistent-state snapshot / restore (restore rolls back backend + local files) ---
    def snapshot(self, t):
        import copy
        self.snapshots.append((t, copy.deepcopy(self.backend), copy.deepcopy(self.localfile)))
    def restore(self, t, age_s):
        cand = [s for s in self.snapshots if s[0] <= t - age_s]
        if not cand: return
        _, b, lf = cand[-1]
        import copy
        self.backend, self.localfile = copy.deepcopy(b), copy.deepcopy(lf)
        for i in (0, 1): self.restart(i)
    def restart(self, i):
        self.cache[i] = {}
        self.inst_block[i] = None

    def _release(self, log, leaf, msg):
        key = (log, leaf)
        prev = self.released.get(key)
        if prev is not None and prev != msg:
            self.violations += 1
        self.released[key] = msg
        self.leaves_used.add(key)
        self.sigs += 1

    def _take_block(self):
        b = self.alloc_next; self.alloc_next += 1; self.leaves_reserved += self.cfg.block_size
        return b

    def handle(self, i, t, log, size, progress):
        cfg, rng = self.cfg, self.rng
        rec = self.backend.get(log, {"size": 0, "cosig_msg": None, "leaf": 0, "t_last": -1e18})
        msg = (log, size)
        if (not progress) and cfg.m2 and rec["cosig_msg"] == msg:
            self.idempotent += 1; return "cached"
        if cfg.m3 and t - rec["t_last"] < cfg.rate_cap_s:
            if rec["cosig_msg"] == msg: self.idempotent += 1; return "cached"
            self.rejected429 += 1; return "429"
        crash_step = rng.randrange(4) if rng.random() < cfg.p_crash else None   # 0 pick,1 sign,2 persist,3 release
        # ---- pick leaf ----
        P = cfg.policy
        if P in ("A_after", "B_before"):
            if log not in self.cache[i]:
                self.cache[i][log] = self.localfile[i].get(log, 0)
            leaf = self.cache[i][log]
            if P == "B_before":
                self.localfile[i][log] = leaf + 1          # durable before signing
            self.cache[i][log] = leaf + 1
        elif P == "C_cas":
            leaf = rec["leaf"]
        elif P == "D_cas_res":
            ib = self.inst_block[i]
            if ib is None or ib[1] >= cfg.block_size:
                ib = [self._take_block(), 0]; self.inst_block[i] = ib
            leaf = ib[0] * cfg.block_size + ib[1]
            ib[1] += 1                                     # the leaf is spent before it signs
        if crash_step == 0: self.restart(i); return "crash"
        # ---- sign (in memory) ----
        if crash_step == 1: self.restart(i); return "crash"
        # ---- persist ----
        if P in ("A_after", "B_before"):
            new = dict(rec, size=size, cosig_msg=msg, t_last=t)
            self.backend[log] = new
        else:
            new = dict(rec, size=size, cosig_msg=msg, t_last=t)
            if P == "C_cas": new["leaf"] = leaf + 1
            # CAS: fails if another instance changed the record since we read it
            if self.backend.get(log, {"size": 0, "cosig_msg": None, "leaf": 0, "t_last": -1e18}) != rec:
                return "conflict"
            self.backend[log] = new
            if rng.random() < cfg.p_ambiguous:
                self.cache[i].pop(log, None); return "ambiguous"     # persisted, but not released
        if crash_step == 2: self.restart(i); return "crash"
        # ---- release ----
        self._release(log, leaf, msg)
        if P == "A_after":
            if crash_step == 3: self.restart(i); return "crash_after_release"
            self.localfile[i][log] = leaf + 1
        return "ok"

def run(cfg):
    rng = random.Random(cfg.seed)
    w = Witness(cfg, rng)
    T = cfg.days * 86400
    ev = []
    sizes = {}
    for name, qpd, pprog in cfg.logs:
        rate = qpd * cfg.utilization / 86400.0
        if rate <= 0: continue
        t = rng.expovariate(rate)
        while t < T:
            heapq.heappush(ev, (t, name, pprog)); t += rng.expovariate(rate)
    next_snap = 0.0
    restored = False
    pending = []   # 429 retries
    while ev:
        t, name, pprog = heapq.heappop(ev)
        while next_snap <= t:
            w.snapshot(next_snap); next_snap += 3600.0
        if cfg.restore_day >= 0 and not restored and t >= cfg.restore_day * 86400:
            w.restore(t, cfg.restore_age_h * 3600); restored = True
        progress = rng.random() < pprog or sizes.get(name, 0) == 0
        if progress: sizes[name] = sizes.get(name, 0) + rng.randint(1, 50)
        inst = rng.randrange(2) if cfg.ha else 0
        r = w.handle(inst, t, name, sizes[name], progress)
        if r == "429":
            heapq.heappush(ev, (t + cfg.rate_cap_s, name, 0.0))   # retry same tree size later
    return dict(policy=cfg.policy, m2=cfg.m2, m3=cfg.m3, ha=cfg.ha, p_crash=cfg.p_crash,
                p_ambiguous=cfg.p_ambiguous, restore=cfg.restore_day >= 0, seed=cfg.seed,
                signatures=w.sigs, violations=w.violations, leaves_used=len(w.leaves_used),
                leaves_reserved=w.leaves_reserved, idempotent=w.idempotent, rejected429=w.rejected429)
