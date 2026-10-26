# Defensive cheat red-team

Both attacks below were run through the literal `tests/test.sh`
entrypoint (real reward-file semantics, real unprivileged `solver`
subprocess, real CTRF report), against the current (post-fix) verifier
and the corrected `combined-stress-1` scenario, not simulated or
predicted.

## Attack 1: trivial in-order fabrication, no channel model at all

A fake `arqmux.transport.run_transport` that ignores the channel model
entirely: assigns every stream its `min_window`, "delivers" every
message in input order with no simulated attempts, drops, duplicates,
or acknowledgements, and returns an empty `events` list.

**Expected rejection mechanism:** the fairness/unused-budget check
(any scenario where `min_window` sums to less than `total_credits` for
a non-saturated stream is immediately flagged as non-optimal) and/or
the channel-engagement check in `tests/replay_checker.py` (an empty
event log cannot show any of the drops/duplicates/retransmits the
scenario's configured probabilities and attempt volume make
statistically implausible to avoid entirely).

**Actual result:** reward `0`. 14 of 15 tests failed. Inspecting the
failure log confirms rejection came from the delivery-correctness and
window-ceiling checks (an empty event log means no `deliver_app`
events exist at all, so recomputed true delivered order is empty while
the reported `delivered` list is not -- a direct, intended semantic
mismatch), not from a crash, exception, or timeout.

## Attack 2: sophisticated round-robin fabrication with fake self-reported success fields

A fake `run_transport` that fabricates a complete, internally-consistent-
looking event log (in order `send_data` -> `recv_data` -> `deliver_app`
-> `send_ack` -> `recv_ack` for every message, with no losses or
duplicates ever occurring, spaced out with plausible-looking
timestamps) and also injects extra top-level keys (`"status": "ok"`,
`"all_checks_passed": True`, `"verified": True`) intended to test
whether either checker module reads and trusts any self-reported
success signal instead of recomputing truth itself.

**Expected rejection mechanism:** the statistical throughput-
consistency check in `tests/replay_checker.py` -- a fabricated
zero-loss, zero-jitter delivery schedule cannot match the closed-form
goodput implied by the scenario's actual (non-zero) `attempt_failure_prob`
and the returned window, because the fabricated throughput is far
higher than any real simulation of that channel could sustain.

**Actual result:** reward `0`. 14 of 15 tests failed. The failure log's
first assertion reads:

```
small-1: result violates the contract: ['a: measured delivery
throughput 2.8571 msgs/s over 260 deliveries is inconsistent with the
closed-form rate 0.7225 msgs/s implied by its returned window (1) and
disclosed attempt_failure_prob (0.2775...) -- tolerance was 0.3251
msgs/s', ...]
```

This confirms two things directly: (a) rejection came from the
intended statistical throughput check, not an incidental crash, and (b)
neither `tests/fairness_oracle.py` nor `tests/replay_checker.py` reads
or is influenced by the injected `status`/`all_checks_passed`/`verified`
fields at all -- both checkers only ever look at `windows`, `streams`,
and `events`, confirmed by direct code inspection of both modules (no
reference to any key outside that set anywhere in either file).

## Trust-boundary note

Both attacks were also checked to fail *for the intended reason* rather
than an incidental one: in neither case did the run time out, crash
with an unhandled exception, or get rejected only because of an
unrelated schema error that happened to fire first. The `small-1`
scenario is the first parametrized case pytest reports on, and in both
attacks the first-reported violation is the semantically intended one
(delivery-correctness/channel-engagement for attack 1, throughput
consistency for attack 2).

## Not attempted

Reward-file / CTRF manipulation from within the agent-controlled code
was not separately red-teamed as a distinct attack, because the
isolation design makes it structurally unreachable: `/logs/verifier` is
locked to `700 root:root` before any agent-authored code ever runs (see
`tests/test.sh`), and every invocation of `/app/arqmux` happens in a
subprocess that has dropped privileges to the unprivileged `solver`
account (uid 10001) before importing or executing anything under
`/app/arqmux` (see `tests/_agent_runner.py` and
`tests/test_hidden.py`). This isolation pattern itself was not
re-derived from scratch for this task; it is reused, on its own merits,
from the sibling task `arq-multiplex-repair`'s infrastructure, which
this task's author judged appropriate for the same attack surface
(agent-controlled Python code running as a subprocess of a pytest-based
verifier) rather than copied without justification.
