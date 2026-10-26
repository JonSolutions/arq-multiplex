"""Reference (correct) implementation of arqmux.allocator.

Computes an integer window allocation that is lexicographically
max-min fair on the achieved goodput vector

    g_i(w_i) = w_i * (1 - attempt_failure_prob_i) / timeout_s

subject to each stream's [min_window, max_window] bounds and the
link's total_credits budget.

Algorithm: every stream starts at its min_window. Remaining budget is
then handed out one credit at a time, always to whichever not-yet-
capped stream currently has the *smallest* achieved rate. When two or
more not-yet-capped streams are exactly tied at that current minimum
and there is not enough remaining budget to raise all of them, the
credit goes to whichever tied stream has the *largest* per-credit rate
(1 - attempt_failure_prob) / timeout_s: giving the scarce credit to
that stream, rather than to another one tied at the same current rate,
strictly lexicographically dominates the alternative, because the
streams left un-bumped stay tied at exactly the same (still-minimal)
rate regardless of which tied stream absorbs the credit, so only the
resulting second-lowest value is actually being decided, and it is
maximized by spending the credit where it buys the most rate. (A
tie-break that instead picked arbitrarily among rate-tied candidates,
e.g. by input order, is a subtly different and generally *wrong*
answer whenever the tied streams have different per-credit rates --
verified against a small-instance brute-force search over every
integer allocation during authoring; see
authoring/evidence/baseline_matrix.md.) Any allocation that reaches the
same final achieved rate vector as this construction is equally
acceptable per instruction.md. This is the standard progressive
water-filling construction for max-min fairness with heterogeneous
per-credit rates and per-stream ceilings: at every step it raises the
current global minimum by the smallest possible increment, which is
exactly the definition of lexicographic max-min optimality applied one
credit at a time. A stream that reaches its max_window is frozen out
of further consideration; the credits it can no longer absorb keep
being offered to whichever other not-yet-capped stream is currently
lowest, unlike the single-pass equal-division allocator this replaces.

solution/solve.sh copies this file over
environment/app/arqmux/allocator.py.
"""
import heapq
from fractions import Fraction

# All rate comparisons inside the allocator are done in exact rational
# arithmetic (fractions.Fraction), never plain floats. Two streams
# whose exact achieved rates are mathematically equal (e.g. 3 * 0.64
# and 1 * 1.92 above) can round to two different nearby float64 values
# purely from accumulated floating-point error, which would silently
# misorder a genuine tie in the heap and produce a wrong allocation.
# Fraction(x) for a Python float x captures x's exact binary64 value,
# so building per_credit and rate as Fractions of those exact values
# keeps every tie comparison exact instead of float-noisy.


def _per_credit(stream, timeout_s):
    return (Fraction(1) - Fraction(stream["attempt_failure_prob"])) / Fraction(timeout_s)


def allocate_windows(streams, total_credits, timeout_s):
    by_id = {s["id"]: s for s in streams}
    windows = {sid: int(by_id[sid]["min_window"]) for sid in by_id}
    remaining = int(total_credits) - sum(windows.values())
    per_credit = {sid: _per_credit(by_id[sid], timeout_s) for sid in by_id}

    # Min-heap of (current_rate, -per_credit_rate, insertion_order,
    # stream_id) for every stream still below its own max_window.
    # Ordering by current_rate first always raises the true bottleneck
    # next; ordering by -per_credit_rate breaks an exact rate tie in
    # favor of whichever tied stream's next credit buys the most rate
    # (see module docstring). insertion_order only makes the heap
    # total-ordered when both of those are also tied; it does not
    # otherwise influence which allocation is chosen.
    heap = []
    counter = 0
    for sid, s in by_id.items():
        if windows[sid] < s["max_window"]:
            rate = windows[sid] * per_credit[sid]
            heapq.heappush(heap, (rate, -per_credit[sid], counter, sid))
            counter += 1

    while remaining > 0 and heap:
        rate, _, _, sid = heapq.heappop(heap)
        s = by_id[sid]
        windows[sid] += 1
        remaining -= 1
        if windows[sid] < s["max_window"]:
            new_rate = windows[sid] * per_credit[sid]
            heapq.heappush(heap, (new_rate, -per_credit[sid], counter, sid))
            counter += 1
        # else: this stream is now capped and is not pushed back --
        # its bottleneck (if any) is now entirely due to max_window,
        # not budget, and every remaining credit keeps going to
        # whichever other stream is currently lowest.

    return windows
