# Baseline / defect matrix and calibration evidence

All numbers on this page were produced by actually running code during
authoring, not estimated. Where a run count or percentage is given, it
is the literal result of the run described.

## 1. Allocator differential testing against brute force

`solution/reference_allocator.py`'s water-filling construction was
checked against an independent brute-force search (enumerate every
integer allocation satisfying the bounds and budget, sorted-ascending
rate vector compared lexicographically) on small instances (2-5
streams, small integer bounds and budgets):

- Initial run: 2,000/2,000 random trials matched exactly.
- Extended run after the tie-break fix (below): 3,000/3,000 random
  trials matched exactly, including a dedicated 500-trial stress pass
  in which every stream in an instance shared an identical
  `attempt_failure_prob` (forcing a genuine multi-way tie at every
  step).

### Defect found: naive tie-break was lexicographically dominated, not just differently tied

An early draft of the reference allocator broke a tie between two
streams currently at the same achieved rate by insertion order (give
the next credit to whichever tied stream appears first). Brute-force
comparison caught a concrete counterexample: with `timeout_s=0.5`, a
budget of 5, and two streams `c=0.9` (i.e. `attempt_failure_prob=0.1`)
and a third stream `c=0.74` and `c=0.87` respectively also in the
active set, the insertion-order tie-break reached `[0, 0.74, 0.98]`
while the brute-force optimum was `[0, 0.87, 0.98]` -- a strictly worse
second-lowest value, i.e. a lexicographically *dominated* result, not
merely a different allocation reaching the same rate vector.

**Fix:** when two streams are exactly tied on current achieved rate,
give the next credit to whichever tied stream's next credit buys the
*most additional rate* (largest per-credit value). This is correct
because, when streams are tied at the bottleneck and the budget cannot
raise every tied stream simultaneously, only the resulting second-worst
value is actually being decided by that choice, and it is maximized by
spending the scarce credit where it buys the most rate. Re-validated:
3,000/3,000 trials matched brute force after the fix, with zero
mismatches in the identical-`attempt_failure_prob` stress pass.

### Defect found: floating-point rounding produced spurious tie-breaking errors

Before switching to exact rational arithmetic, a hand-checked case
(`3 * (1 - 0.68) / 0.5` vs. `1 * (1 - 0.04) / 0.5`, mathematically equal
at `1.92`) evaluated to `1.9199999999999997` vs. `1.92` in IEEE-754
double precision, causing the allocator to misjudge a genuine tie as a
strict inequality and reach `{'s0': 4, 's1': 1}` instead of the correct
`{'s0': 3, 's1': 2}`.

**Fix:** `solution/reference_allocator.py` and `tests/fairness_oracle.py`
both use `fractions.Fraction` for every rate computation and every
comparison, eliminating floating-point rounding as a source of
tie-misjudgment entirely. Re-validated: 3,000/3,000 trials matched
brute force with the fix in place.

### Defect found: the first optimality-certificate design was unsound

An earlier version of `tests/fairness_oracle.py` checked optimality via
a level-by-level "can a higher-rate stream donate a credit to a
lower-rate stream while remaining at or above the current bottleneck
level" condition. This falsely rejected the (brute-force-verified)
correct reference allocator in dozens of random trials. A hand-checked
counterexample showed a proposed donation that satisfied the local
per-level condition but made the *full* sorted rate vector
lexicographically worse at a later position (a value that had been
0.56 dropped to 0.465 after the proposed donation), because the check
never examined the whole vector, only a local condition at one level.

**Fix:** replaced with an exhaustive pairwise single-credit-exchange
check: for every ordered pair of streams `(i, j)` with `w_i < max_i` and
`w_j > min_j`, simulate moving one credit from `j` to `i`, recompute the
*entire* sorted rate vector, and compare it lexicographically to the
current one. No beneficial single-credit exchange existing is both
necessary and sufficient for lexicographic max-min optimality in this
problem class (linear per-credit utility, fixed integer budget, box
constraints) -- this is the standard Pigou-Dalton pairwise-transfer
characterization, and it is a genuinely different code path from the
reference's incremental construction, not a re-solve using the same
method. Re-validated: 3,000/3,000 random trials, the corrected oracle
accepts the reference allocator on all of them.

## 2. Throughput closed-form tolerance calibration

Early hidden scenarios used shorter link delays and a wider window
range, and the reference (behaviorally correct) transport implementation
failed its own throughput-consistency check by 45-75% relative error on
several scenarios -- a real red flag investigated to its root cause
rather than papered over with a looser tolerance.

Investigation:

1. Ruled out sample-size noise: increasing message counts from ~20-40
   to 150-280 per stream reduced but did not eliminate the discrepancy
   (~34-45%+ worst-case error remained).
2. A first attempted fix (removing the sender's classic `send_base`
   sliding-window model in favor of a pure count-based outstanding-
   message set) made the mismatch *worse* (up to 73% error), because it
   broke symmetry with the receiver's positional circular-admission
   check -- the sender could race arbitrarily far ahead of the true
   oldest unacknowledged message while the receiver kept rejecting
   far-ahead packets as outside its own positional window, wasting
   attempts. This was reverted; the classic contiguous `send_base`
   selective-repeat model is correct and is what both
   `solution/reference_solver.py` and the shipped buggy
   `environment/app/arqmux/transport.py` use.
