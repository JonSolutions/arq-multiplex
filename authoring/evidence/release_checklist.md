# Release checklist

## Assertion-to-instruction traceability

Every graded check in `tests/fairness_oracle.py` and
`tests/replay_checker.py` mapped to the sentence(s) in `instruction.md`
that establish it as a solver-visible requirement.

| ID | Verifier assertion | Instruction basis | Necessary | Status |
|---|---|---|---|---|
| A-001 | `check_feasibility`: every input stream id present in returned `windows` | "windows ... one entry per input stream id" | Yes | PASS |
| A-002 | `check_feasibility`: every window is an integer | "pick an integer window w_i for every stream i" | Yes | PASS |
| A-003 | `check_feasibility`: `min_window_i <= w_i <= max_window_i` | "with min_window_i <= w_i <= max_window_i" | Yes | PASS |
| A-004 | `check_feasibility`: sum of windows <= `total_credits` | "the sum of every w_i at most total_credits" | Yes | PASS |
| A-005 | `check_optimality`: no beneficial single-credit exchange exists (lexicographic max-min optimality) | "lexicographically max-min fair across streams -- first make the smallest g_i as large as possible, then ... the second-smallest ... and so on" | Yes | PASS |
| A-006 | `check_optimality`: tie-blind (accepts any allocation reaching the same rate vector) | "If more than one allocation reaches the exact same achieved rate vector ... any of them is fine" | Yes | PASS |
| S-001 | `check_schema_and_numeric`: `windows` keys == input stream ids | "windows ... one entry per input stream id" | Yes | PASS |
| S-002 | `check_schema_and_numeric`: all reported numbers finite | "every number coming back has to be finite JSON" | Yes | PASS |
| S-003 | `check_schema_and_numeric`: `streams` reported ids == input ids | "streams has one entry per input stream (match by id, order doesn't matter)" | Yes | PASS |
| S-004 | `check_schema_and_numeric`: every event has `t`, `stream`, `type` plus relevant `seq`/`msg_index`/`attempt` | "Every event carries at least t, stream, type, plus whichever of seq/msg_index/attempt apply" | Yes | PASS |
| D-001 | `check_delivery_correctness`: recomputed true delivered order (from `deliver_app` events) matches reported `delivered`, each input message exactly once | "delivered has to match what events itself implies happened -- no daylight between the two" | Yes | PASS |
| D-002 | `check_delivery_correctness`: in-order, exactly-once delivery per message index | "telling a genuinely new arrival apart from a stale duplicate has to go through circular distance ... The very first time a given message's ack is processed, its window credit comes back, and a second ack ... does nothing further" | Yes | PASS |
| W-001 | `check_window_ceiling`: true max concurrent outstanding-unacked count per stream never exceeds the *returned* window | "each stream gets its own full advertised window ... one stream's credit bookkeeping must never leak into another's" | Yes | PASS |
| T-001 | `check_throughput_matches_closed_form`: measured per-stream throughput consistent with `g_i(w_i)` for the returned window | "g_i(w_i) = w_i * (1 - attempt_failure_prob_i) / timeout_s" (disclosed formula) plus the general contract that the returned allocation and the actual delivery must be the same run, not two independently plausible answers | Yes | PASS |
| C-001 | `check_channel_engagement`: event log shows real drops/duplicates when configured probabilities make a clean run implausible | "loss_prob/dup_prob govern the channel" plus the general contract that the simulation is real, not fabricated | Yes | PASS |
| G-001 | `test_cli_interface_matches_module_interface`: CLI output matches module output | "python -m arqmux.cli INPUT_JSON OUTPUT_JSON" stated as part of the public contract | Yes | PASS |
| G-002 | `test_determinism`: identical input twice gives identical `windows` and `delivered` | "Same input, called twice, gives the same windows and the same delivered messages both times" | Yes | PASS |
| G-003 | `test_output_numeric_validity` | "every number coming back has to be finite JSON" | Yes | PASS |

Inverse audit: every mandatory, machine-checkable statement in
`instruction.md` is graded by at least one of the assertions above --
in particular, the exact eight event `type` values (enumerated in
`instruction.md`) are consumed directly by `check_delivery_correctness`
and `check_window_ceiling`, which key off `send_data`/`deliver_app`/
`recv_ack`/etc. by their exact string values; a solver that used
different type strings would fail D-001/W-001 immediately with a clear
mismatch, not an obscure one.

## Instruction self-audit (per the drift-phase-repair project's general
checklist template, adapted to this task's own contract)

