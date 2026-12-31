# hbs-witness

Code, data and results for the paper *Stateful Hash-Based Cosignatures for
Transparency-Log Witnesses: A Workload-Driven Design and Its Implementation*.

| Directory | Contents |
|---|---|
| `sunlight-patch/` | Patch against the Sunlight witness (commit in `SUNLIGHT_COMMIT`): LMS and two-level HSS in Go (`internal/hbs`), the hash-based cosigner, the leaf-state policies (`cas`, `reserve`, `local`), reuse within a freshness window, the per-log rate limit, anchor mode, and the tests and experiments. |
| `emulator/` | Discrete-event emulator of a witness under crash, ambiguous-commit, replica and snapshot-restore faults, with its result tables. |
| `collector/` | The script that scraped a public witness's metrics and polled the Rekor log. |
| `data/witness-14d/` | Raw collector output, 15 to 29 December 2026 (gzip). |
| `analysis/` | `pipeline.py`, which turns the raw data into every workload table, figure and number of the paper; `out_14d/` holds its output. |
| `model/` | TLA+ specification of leaf selection (`Witness.tla`), the script that runs TLC on every policy and fault set (`run.py`) and its result table. |
| `bench/` | Signature size and speed benchmarks (liboqs, reference LMS) and cross-validation vectors. |
| `results/prototype/` | Fault-injection, latency, tree-generation and workload-replay results from the patched witness. |

## Patched witness

    git clone https://github.com/FiloSottile/sunlight && cd sunlight
    git checkout $(cat ../sunlight-patch/SUNLIGHT_COMMIT)
    git apply ../sunlight-patch/sunlight-lms-witness.patch
    go test ./internal/hbs/ ./internal/witness/

Experiments (each prints JSON lines):

    # fault injection: policies x faults        (add LMS_KEY=hss or LMS_ANCHOR=1)
    LMS_EXP=1 go test ./internal/witness/ -run 'TestLMSExperiment$' -count=1 -v
    # response size and latency                 (LMS_STORE=sqlite: durable store; LMS_VERIFY=1: verify before release)
    LMS_EXP=1 go test ./internal/witness/ -run 'TestLMSLatency$' -count=1 -v
    # client check for anchor mode: proof size and time on a million-entry log
    LMS_EXP=1 go test ./internal/witness/ -run 'TestAnchorClient$' -count=1 -v
    # cost of one block at the durable allocator
    LMS_EXP=1 go test ./internal/witness/ -run 'TestAllocatorCost$' -count=1 -v
    # single tree of height 25 (about 40 minutes and more than 4 GB on two cores)
    LMS_H25=1 GOMEMLIMIT=6GiB go test ./internal/hbs/ -run 'TestTallTree$' -count=1 -timeout 180m -v
    # replay of the measured workload (about ten minutes)
    python3 ../analysis/make_replay_logs.py ../analysis/out_14d/per_log_rates.csv replay_logs.json
    LMS_REPLAY=replay_logs.json LMS_REPLAY_BLOCK=64 go test ./internal/witness/ \
        -run 'TestLMSReplay$' -count=1 -timeout 120m -v

`replay_logs.json` lists `{"origin", "signed", "grow", "busy"}` with rates per day.

The hash-based cosignature uses private-use signature type bytes (0x7e for LMS, 0x7d for
HSS). It is a research prototype and not a C2SP-specified cosignature.

## Model checking

    python3 model/run.py /path/to/tla2tools.jar     # TLC, from github.com/tlaplus/tlaplus releases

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

Jaeheung Lee. Stateful Hash-Based Cosignatures for Transparency-Log Witnesses: A
Workload-Driven Design and Its Implementation. Manuscript in preparation, 2026.
