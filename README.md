# hbs-witness

Code, data and results for the paper *Applying Stateful Hash-Based Signature
Standards to Transparency-Log Witnesses: Workload, Design and Gaps in the Specifications*.

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25901866.svg)](https://doi.org/10.5281/zenodo.25901866)

The version that the submitted manuscript describes is release `v1.0.0`, archived at
<https://doi.org/10.5281/zenodo.25901866>. To cite the code and data:

> Jaeheung Lee. hbs-witness: code and data for "Applying Stateful Hash-Based Signature
> Standards to Transparency-Log Witnesses", version 1.0.0. Zenodo, 2027.
> https://doi.org/10.5281/zenodo.25901866

Code is under the ISC licence (`LICENSE`) and data under CC BY 4.0 (`data/LICENSE`); see the Licence section below.

| Directory | Contents |
|---|---|
| `sunlight-patch/` | Patch against the Sunlight witness (commit in `SUNLIGHT_COMMIT`): LMS and two-level HSS in Go (`internal/hbs`), the hash-based cosigner, the leaf-state policies (`reserve`, `cas`, `local` and `local` with static sectors per replica), reuse within a freshness window, the per-log rate limit, anchor mode, and the tests and experiments. |
| `emulator/` | Discrete-event emulator of a witness under crash, ambiguous-commit, replica and snapshot-restore faults. The pipeline runs it; its results for the paper are `analysis/out_14d/emulator_observed.csv` and `emulator_block_sweep.csv`. |
| `collector/` | The script that scraped a public witness's metrics and polled the Rekor log. |
| `data/witness-14d/` | Raw collector output, 15 to 29 December 2026 (gzip). |
| `analysis/` | `pipeline.py`, which turns the raw data into the workload tables, figures and `numbers.tex`; `derived_numbers.py`, which computes the further shares and key-life figures quoted in the text from those tables (`python3 derived_numbers.py out_14d`); `out_14d/` holds their output. |
| `model/` | TLA+ specification of leaf selection (`Witness.tla`), the script that runs TLC on every policy and fault set (`run.py`) and its result table. The policies are `reserve`, `cas`, `local` and `sector` (a fixed range per replica); `CtrInBackup` says whether the counter files of the last two are restored with the store. |
| `bench/` | Signature size and speed: `liboqs_benchmark.csv` (ML-DSA, SLH-DSA, XMSS and liboqs LMS, from `oqsbench.c`; raw runs in `oqs_results.jsonl`) and `lms_benchmark.csv` (our C implementation of LMS, `lmsbench.c`; raw runs in `lms_results.jsonl` and `lms_h5_results.jsonl`); `checkpoint_note_size.py` and its table of checkpoint sizes with several cosignatures; `cross_validate.py` and its result `cross_validation.csv`; two vector sets made by the C implementation; `witness_log_qpd.csv`, the declared rates from the witness network's log lists. |
| `results/prototype/` | Results from the patched witness (allocator, fault injection, latency, anchor check, workload replay, height-25 tree), the script that runs the experiments (`run_experiments.sh`) and the one that writes the `*_summary.csv` files (`summarize.py`). |

## Patched witness

    git clone https://github.com/FiloSottile/sunlight && cd sunlight
    git checkout $(cat ../sunlight-patch/SUNLIGHT_COMMIT)
    git apply ../sunlight-patch/sunlight-lms-witness.patch
    go test ./internal/hbs/ ./internal/witness/

The prototype is driven by these tests. The LMS settings are fields of the witness
package's `Config`; they are not wired into the configuration file of the `sunlight`
command.

All experiments of the paper, from the root of the patched checkout (about an hour and a half on
two cores; paths must be absolute, because `go test` runs in the package directory):

    python3 /abs/hbs-witness/analysis/make_replay_logs.py \
        /abs/hbs-witness/analysis/out_14d/per_log_rates.csv /abs/replay_logs.json
    OUT=/abs/out REPLAY=/abs/replay_logs.json bash /abs/hbs-witness/results/prototype/run_experiments.sh
    cp /abs/hbs-witness/results/prototype/summarize.py /abs/out/ && python3 /abs/out/summarize.py

`run_experiments.sh` takes group names to run a part: `alloc faults proc latency range replay anchor`.
`replay_logs.json` lists `{"origin", "signed", "grow", "busy"}` with rates per day.
What each group runs, and the variables the tests read:

| Group | Test | Variables |
|---|---|---|
| `alloc` | `TestFileAllocatorProcesses` (`internal/hbs`): several OS processes draw blocks from one allocator file | `HBS_ALLOC_PROCS` (8) |
| `alloc` | `TestAllocatorCost`: time of one durable block allocation | `LMS_ALLOC_DIR` selects the volume |
| `faults` | `TestLMSExperiment`: four policies (`local`, `sector`, `cas`, `reserve`) x faults, 1,500 steps | `LMS_REPS` (5), `LMS_STEPS`, `LMS_KEY=hss` (two-level key with small bottom trees), `LMS_ANCHOR=1` (fastest log in anchor mode), `LMS_BLOCK` (leaves per block, 64), `LMS_EXT=1` (the baselines `local` and `sector` with their counter files left out of the restore; results in `fault_experiment_ext.jsonl`), `LMS_RANGE=1` (`range`: reservation with one allocator file per replica over a fixed half of the key; results in `fault_experiment_range.jsonl`), `LMS_KEY=hss15 LMS_BLOCK=1024` (top tree of height 15, bottom trees of height 10 and a block of a whole bottom tree, the allocation pattern of RFC 8554, Section 9.2; results in `fault_experiment_tree.jsonl`), `LMS_FAULTS=ha-restore` (two replicas and a restore in the same run, for every configuration; results in `fault_experiment_harestore.jsonl`) |
| `proc` | `TestLMSProcKill` (`lms_proc_test.go`): two witnesses as separate OS processes that share an SQLite store and serve HTTP; a third process plays six logs and kills a witness with SIGKILL every 100 to 500 ms; five policies, three runs of two minutes each; results in `proc_kill.jsonl` | `LMS_PROC=1`, `LMS_PROC_SECONDS` (120), `LMS_REPS` (3), `LMS_PROC_POLICIES`, `LMS_PROC_DIR` (volume for the store, the key and the allocator files) |
| `latency` | `TestLMSLatency`: response size and latency per configuration, five sessions | `LMS_LAT_REPS`, `LMS_LAT_N` (2,000; 300 with SQLite), `LMS_STORE=sqlite`, `LMS_VERIFY=1` (verify before release), `LMS_TALL=1` (adds the height-20 tree) |
| `range` | `TestLMSLatency` for the three ways of keeping the state of a single tree (`reserve`, `sector`, `range`, and `sector` with its counter file overwritten in place and flushed once), five sessions of their own; results in `latency_range_sessions.jsonl` | `LMS_LAT_MODES` (parts of mode names, separated by semicolons) |
| `replay` | `TestLMSReplay`: the measured workload, three runs | `LMS_REPLAY` (absolute path), `LMS_REPLAY_BLOCK` (64, 256), `LMS_REPLAY_MININTV` (rate limit in seconds; 60, and one run without), `LMS_REPLAY_RESTARTS` |
| `anchor` | `TestAnchorClient`: proof size and time of the client check on a million-entry log | |

Every experiment uses the durable allocator and keeps the root records of the two-level
key on disk; `LMS_ALLOC=mem` and `LMS_KEYDIR=mem` switch back
to memory. The replicas of the fault experiments are two witness instances in one test
process that share the store, each with its own handle on the allocator file; the
process experiment (`proc`) runs them as separate processes instead.

`Config.LMSOmitOnRefusal` (add configuration, `reserve` policy) answers a request that the
rate limit would refuse, or for which the allocator gives no leaf, without the hash-based
cosignature instead of failing it; `TestLMSOmitOnRefusal` checks it. A log in anchor mode is
answered without its anchor when the allocator gives no leaf, in either configuration
(`TestLMSAnchorAllocatorFailure`).

A failure of the hash-based key when it signs is handled in the same way
(`TestLMSSignFailure`): where the witness may answer without the hash-based line, it does,
and it takes no further leaf for the log until the rate-limit or anchor interval has
passed. The rate limit also counts leaves whose commit failed, so that it holds while the
store refuses writes (`TestLMSRateLimitStoreFailure`). The allocator file must be a regular
file at the path that every process uses, not a symbolic link (`TestFileAllocatorSymlink`),
and must have one name (no hard link); the wait for its lock is bounded (`TestFileAllocatorLockTimeout`), and after a failure the witness does not call the allocator again for five seconds (`TestLMSAllocatorCooloff`). The lock file must not be removed while a witness runs. The fault experiment
has a fifth fault, `ambiguous` (the store writes and reports a failure), and its oracle
also detects the reuse of a leaf of the top tree of a two-level key.

The hash-based cosignature has no assigned signed-note signature type. Key IDs are computed
with the byte `0xff` that the format keeps for such types, followed by an identifier
(`sigType` in `internal/hbs/cosigner.go`).

The allocator is a file that is created once for a key (`hbs.CreateFileAllocator`, or `hbs.CreateFileAllocatorAt` for a range of the key that belongs to one host; `TestFileAllocatorRanges` checks two such ranges on one machine; `TestRootRecordRace` forces the interleaving of two processes that record the same new bottom tree), names
the key and carries a checksum. It is updated under an exclusive lock (flock; Linux, macOS
and the BSDs) with fsync and an atomic rename. A missing, foreign or damaged file is an
error and never a fresh start; do not delete the `.lock` file while a witness runs. Under
`reserve` a process holds one block for all its logs.

The single tree of height 25 is separate (about 40 minutes and more than 4 GB on two cores;
`LMS_H25_W=8` selects w=8, which we did not run):

    LMS_H25=1 GOMEMLIMIT=6GiB go test ./internal/hbs/ -run 'TestTallTree$' -count=1 -timeout 180m -v

Our results were measured on a shared virtual machine with two cores of an Intel Xeon at
2.3 GHz and a virtual disk.

Cross-validation against pyhsslms (`pip install pyhsslms`) and the C implementation:

    cc -O2 -o /abs/lmsbench bench/lmsbench.c -lcrypto
    python3 bench/cross_validate.py /abs/sunlight /abs/lmsbench > cross_validation.csv

The hash-based cosignature is a research prototype and not a C2SP-specified cosignature;
its signed-note signature type is `0xff` followed by an identifier (see above).

`results/prototype/go_test_final.log` holds the output of `go test ./internal/hbs/
./internal/witness/` on the final patch. All experiments and latency sessions
(`run_experiments.sh` with every group) were run on 2 and 3 January 2027 with the code of
the final patch. `TestRFC9858Vectors` was added afterwards: it checks the two test cases of RFC 9858,
Appendix A, for SHA-256/192 (A.1: LMS_SHA256_M24_H5 with LMOTS_SHA256_N24_W8; A.4:
LMS_SHA256_M24_H20 with LMOTS_SHA256_N24_W4). Both signatures verify, and from the private
key of A.1 the implementation computes the RFC's public key and signature byte for byte.
It adds one test file and changes no other. `TestLMSAnchorReuseAge` covers the age at which a stored anchor is reused after
a failed commit.

## Model checking

    python3 model/run.py /path/to/tla2tools.jar     # TLC, from github.com/tlaplus/tlaplus releases

TLC runs with two workers, so for the cases in which an invariant is violated the number of
states explored before the violation, and sometimes the length of the reported trace, vary
from run to run. The cases that hold are exhaustive and reproduce exactly.

## Workload analysis

    cd analysis
    python3 pipeline.py --metrics ../data/witness-14d/witness_metrics.csv.gz \
        --rekor ../data/witness-14d/rekor_checkpoints.csv.gz \
        --qpd ../bench/witness_log_qpd.csv --out out \
        --emulate 5 --emulator ../emulator/witness_emulator.py

Needs Python 3.8+, pandas, numpy and matplotlib. `out/numbers.tex` holds the macros the
manuscript reads.

## Collecting new data

    python3 collector/witness_data_collector.py --out ./witness_data --days 14 --contact you@example.org

The collector reads public endpoints only, every ten minutes (metrics) and every minute
(Rekor checkpoint), and identifies itself in the User-Agent.

## Licence

- Code and models (emulator, analysis, collector, TLA+ model, benchmarks): ISC, see `LICENSE`.
- `sunlight-patch/`: a derivative of Sunlight, under Sunlight's ISC licence
  (`sunlight-patch/LICENSE.sunlight`, Copyright The Sunlight Authors); the added lines are
  Copyright (c) 2026 Jaeheung Lee under the same terms.
- `data/` and the result tables under `analysis/out_14d/`, `results/` and `model/`:
  CC BY 4.0, see `data/LICENSE`.

## Citation

Jaeheung Lee. Applying Stateful Hash-Based Signature Standards to Transparency-Log
Witnesses: Workload, Design and Gaps in the Specifications. Manuscript in preparation, 2027.