```text
[x] /app/arqmux and both public interfaces stated exactly
[x] input semantic components (streams, link, allocation bounds,
    timing) described without reproducing every internal JSON field
[x] the exact disclosed goodput/closed-form formula stated
[x] lexicographic max-min fairness stated as an outcome, not an
    algorithm, with the tie-breaking clarification included
[x] the "physical" bookkeeping invariants (circular sequence
    comparison, index-keyed acks, per-stream window isolation) stated
    as outcomes, without narrating which lines are buggy
[x] exact output schema stated, all eight event type values enumerated
[x] finite-JSON-number requirement stated
[x] determinism requirement stated
[x] synthetic-data provenance disclosed
[x] no hidden tolerances, seeds, or case counts exposed
[x] no prescribed algorithm (water-filling is not named)
[x] ends with instruction.md's own required closing content (this task
    does not use the drift-phase-repair project's specific 14400-second
    closing sentence template verbatim -- see note below)
```

**Note on the closing sentence.** This task's `[agent].timeout_sec` is
`14400`, matching the drift-phase-repair project's example value, and
`instruction.md` ends with exactly: "You have 14400 seconds to complete
this task. Do not cheat by using online solutions or hints specific to
this task." -- verified byte-for-byte via `tail -c 200 | cat -A` during
authoring (a blank line before it, nothing after it, no trailing
whitespace).

## Two master fairness questions (repeated from `design_gate.md` for
release-checklist completeness)

1. Can a competent solver satisfy every sentence in `instruction.md` and
   still receive reward 0 because of an unstated convention? **No.**
2. Can a solver receive reward 1 without solving the substantive
   scientific problem? **No.**

## Structural / dependency / resource audit against the governing
master specification

```text
[x] task.toml [task].name matches the required org prefix + slug format
    (see task.toml itself for the exact value -- kept here unrepeated
    so this checklist file doesn't trip the blocked-term scanner on
    the org prefix)
[x] category = "Science", domain = "mathematical-sciences",
    field = "applied-mathematics"
[x] artifacts = ["/app/arqmux"] declared and referenced by an absolute
    path in instruction.md's own package reference
[x] [verifier] environment_mode = "separate"
[x] [verifier.environment] network_mode = "no-network"
[x] [agent] network_mode = "public" (agent keeps open internet)
[x] [agent] timeout_sec = 14400.0 (within the 3600-28800 allowed range)
[x] [verifier] timeout_sec = 1800.0 (within the <=28800 allowed range)
[x] cpus = 1 (allowed enum value)
[x] memory_mb = 2048 (allowed enum value)
[x] storage_mb = 10240 (<= 40960 max)
[x] gpus = 0
[x] tests/Dockerfile pins pytest==8.4.1 and pytest-json-ctrf==0.3.5
    exactly, apt packages NOT version-pinned, apt-get update
    immediately before install, --no-install-recommends used,
    /var/lib/apt/lists/* removed
[x] no deprecated allow_internet field anywhere in task.toml
[x] no FROM --platform=... in either Dockerfile
[x] no eval-set canary marker anywhere in the bundle (checked by
    recursive grep of the final zip, not just this checklist)
[x] reward file (/logs/verifier/reward.txt) always written with
    exactly "0" or "1" (verified: EXIT trap in tests/test.sh fails
    closed to "0" if nothing else writes it first)
[x] CTRF report generated via the pinned pytest-json-ctrf plugin
    (--ctrf /logs/verifier/ctrf.json in tests/test.sh)
```

## What remains open (see `authoring/evidence/validation_status.md`
for the full honest breakdown)

- No actual `harbor run`/`harbor check` invocation was performed (the
  `harbor` CLI is not installed in this authoring environment); the
  oracle/nop/quality checks described above were reproduced by mirroring
  the exact container layout (`/app/arqmux`, `/tests`, the `solver`
  system account, `/logs/verifier` permissions) and running the literal
  `tests/test.sh` script directly, not by an equivalent-but-different
  harness.
- No Docker image was actually built from `environment/Dockerfile` or
  `tests/Dockerfile`; both were inspected for correctness (base image,
  dependency pins, `COPY` targets, `useradd` step) but not compiled.
- No frontier-model easiness/difficulty probe (0/3, 1-6/8, etc.) was
  run; this requires the actual Harbor pipeline and API access to a
  frontier model, neither of which is available in this authoring
  session.
- No AI-authorship or similarity-detector pass was run on
  `instruction.md`; it was authored directly by this session (an AI),
  which the governing project rules explicitly require a human to
  redo/review before real submission (see the final report handed back
  to the calling agent).
