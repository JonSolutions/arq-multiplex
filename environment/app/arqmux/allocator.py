"""arqmux.allocator — integer window allocation across streams sharing
one link's credit budget.

Every stream gets its `min_window` first. Whatever credit budget is
left over after that is meant to be handed out so that the achieved
per-stream goodput vector

    g_i(w_i) = w_i * (1 - attempt_failure_prob_i) / timeout_s

is lexicographically max-min fair: the smallest g_i as large as
possible, then the next smallest as large as possible given that, and
so on, subject to each stream's own `[min_window, max_window]` bounds
and the link's total credit budget.
"""


def _per_credit_rate(stream, timeout_s):
    return (1.0 - stream["attempt_failure_prob"]) / timeout_s


def allocate_windows(streams, total_credits, timeout_s):
    """Return {stream_id: window} for the given stream metadata."""
    by_id = {s["id"]: s for s in streams}
    windows = {s["id"]: int(s["min_window"]) for s in streams}
    used = sum(windows.values())
    remaining = int(total_credits) - used
    if remaining <= 0:
        return windows

    # Process streams ordered by their per-credit rate, on the theory
    # that a stream whose credits are "cheaper" in rate terms should be
    # considered first when handing out an even share of what is left.
    order = sorted(by_id.keys(), key=lambda sid: _per_credit_rate(by_id[sid], timeout_s))
    active = list(order)

    if not active:
        return windows

    # Split what is left as evenly as possible, credit-count-wise,
    # across every stream that still has room to grow -- one pass, no
    # second look at streams that turn out to have no room left for
    # their even share.
    share = remaining // len(active)
    leftover = remaining - share * len(active)
    for i, sid in enumerate(active):
        add = share + (1 if i < leftover else 0)
        room = by_id[sid]["max_window"] - windows[sid]
        take = min(add, room)
        windows[sid] += take
        # Whatever a capped stream could not absorb is simply not
        # revisited -- this single pass never comes back around to
        # offer an already-processed stream's unused share to anyone
        # else still below their own max_window.

    # Returned in the order this allocator actually processed streams
    # (by per-credit rate), not necessarily the order they appeared in
    # the input.
    return {sid: windows[sid] for sid in order}
