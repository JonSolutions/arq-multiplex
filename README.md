# arq-multiplex-repair

## Difficulty

`/app/arqmux` has two jobs, and both are graded, which is what creates
real compositional difficulty here. The first is a genuinely
mathematical one: computing the integer window allocation across
several streams that is lexicographically max-min fair on achieved
goodput, subject to per-stream bounds and a shared credit budget. The
second is running the discrete-event selective-repeat ARQ simulation
of those streams' actual delivery under that allocation, over a
shared, lossy, reordering, delay-jittered link.

The package runs to completion on every input and returns a
plausible-looking result -- it never crashes, and there is no error
status to notice.

**The allocation defect.** The shipped allocator divides whatever
credit budget is left over (after every stream gets its `min_window`)
evenly by stream *count*, not by achieved *rate*, in a single pass with
no second look. This is locally plausible -- "give everyone an equal
share" sounds fair -- but it is not lexicographically max-min optimal
for two independent reasons: it never equalizes achieved goodput across
streams with different `attempt_failure_prob` (an equal number of
credits does not buy equal rate), and whenever a stream saturates its
own `max_window` before the budget is exhausted, the credits it could
not absorb are simply never redistributed to the streams still below
their bounds.

Getting the allocation right in general requires a real progressive
water-filling construction, and even that is easy to get subtly wrong.
During authoring, an early draft of the reference solver broke a
genuine tie between two streams with different per-credit rates by
input order rather than by which stream's next credit buys more rate --
a brute-force search over every integer allocation on small instances
caught this immediately as reaching a lexicographically *dominated*
result, not just a differently-tied one achieving the same rate vector.
See `authoring/evidence/baseline_matrix.md` for the exact case and the
fix.

**The transport defects.** Independently, the shipped simulation has
three bookkeeping defects, none of which are commented or narrated:

1. The receiver compares wire sequence numbers as plain integers
   instead of using modulus-aware circular distance, and never reduces
   its receive base modulo `link.modulus`. This works until the
   sequence space wraps around once, after which the stream stalls.
2. The sender decides whether a message is acknowledged by checking
   whether its *content* has ever appeared in an acked set, instead of
   tracking which *message index* each acknowledgement actually names.
   This is invisible unless a stream's `messages` list happens to
   repeat a string.
3. `run_transport` pairs each stream with its allocated window by
   *position* -- zipping the input stream list against the allocator's
   result in whatever internal order the allocator happened to produce
   it -- instead of looking each window up by the stream's own id. This
   is invisible unless the allocation actually gives different streams
   different windows, in an order that does not match input order.

A statistical throughput check ties the two halves of the task
together: measured per-stream delivery throughput has to be consistent
with the disclosed closed-form goodput for the stream's *returned*
allocated window, so hardcoding a plausible allocation without really
simulating it (or vice versa) is independently detectable.

This is the kind of work an applied mathematician or scientific-
computing engineer does when validating a resource-allocation algorithm
against an independent optimality certificate and a discrete-event
simulation of the system it actually governs: distinguishing a
plausible-looking heuristic from a provably optimal construction, and
checking a statistical claim from simulated event data rather than
trusting the simulation's own summary of itself. The difficulty comes
from that compositional, provably-checked correctness requirement, not
from file volume, obscure formatting, or an unstated convention.

## Reference solution

`solution/reference_allocator.py` replaces the single-pass equal
division with progressive water-filling: starting every stream at its
`min_window`, it repeatedly gives the next credit to whichever
not-yet-capped stream currently has the smallest achieved rate, using
exact rational (`fractions.Fraction`) arithmetic throughout so a real
tie between two streams' rates is never misjudged by floating-point
rounding error, and breaking a genuine tie in favor of whichever tied
stream's next credit buys the most additional rate. This was
differential-tested against a brute-force search over every integer
allocation on hundreds of small random instances (2-5 streams) with
zero mismatches, including a dedicated stress pass with streams sharing
identical `attempt_failure_prob` to force genuine ties.

`solution/reference_solver.py` makes the three transport corrections
described above: a modulus-aware circular admission test and base
advance in the receiver, index-keyed (never content-keyed)
acknowledgement tracking in the sender, and looking up each stream's
allocated window by its own id rather than pairing streams and windows
positionally.

The reference does not claim its allocator's specific tie-broken
construction is the only way to reach the optimal rate vector -- only
that it reaches a lexicographically optimal one, which is all
`instruction.md` requires -- nor does it claim these are the only
defects a solver could locate, only that this fix satisfies the full
contract.

## Verification

The verifier runs in a separate, network-isolated container and never
imports or executes the repaired package in the same process that
writes the reward file: every invocation happens in a subprocess that
has dropped privileges to an unprivileged `solver` account (uid 10001)
before touching `/app/arqmux`.

