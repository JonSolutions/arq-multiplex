# Data provenance

All input scenarios used by this task -- both the hidden verifier suite
and anything an agent might construct itself while developing a fix --
are synthetic. Nothing here is a real network capture, a real traffic
trace, or a measurement from an actual deployed system.

## What generates the data

`tests/generator.py` builds every hidden scenario from a small, fully
disclosed physical model:

- Each stream's `attempt_failure_prob` is set to `1 - (1 - loss_prob)^2`,
  i.e. the probability that either the data packet or its ack (each
  independently subject to `loss_prob` for that stream) fails to get
  through on a given attempt. This is the same effective probability the
  channel model (`environment/app/arqmux/channel.py`) actually uses when
  drawing outcomes, so the disclosed closed-form goodput and the
  simulated delivery statistics describe the same process.
- The channel's per-attempt outcome (lost, duplicated, delay) is drawn
  by a deterministic PRNG keyed on `(seed, stream_id, attempt_no, kind)`
  -- see `channel.py`'s `data_outcome`/`ack_outcome`. Given the seed
  carried in the scenario's own `link.seed` field, every outcome is
  reproducible from the payload alone; nothing depends on wall-clock
  time, host, or process scheduling.
- Every scenario's link timing (`min_delay_s=0.40`, `max_delay_s=0.48`,
  `timeout_s=1.0`) and the loss-probability/window ranges used in
  scenarios large enough for the throughput check to fire were chosen
  by an empirical sweep recorded in
  `authoring/evidence/validation_status.md`, not guessed.

## Independence from the reference solution

The generator (`tests/generator.py`) does not import, call, or share
any code with `solution/reference_allocator.py` or
`solution/reference_solver.py`. It only calls the shared, disclosed
formula (`_afp`) and constructs plain JSON-shaped payload dictionaries.
Ground truth for a given scenario is derived at verification time by
two independent checker modules (`tests/fairness_oracle.py` and
`tests/replay_checker.py`), neither of which imports the reference
solver's allocation or transport code -- see
`authoring/evidence/design_gate.md` and the Verification section of
`README.md` for how each one is independently justified.

## Seeds and reproducibility

Every scenario in `tests/generator.py` (`HIDDEN_SUITE` and
`HAND_CRAFTED`) carries its own literal integer seed (101, 202, 303,
... 9001, 9002, 9003). Nothing about the hidden suite depends on
Python's global random state, on iteration order of an unordered
container leaking into the channel draws, or on any value not present
in the scenario's own payload. Re-running `generator.hidden_instances()`
any number of times in this process, or in a fresh process, produces
byte-identical payload dictionaries (verified during authoring: two
separate invocations of `hidden_instances()` produced identical
`json.dumps(..., sort_keys=True)` output for all 12 scenarios).

## Why synthetic data is appropriate here

The graded work is a mathematical optimization problem (lexicographic
max-min fair integer allocation) plus a protocol-simulation correctness
problem (selective-repeat ARQ bookkeeping). Both are fully specified by
the disclosed model; nothing about the task depends on properties only
present in real captured network traffic (e.g. specific real-world loss
correlation structures, real header formats, or real hardware timing
jitter). Using a disclosed, seeded synthetic generator keeps the
ground truth independently reproducible and keeps every scenario
free of any real third-party data.
