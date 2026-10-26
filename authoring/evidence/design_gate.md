# Design gate: originality, realism, and identifiability

This task replaces a rejected sibling, `arq-multiplex-repair`, which
was rejected for being a textbook networking bug-fix with no real
mathematical content, and for planting the defects as commented
`# DEFECT:` lines that leaked the answer directly in the shipped
source. This document records why `arq-multiplex-repair` is a
different, originally-scoped task, not a reskin of that one.

## X + Y + Z crux statement

The agent must realize (X) that a plausible-looking single-pass equal
division of leftover credit budget is not lexicographically max-min
optimal whenever streams have different per-credit rates or a stream
saturates its own bound before the budget is exhausted, apply (Y) a
real constrained water-filling / progressive-allocation construction
(or any other method that reaches the same optimal rate vector) to fix
the allocation, while preserving (Z) three independent, undocumented,
uncommented bookkeeping invariants in the discrete-event ARQ simulation
that consumes that allocation (circular sequence comparison across
wraparound, index-keyed rather than content-keyed acknowledgement, and
per-stream window binding that cannot leak across streams) -- with a
statistical throughput check that ties correctness of the allocation to
correctness of the simulation, so neither half can be faked
independently of the other.

## Swap test against the rejected sibling and other tasks in this batch

`arq-multiplex-repair`'s core problem was purely protocol bookkeeping:
fix three ARQ defects, no optimization problem, no disclosed
closed-form model, no independent optimality certificate. Changing only
nouns/constants could not turn that task into this one, because this
task's primary graded crux -- lexicographically max-min fair integer
resource allocation under bounds and a shared budget, checked by an
independent pairwise-exchange optimality certificate -- has no
counterpart there at all. Conversely, stripping the allocation problem
out of this task and leaving only the transport defects would reduce it
back to exactly the rejected sibling's shape, which is why the
allocation half is graded as the primary, not incidental, crux (see
`task.toml`'s `domain`/`field`/`subfield`, set to applied mathematics /
constrained resource allocation, not network-protocol modeling).

Compared to `budget-pacing-repair` (a sibling task in the same batch,
used only for tone/isolation-pattern reference, not copied for its
core problem): that task's crux is a different optimization structure
entirely (pacing a budget over time against a different objective) with
no discrete-event network simulation layer and no ARQ bookkeeping at
all. The two tasks do not share a reasoning crux, a verifier strategy,
or a failure mode.

## Real professional relevance

Computing a max-min fair allocation of a shared, bounded resource across
several competing demands with heterogeneous per-unit value, subject to
per-demand bounds and a total budget, is a standard applied-mathematics
/ operations-research problem (network bandwidth allocation, fair
queuing, congestion control credit schemes, and general max-min fair
resource-sharing problems all take this shape). Validating a proposed
allocation algorithm against an independent optimality certificate,
and validating a discrete-event simulation's aggregate statistical
behavior against a disclosed closed-form model rather than trusting the
simulation's own self-reported summary, is exactly the kind of
validation work a scientific-computing engineer or applied
mathematician does when checking a new algorithm before deploying it.

## Plausible wrong solutions considered

1. **Equal division by count (the shipped defect).** Locally plausible
   ("give everyone a fair share"), fails to equalize rate across
   streams with different failure probabilities and never redistributes
   credit a saturated stream cannot absorb. Caught by
   `tests/fairness_oracle.py`'s pairwise-exchange check (see
   `authoring/evidence/baseline_matrix.md`).
2. **Equal division by target rate without saturation handling.** A
   more sophisticated single-pass attempt that computes how many
   credits each stream needs to reach a common target rate, but still
   does one pass with no second look at streams that hit `max_window`.
   This still fails to redistribute a capped stream's unabsorbed share
   and is caught by the same unused-budget check.
3. **Greedy round-robin by highest current rate instead of lowest.**
   Optimizes the wrong direction for max-min fairness (raises whoever
   is already best off) and is caught immediately by the pairwise-
   exchange check on any instance with unequal rates.
4. **Fixing only the transport bugs, leaving the allocator's equal
   division in place.** Passes every transport-focused check but fails
   `fairness_oracle.py`'s optimality check on `small-2-diff-rates`,
   `alloc-saturate-1`, `alloc-tie-saturate-1`, and `combined-stress-1`
   -- confirmed by direct measurement, see
   `authoring/evidence/baseline_matrix.md`.
5. **Fixing only the allocator, leaving the transport bugs in place.**
   Passes the allocation-only checks but fails every scenario large
   enough to exercise sequence-number wraparound, duplicate content, or
   a genuine per-stream window difference -- confirmed by direct
   measurement (1/15 pass, reward 0).

## Discovery vs. hidden contract

The solver must discover *which* construction reaches a lexicographically
optimal rate vector (no algorithm is named in `instruction.md`) and must
discover *where* the three transport bookkeeping defects are (none are
commented or named). The solver must NOT have to guess: the exact
goodput formula, the exact clock/tie-break semantics of what counts as
"lexicographically max-min fair" (stated as an outcome, including the
explicit tie-breaking clarification that only the achieved rate vector
is graded, not which specific integer allocation reaches it), the exact
output schema and all eight event `type` values, the exact meaning of
"one stream's credit bookkeeping must never leak into another's," or
any acceptance threshold (the throughput tolerance is a verifier
implementation detail, not something the solver needs to know the exact
number of -- the contract only requires that measured throughput be
consistent with the disclosed closed-form model for whatever window is
actually returned).

## Two fairness questions

1. Can a competent solver satisfy every sentence in `instruction.md` and
   still receive reward 0 because of an unstated convention? **No** --
   every graded assertion in `tests/fairness_oracle.py` and
   `tests/replay_checker.py` traces to a specific sentence in
   `instruction.md` (see the assertion-to-instruction mapping embedded
   in `authoring/evidence/release_checklist.md`), and the closed-form
   formula, output schema, event vocabulary, and fairness definition are
   all stated exactly.
2. Can a solver receive reward 1 without solving the substantive
   scientific problem? **No** -- both cheat attempts in
   `authoring/evidence/cheat_redteam.md` were rejected for the intended
   substantive reason (unused budget / fairness violation, and
   statistical throughput inconsistency), not an incidental crash or
   timeout, and the crux ablation in
   `authoring/evidence/baseline_matrix.md` shows that fixing only one of
   the two halves of the task is insufficient in either direction.