**Allocation correctness** (`tests/fairness_oracle.py`) never imports
or calls the reference allocator. It checks feasibility directly
(bounds, budget), then checks optimality via an exhaustive pairwise-
exchange condition: for every pair of streams, would moving one credit
from one to the other strictly improve the achieved lexicographic rate
vector? For this class of problem (a fixed integer budget moved between
agents with linear, increasing utility and per-agent bounds), no
beneficial single-credit exchange existing is both necessary and
sufficient for lexicographic max-min optimality -- this is a
genuinely different code path from the reference's incremental
construction, not a re-solve using the same method.

**Transport correctness** (`tests/replay_checker.py`) recomputes true
per-stream delivery order and uniqueness from the raw event log's own
`deliver_app` events (never trusting the reported `delivered` list
except as something to check against that recomputed truth), recomputes
the true maximum concurrent outstanding-unacknowledged count per stream
from real `send_data`/`recv_ack` timestamps and checks it against the
*returned* window for that stream, and checks that measured per-stream
delivery throughput is statistically consistent with the disclosed
closed-form goodput for the returned window. The tolerance
(`THROUGHPUT_REL_TOLERANCE = 0.45`) was derived empirically, not
guessed: link timing (`min_delay_s=0.40`, `max_delay_s=0.48`,
`timeout_s=1.0`, used by every shipped scenario) and the loss-
probability/window ranges the hidden suite actually uses were swept
across 72 (loss_prob, window, seed) combinations, and the reference
simulation's measured throughput stayed within about 34% of the
closed-form prediction throughout; the tolerance keeps real headroom
above that while still catching a window that is off by even a credit
or two from what was actually allocated. A channel-engagement check
also requires the event log to show real drops and duplicates whenever
the scenario's configured probabilities and attempt volume make a
fully clean run implausible, closing a fabrication path that skips the
channel model entirely.

**Hidden scenarios.** All twelve are hand-specified, fixed payloads --
none of them are drawn from a procedural random generator over stream
counts, message counts, or loss probabilities. Each carries its own
`link.seed`, which determines only the channel's stochastic loss/
duplication/delay draws for that fixed scenario, not its structure.
Nine cover baseline multi-stream cases, a scenario long enough relative
to its sequence modulus to wrap several times, a scenario with repeated
message content, and a scenario whose input stream order does not
match the allocator's internal processing order (to expose the
positional window-assignment defect). Three are specifically
engineered, because an earlier attempt at varying these nine's
parameters more loosely was checked, empirically, not to reliably force
max window saturation with genuine rate ties: `alloc-saturate-1` and
`alloc-tie-saturate-1` force a stream to cap out well before the budget
is exhausted, and `combined-stress-1` gives its three streams distinct,
unequal `max_window` bounds (3/2/1) specifically so the fair allocation
gives them three genuinely different windows, in an input order that
does not match sorted-by-rate order, so it exercises the positional
window-assignment defect and a genuine multi-way allocation difference
at once. (An earlier draft of this scenario gave all three streams the
same `max_window`, which let every stream saturate to an identical
window regardless of allocation order and made the positional defect
invisible there -- caught and fixed during authoring; see
`authoring/evidence/baseline_matrix.md`.)

**Ablation, measured through the real `tests/test.sh` entrypoint** (not
just by calling the checkers in-process):

| Variant | Result |
|---|---|
| Buggy allocator + buggy transport (shipped) | 1/15 pass, reward 0 |
| Reference allocator + buggy transport | 1/15 pass, reward 0 |
| Buggy allocator + reference transport | 11/15 pass, reward 0 (fails exactly the 4 scenarios where the fair allocation itself differs from what the buggy allocator produces: `small-2-diff-rates`, `alloc-saturate-1`, `alloc-tie-saturate-1`, `combined-stress-1`) |
| Reference allocator + reference transport | 15/15 pass, reward 1 (3 consecutive clean runs) |

Two fabrication attempts were also run through the real entrypoint: one
that delivers every message in input order with no real channel draws
(rejected by the fairness/unused-budget check and the channel-
engagement check), and a more sophisticated round-robin fabrication
that also injects fake self-reported success fields (`status`,
`all_checks_passed`, etc., all silently ignored -- neither checker
reads anything from the result besides `windows`/`streams`/`events`),
still rejected on every scenario by the channel-engagement and
throughput checks. See `authoring/evidence/cheat_redteam.md`.

Both the module interface (`arqmux.transport.run_transport`) and the
CLI (`python -m arqmux.cli`) are exercised, along with a determinism
check (identical input twice must give identical `windows` and
`delivered`) and a finite-JSON-number check. The verifier does not use
the reference solver's own output as ground truth for any instance.
