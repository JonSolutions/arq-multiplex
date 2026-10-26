"""
tests/fairness_oracle.py — independent certificate check for
lexicographic max-min fair window allocation.

This module never imports or calls solution/reference_allocator.py (or
anything under environment/app/arqmux). It re-derives, from scratch,
whether a *returned* windows dict is a feasible and optimal allocation
for the disclosed problem: given each stream's attempt_failure_prob,
min_window, max_window, and the link's total_credits, is the achieved
goodput vector g_i(w_i) = w_i * (1 - attempt_failure_prob_i) / timeout_s
lexicographically max-min fair?

Certificate structure (local-exchange optimality, not a re-solve):
  1. Feasibility: every w_i is an integer in [min_i, max_i], and
     sum(w_i) <= total_credits.
  2. Unused budget: if any credit is left unspent while some stream is
     still below its own max_window, that stream could simply absorb
     it, so the allocation is not optimal.
  3. Pairwise-exchange optimality: for every ordered pair of distinct
     streams (i, j) with w_i < max_i and w_j > min_j, move one credit
     from j to i (i.e. w_i -> w_i+1, w_j -> w_j-1) and recompute the
     full achieved rate vector. If the resulting vector is
     lexicographically greater (sorted ascending) than the vector the
     allocation actually achieves, that single exchange is a strict
     improvement and the allocation is not optimal.

For this class of problem -- a fixed integer budget moved between
agents whose utility is linear and increasing in what they hold, with
per-agent upper and lower bounds -- no beneficial single-unit exchange
existing is both necessary and sufficient for lexicographic max-min
optimality (the standard Pigou-Dalton-style transfer characterization
of leximin allocations): any two-agent transfer that raises the
lexicographic ordering can always be decomposed into single-credit
steps that each individually raise it, so checking every single-credit
pairwise exchange is exhaustive, not merely a sample of possible
improvements. This is a genuinely different code path from the
reference allocator (tests/../solution/reference_allocator.py, never
imported here): it runs no incremental construction of its own, only
checks whether the *returned* allocation admits any locally improving
move.
"""

from fractions import Fraction

# Every rate used for a comparison is computed as an exact
# fractions.Fraction, never a plain float: two allocations whose true
# achieved rates are mathematically equal can otherwise round to two
# different nearby float64 values purely from floating-point error,
# which would make this checker see a tie as a real difference (or
# miss a real improvement it rounded away). Fraction(x) for a Python
# float x captures x's exact binary64 value, so comparisons stay exact
# regardless of how small the true gap between two rates is.


def _rate(w, p, timeout_s):
    return w * (Fraction(1) - Fraction(p)) / Fraction(timeout_s)


def _vector(streams, w, timeout_s):
    return sorted(_rate(w[s["id"]], s["attempt_failure_prob"], timeout_s) for s in streams)


def _lex_greater(vec_a, vec_b):
    """True if vec_a is lexicographically strictly greater than vec_b
    (exact Fraction comparison, no tolerance needed)."""
    for a, b in zip(vec_a, vec_b):
        if a > b:
            return True
        if a < b:
            return False
    return False


def check_feasibility(streams, windows, total_credits):
    violations = []
    for s in streams:
        sid = s["id"]
        if sid not in windows:
            violations.append(f"stream {sid}: missing from returned windows")
            continue
        w = windows[sid]
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            violations.append(f"stream {sid}: window {w!r} is not a number")
            continue
        if isinstance(w, float) and not w.is_integer():
            violations.append(f"stream {sid}: window {w!r} is not an integer")
            continue
        w = int(w)
        if w < s["min_window"] or w > s["max_window"]:
            violations.append(
                f"stream {sid}: window {w} outside [{s['min_window']}, {s['max_window']}]"
            )
    if not violations:
        total = sum(int(windows[s["id"]]) for s in streams)
        if total > total_credits:
            violations.append(f"sum of windows {total} exceeds total_credits {total_credits}")
    return violations


def check_optimality(streams, windows, total_credits, timeout_s):
    """Returns a list of violation strings; empty means the allocation
    passes the certificate."""
    by_id = {s["id"]: s for s in streams}
    w = {sid: int(windows[sid]) for sid in by_id}
    violations = []

    total_used = sum(w.values())
    unused = total_credits - total_used
    if unused > 0:
        below_max = [sid for sid in by_id if w[sid] < by_id[sid]["max_window"]]
        if below_max:
            violations.append(
                f"{unused} credit(s) are unused while stream(s) {below_max} are still below "
                f"their own max_window -- the allocation is not optimal"
            )
            return violations  # a downstream exchange check is moot until this is fixed

    current_vec = _vector(streams, w, timeout_s)
    ids = list(by_id.keys())
    for i in ids:
        si = by_id[i]
        if w[i] >= si["max_window"]:
            continue
        for j in ids:
            if j == i:
                continue
            sj = by_id[j]
            if w[j] <= sj["min_window"]:
                continue
            trial = dict(w)
            trial[i] += 1
            trial[j] -= 1
            trial_vec = _vector(streams, trial, timeout_s)
            if _lex_greater(trial_vec, current_vec):
                violations.append(
                    f"moving one credit from {j} (window {w[j]} -> {w[j]-1}) to {i} (window "
                    f"{w[i]} -> {w[i]+1}) strictly improves the achieved rate vector "
                    f"({trial_vec} > {current_vec}) -- the allocation is not lexicographically "
                    f"max-min optimal"
                )
    return violations


def check_result(streams, windows, total_credits, timeout_s):
    """Runs feasibility then optimality. Returns (ok, violations)."""
    violations = check_feasibility(streams, windows, total_credits)
    if violations:
        return False, violations
    violations = check_optimality(streams, windows, total_credits, timeout_s)
    return len(violations) == 0, violations
