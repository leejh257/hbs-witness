------------------------------ MODULE Witness ------------------------------
(* Leaf selection of a witness that cosigns one log with a stateful           *)
(* hash-based key, under crashes, ambiguous commits, replicas and restores    *)
(* of the store.  Every signature is over a distinct message (the cosigned    *)
(* message contains a timestamp), so "no leaf is released with two messages"  *)
(* means "no leaf is released twice".                                         *)
EXTENDS Naturals, FiniteSets

CONSTANTS Procs,          \* witness processes (replicas)
          B,              \* leaves per block
          MaxBlocks,      \* blocks the allocator can hand out (bounds the model)
          MaxSig,         \* signatures computed in a behaviour (bounds the model)
          Policy,         \* "reserve", "cas" (M1 alone), "local" or "sector"
          AllowAmbiguous, \* a commit may take effect and still report an error
          AllowRestore,   \* the store may be restored to a snapshot
          AllocInBackup,  \* violate A1: the allocator is restored with the store
          CtrInBackup,    \* the local counter files are restored with the store
          AllowClone      \* violate A4: a process's memory may be copied to another

VARIABLES store,    \* [ver, leaf]: version of the stored checkpoint, leaf of its cosignature
          alloc,    \* blocks handed out so far
          lctr,     \* lctr[p]: leaf counter in replica p's local file ("local")
          snap,     \* snapshot: [store, alloc, lctr]
          mem,      \* mem[p] = [next, end]: unused part of the block p holds (next = 0: none)
          req,      \* req[p] = [st, ver, leaf, msg]: request in progress at p
          nmsg,     \* messages signed so far
          signed,   \* <<leaf, msg>> for every signature computed
          released  \* <<leaf, msg>> for every signature that left the witness

vars == <<store, alloc, lctr, snap, mem, req, nmsg, signed, released>>

Idle    == [st |-> "idle", ver |-> 0, leaf |-> 0, msg |-> 0]
NoBlock == [next |-> 0, end |-> 0]

Init == /\ store = [ver |-> 0, leaf |-> 0]
        /\ alloc = 0
        /\ lctr = [p \in Procs |-> 0]
        /\ snap = [store |-> [ver |-> 0, leaf |-> 0], alloc |-> 0, lctr |-> [p \in Procs |-> 0]]
        /\ mem = [p \in Procs |-> NoBlock]
        /\ req = [p \in Procs |-> Idle]
        /\ nmsg = 0
        /\ signed = {}
        /\ released = {}

(* p reads the store, takes a leaf according to the policy and signs. *)
Begin(p, leaf) ==
    /\ req' = [req EXCEPT ![p] = [st |-> "signed", ver |-> store.ver, leaf |-> leaf, msg |-> nmsg + 1]]
    /\ nmsg' = nmsg + 1
    /\ signed' = signed \cup {<<leaf, nmsg + 1>>}
    /\ UNCHANGED <<store, snap, released>>

SignReserve(p) ==
    /\ Policy = "reserve"
    /\ IF mem[p].next = 0 \/ mem[p].next > mem[p].end
       THEN /\ alloc < MaxBlocks
            /\ alloc' = alloc + 1
            /\ mem' = [mem EXCEPT ![p] = [next |-> alloc * B + 2, end |-> (alloc + 1) * B]]
            /\ Begin(p, alloc * B + 1)
       ELSE /\ mem' = [mem EXCEPT ![p].next = @ + 1]
            /\ Begin(p, mem[p].next)
            /\ UNCHANGED alloc
    /\ UNCHANGED lctr

SignCas(p) ==
    /\ Policy = "cas"
    /\ store.leaf < MaxBlocks * B
    /\ Begin(p, store.leaf + 1)
    /\ UNCHANGED <<alloc, lctr, mem>>

(* "sector" is "local" with a fixed, disjoint range of leaves per replica. *)
Off(p) == IF Policy = "sector" /\ p # (CHOOSE q \in Procs : TRUE) THEN MaxBlocks * B ELSE 0

SignLocal(p) ==
    /\ Policy \in {"local", "sector"}
    /\ lctr[p] < MaxBlocks * B
    /\ lctr' = [lctr EXCEPT ![p] = @ + 1]      \* persisted before signing
    /\ Begin(p, Off(p) + lctr[p] + 1)
    /\ UNCHANGED <<alloc, mem>>

Sign(p) == /\ req[p].st = "idle"
           /\ nmsg < MaxSig
           /\ (SignReserve(p) \/ SignCas(p) \/ SignLocal(p))

(* Compare-and-swap on the store: succeeds only on the version that was read. *)
Commit(p) ==
    /\ req[p].st = "signed"
    /\ IF store.ver = req[p].ver
       THEN /\ store' = [ver |-> store.ver + 1, leaf |-> req[p].leaf]
            /\ req' = [req EXCEPT ![p].st = "committed"]
       ELSE /\ req' = [req EXCEPT ![p] = Idle]
            /\ UNCHANGED store
    /\ UNCHANGED <<alloc, lctr, snap, mem, nmsg, signed, released>>

(* The write takes effect but the process sees an error and releases nothing. *)
AmbiguousCommit(p) ==
    /\ AllowAmbiguous
    /\ req[p].st = "signed"
    /\ store.ver = req[p].ver
    /\ store' = [ver |-> store.ver + 1, leaf |-> req[p].leaf]
    /\ req' = [req EXCEPT ![p] = Idle]
    /\ UNCHANGED <<alloc, lctr, snap, mem, nmsg, signed, released>>

Release(p) ==
    /\ req[p].st = "committed"
    /\ released' = released \cup {<<req[p].leaf, req[p].msg>>}
    /\ req' = [req EXCEPT ![p] = Idle]
    /\ UNCHANGED <<store, alloc, lctr, snap, mem, nmsg, signed>>

(* A crash at any point: the process loses its memory and its request. *)
Crash(p) ==
    /\ mem' = [mem EXCEPT ![p] = NoBlock]
    /\ req' = [req EXCEPT ![p] = Idle]
    /\ UNCHANGED <<store, alloc, lctr, snap, nmsg, signed, released>>

Snapshot ==
    /\ snap' = [store |-> store, alloc |-> alloc, lctr |-> lctr]
    /\ UNCHANGED <<store, alloc, lctr, mem, req, nmsg, signed, released>>

(* The store, and the local counter files if they are part of the backup, go  *)
(* back to the snapshot. Processes                                            *)
(* may keep running; a crash is a separate step.                              *)
Restore ==
    /\ AllowRestore
    /\ store' = snap.store
    /\ lctr' = IF CtrInBackup THEN snap.lctr ELSE lctr
    /\ alloc' = IF AllocInBackup THEN snap.alloc ELSE alloc
    /\ UNCHANGED <<snap, mem, req, nmsg, signed, released>>

Clone(p, q) ==
    /\ AllowClone
    /\ p # q
    /\ mem' = [mem EXCEPT ![q] = mem[p]]
    /\ UNCHANGED <<store, alloc, lctr, snap, req, nmsg, signed, released>>

Next == \/ \E p \in Procs : Sign(p) \/ Commit(p) \/ AmbiguousCommit(p) \/ Release(p) \/ Crash(p)
        \/ Snapshot \/ Restore
        \/ \E p, q \in Procs : Clone(p, q)

Spec == Init /\ [][Next]_vars

(* R1: no leaf is released with two messages. *)
SafeRelease == \A a, b \in released : a[1] = b[1] => a[2] = b[2]
(* Stronger: no leaf is ever used for two signatures. *)
SafeSign    == \A a, b \in signed : a[1] = b[1] => a[2] = b[2]
=============================================================================
