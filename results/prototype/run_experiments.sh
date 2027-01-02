#!/bin/bash
# Runs the prototype experiments of the paper and writes their raw results
# (JSON lines) to the directory given by OUT (default: ./out). Run it from the
# root of a Sunlight checkout with the patch applied:
#
#     OUT=/abs/path/out bash /abs/path/run_experiments.sh [alloc faults proc latency range replay anchor]
#
# Without arguments every group runs (about an hour and a half on two cores; the height-25
# tree of tall_test.go is separate, see the README). REPLAY must be the
# absolute path of the file written by analysis/make_replay_logs.py.
# summarize.py turns the results into the *_summary.csv files.
set -u -o pipefail
OUT=${OUT:-$PWD/out}; mkdir -p "$OUT"
groups=${*:-alloc faults proc latency range replay anchor}
run() { # run <output file> <package> <test> [VAR=value ...]
  local out=$1 pkg=$2 test=$3; shift 3
  if ! env LMS_EXP=1 "$@" go test "$pkg" -run "^$test\$" -count=1 -v -timeout 240m | grep '^{' >> "$out"; then
    echo "FAILED: $test $*" >&2; failed=1
  fi
}
failed=0
for g in $groups; do case $g in
alloc)
  rm -f "$OUT"/allocator_processes.jsonl "$OUT"/allocator_cost.jsonl
  run "$OUT"/allocator_processes.jsonl ./internal/hbs/ TestFileAllocatorProcesses HBS_ALLOC_PROCS=8
  run "$OUT"/allocator_cost.jsonl ./internal/witness/ TestAllocatorCost ;;
faults)
  rm -f "$OUT"/fault_experiment*.jsonl
  run "$OUT"/fault_experiment.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5
  run "$OUT"/fault_experiment_hss.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_KEY=hss
  run "$OUT"/fault_experiment_anchor.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_KEY=hss LMS_ANCHOR=1
  # the baselines local and sector with their counter files outside the backup
  run "$OUT"/fault_experiment_ext.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_EXT=1
  # reservation inside a fixed range of the key per replica
  run "$OUT"/fault_experiment_range.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_RANGE=1
  # a block is a whole bottom tree (top tree of height 15, bottom trees of height 10): no
  # two processes share a bottom tree, the allocation pattern of RFC 8554, Section 9.2
  run "$OUT"/fault_experiment_tree.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_KEY=hss15 LMS_BLOCK=1024
  run "$OUT"/fault_experiment_tree.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_KEY=hss15 LMS_BLOCK=1024 LMS_FAULTS=ha-restore
  # two replicas and a restore in the same run, for every configuration
  run "$OUT"/fault_experiment_harestore.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_FAULTS=ha-restore
  run "$OUT"/fault_experiment_harestore.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_FAULTS=ha-restore LMS_EXT=1
  run "$OUT"/fault_experiment_harestore.jsonl ./internal/witness/ TestLMSExperiment LMS_REPS=5 LMS_FAULTS=ha-restore LMS_RANGE=1 ;;
proc)
  # two witness processes per policy that share an SQLite store and are killed
  # with SIGKILL at random moments (lms_proc_test.go); 15 runs of two minutes
  rm -f "$OUT"/proc_kill.jsonl
  if ! env LMS_PROC=1 LMS_PROC_SECONDS=120 LMS_REPS=3 LMS_PROC_DIR="${LMS_PROC_DIR:-/tmp}" \
      go test ./internal/witness/ -run '^TestLMSProcKill$' -count=1 -v -timeout 240m | grep '^{' >> "$OUT"/proc_kill.jsonl; then
    echo "FAILED: TestLMSProcKill" >&2; failed=1
  fi ;;
latency)
  rm -f "$OUT"/latency_sessions.jsonl
  for s in 1 2 3 4 5; do
    f="$OUT"/latency_session_$s.tmp; rm -f "$f"
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_TALL=1
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_VERIFY=1
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_LAT_N=300 LMS_STORE=sqlite
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_LAT_N=300 LMS_STORE=sqlite LMS_VERIFY=1
    sed "s/^{/{\"session\":$s,/" "$f" >> "$OUT"/latency_sessions.jsonl; rm -f "$f"
  done ;;
range)
  # the three ways of keeping the state of a single tree, side by side in sessions of their own
  rm -f "$OUT"/latency_range_sessions.jsonl
  M='LMS_LAT_MODES=w4 (replace, reserve);w4 (replace, sector);w4 (replace, range);w4 (replace, sector in place)'
  for s in 1 2 3 4 5; do
    f="$OUT"/latency_range_$s.tmp; rm -f "$f"
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 "$M"
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_VERIFY=1 "$M"
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_LAT_N=300 LMS_STORE=sqlite "$M"
    run "$f" ./internal/witness/ TestLMSLatency LMS_LAT_REPS=1 LMS_LAT_N=300 LMS_STORE=sqlite LMS_VERIFY=1 "$M"
    sed "s/^{/{\"session\":$s,/" "$f" >> "$OUT"/latency_range_sessions.jsonl; rm -f "$f"
  done ;;
replay)
  rm -f "$OUT"/workload_replay.jsonl
  : "${REPLAY:?set REPLAY to the absolute path of replay_logs.json}"
  run "$OUT"/workload_replay.jsonl ./internal/witness/ TestLMSReplay LMS_REPLAY="$REPLAY" LMS_REPLAY_BLOCK=64 LMS_REPLAY_MININTV=60
  run "$OUT"/workload_replay.jsonl ./internal/witness/ TestLMSReplay LMS_REPLAY="$REPLAY" LMS_REPLAY_BLOCK=64
  run "$OUT"/workload_replay.jsonl ./internal/witness/ TestLMSReplay LMS_REPLAY="$REPLAY" LMS_REPLAY_BLOCK=256 LMS_REPLAY_MININTV=60 ;;
anchor)
  rm -f "$OUT"/anchor_client.jsonl
  run "$OUT"/anchor_client.jsonl ./internal/witness/ TestAnchorClient ;;
esac; done
exit $failed