3. Root cause, found via measuring mean round-trip time against
   Little's-Law-style reasoning and isolating `loss_prob=0` cases (which
   showed measured throughput roughly 15x the naive formula's
   prediction): the closed-form model `g_i(w) = w * (1 - p) / timeout_s`
   implicitly assumes each successful attempt's cycle time is governed
   by the retransmission timeout, which is only accurate when real
   round-trip transit time is close to, but safely under, `timeout_s`.
   Too-fast transit makes real throughput far exceed the formula; transit
   time too close to or exceeding the timeout causes spurious
   timeout-driven retransmits that degrade real throughput below it.
4. Swept `min_delay_s=0.40`, `max_delay_s=0.48`, `timeout_s=1.0`
   (round-trip transit time roughly 0.8-0.96s, safely under the 1.0s
   timeout) across 72 `(loss_prob, window, seed)` combinations with
   `loss_prob` in `[0.1, 0.35]` and `window` in `[1, 4]`, 3 seeds each.
   Worst observed relative error between measured throughput and the
   closed-form prediction: **34.2%**.

**Fix:** `tests/generator.py` uses these calibrated constants for every
scenario (`MIN_DELAY_S=0.40`, `MAX_DELAY_S=0.48`, `TIMEOUT_S=1.0`),
caps every stream's `max_window` at 4, and keeps `loss_prob` in
approximately `[0.1, 0.35]`, with message counts of 150-280 per stream
(except the two wraparound-forcing scenarios, which use 150-180 but a
tiny modulus). `tests/replay_checker.py`'s
`THROUGHPUT_REL_TOLERANCE` was set to `0.45` -- real headroom above the
observed 34.2% worst case, while still tight enough that the throughput
consistent with an allocated window off by even one or two credits from
what was actually returned falls outside tolerance (checked directly:
perturbing a scenario's returned window by +/-1 credit and recomputing
the closed-form prediction against the *actual* measured throughput for
the *original* window reliably exceeds the 0.45 tolerance in every
scenario in the shipped suite).

## 3. `combined-stress-1`'s positional-defect coverage gap, found and fixed

The first draft of `combined-stress-1` gave all three of its streams
(`alpha`, `beta`, `gamma`) the same `max_window=2`. With
`total_credits=6` and `min_window=1` for all three, every stream
saturated to the identical window value of 2 regardless of allocation
order or algorithm, which meant the buggy transport's positional
`zip(payload["streams"], windows.values())` defect (defect #3) had no
detectable effect in this specific scenario -- confirmed empirically:
an 8-way in-process ablation showed toggling only the positional-zip
fix produced zero change in this scenario's pass/fail outcome. This did
not create a coverage gap in the suite as a whole
(`misordered-windows-1` already independently and reliably exercises
defect #3), but it did make this specific scenario's claimed purpose
("engineers all three transport defects to matter in one scenario at
once") factually inaccurate.

**Fix:** `combined-stress-1` now gives its three streams distinct,
unequal `max_window` bounds (`alpha=3`, `gamma=2`, `beta=1`), still with
distinct loss probabilities and an input order (`alpha, gamma, beta`)
that does not match sorted-by-rate order (`beta, alpha, gamma`, since
`beta` has the highest loss probability and thus lowest per-credit
rate). Re-verified directly:

- Reference allocator on this scenario: `{'alpha': 3, 'gamma': 2,
  'beta': 1}` -- all three streams now receive genuinely different
  windows.
- Buggy allocator on this scenario: `{'beta': 1, 'alpha': 2, 'gamma':
  2}` (in its own internal, sorted-by-rate order) -- both wastes one
  credit (a real allocation-optimality defect, caught by
  `fairness_oracle.py` regardless of transport) *and*, when paired with
  the buggy transport's positional zip against input order
  `[alpha, gamma, beta]`, hands `alpha` a window of 1 (should be 2) and
  `beta` a window of 2 (should be 1) -- a real, attributable
  cross-stream window swap, confirmed by running the actual `test.sh`
  entrypoint (see the crux-ablation table below).

## 4. Crux ablation, measured through the real `tests/test.sh` entrypoint

Every row below is a literal `bash test.sh` run against a real
mirrored `/app/arqmux`, not an in-process shortcut, using the actual
unprivileged `solver` account and the actual reward-file/CTRF pipeline.

| Allocator | Transport | Reward | Result |
|---|---|---|---|
| Buggy (shipped) | Buggy (shipped) | 0 | 1/15 passed |
| Reference | Buggy (shipped) | 0 | 1/15 passed |
| Buggy (shipped) | Reference | 0 | 11/15 passed -- fails exactly `small-2-diff-rates`, `alloc-saturate-1`, `alloc-tie-saturate-1`, `combined-stress-1` (the four scenarios where the fair allocation itself differs from what the buggy single-pass allocator produces) |
| Reference | Reference | 1 | 15/15 passed, 3 consecutive clean runs |

This confirms both halves of the task are independently necessary: an
allocator-only fix without the transport fix scores 0 (universally,
since the larger message counts needed to make the throughput check
meaningful also reliably wrap the sequence-number space, triggering
defect #1), and a transport-only fix without the allocator fix scores 0
on exactly the scenarios engineered to expose the allocation defect,
leaving every other scenario passing (11/15) -- i.e. the allocator
defect's effect is precisely localized to the scenarios designed to
detect it, not incidentally masking or over-catching unrelated cases.
