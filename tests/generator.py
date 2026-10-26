"""
Deterministic scenario generator for the arq-multiplex-repair verifier.

Every generated scenario carries its own PRNG seed inside the scenario
(`link.seed`), so the channel's loss/duplication/delay behavior is
fully reproducible from the payload alone.

Each stream's `attempt_failure_prob` is set to exactly
1 - (1 - loss_prob)^2, the probability that a single attempt's data
packet or its ack (each independently subject to the same effective
loss_prob for that stream) fails to get through -- consistent with the
actual channel model used to simulate the scenario, so the disclosed
closed-form goodput and the simulated delivery statistics are talking
about the same physical process.

Every scenario uses the same link timing (min_delay_s=0.40,
max_delay_s=0.48, timeout_s=1.0): round-trip transit time is kept
close to, but always safely under, the retransmission timeout so that
(a) a successful attempt is never overtaken by a spurious timeout
retransmit racing it, and (b) the disclosed closed-form throughput
model -- which implicitly assumes each attempt cycle is governed by
the timeout, not by transit time -- stays an accurate description of
what the simulation actually produces. Streams used in scenarios large
enough for the throughput check to fire keep loss_prob in [0.1, 0.35]
and allocated windows small (max_window <= 4): this combination was
swept empirically during authoring (see
authoring/evidence/validation_status.md) and kept the reference
simulation's measured throughput within ~35% of the closed-form
prediction in every case tried; outside that range (very low loss with
a large window, or very high loss) head-of-line blocking under
selective-repeat's positional send window makes the naive closed-form
model a much poorer fit, so those combinations are avoided here.

HIDDEN_SUITE contains randomly varied scenarios (stream counts, message
counts, loss probabilities, credit budgets), including:
  * at least one scenario long enough relative to its sequence-number
    modulus to wrap the wire sequence space several times (exposes the
    circular-comparison defect);
  * at least one scenario where a stream's `messages` list repeats a
    string (exposes the content-keyed ack-tracking defect);
  * at least one multi-stream scenario where the fair allocation gives
    different streams different windows, with streams listed in an
    order that does not match sorted-by-rate order (exposes the
    positional window-assignment defect).

HAND_CRAFTED contains scenarios purpose-built for two things random
generation does not reliably cover on its own (see
authoring/evidence/baseline_matrix.md):
  * `alloc-saturate-1` / `alloc-tie-saturate-1`: forces the fair
    allocation to leave one stream capped at its own max_window while
    genuine budget remains, which the shipped single-pass
    equal-division allocator drops instead of redistributing.
  * `combined-stress-1`: one scenario engineered to require all three
    transport-layer corrections together for distinct, attributable
    reasons.
"""
MIN_DELAY_S = 0.40
MAX_DELAY_S = 0.48
TIMEOUT_S = 1.0


def _afp(loss_prob):
    """attempt_failure_prob consistent with a per-attempt loss_prob
    applied independently to the data packet and its ack."""
    return 1.0 - (1.0 - loss_prob) ** 2


def _stream(sid, n_messages, loss_prob, min_window, max_window, dup_content_at=None):
    messages = [f"{sid}-payload-{j}" for j in range(n_messages)]
    if dup_content_at:
        i, j = dup_content_at
        messages[j] = messages[i]
    return {
        "id": sid,
        "messages": messages,
        "attempt_failure_prob": _afp(loss_prob),
        "min_window": min_window,
        "max_window": max_window,
        "loss_prob": loss_prob,
    }


def generate_instance(seed, streams_spec, modulus, dup_prob, total_credits,
                       timeout_s=TIMEOUT_S, min_delay_s=MIN_DELAY_S, max_delay_s=MAX_DELAY_S,
                       max_sim_time_s=20000.0):
    """streams_spec: list of dicts with keys sid, n_messages, loss_prob,
    min_window, max_window, and optionally dup_content_at=(i, j)."""
    streams = [_stream(**spec) for spec in streams_spec]
    return {
        "streams": streams,
        "link": {
            "modulus": modulus,
            "loss_prob": streams_spec[0]["loss_prob"],
            "dup_prob": dup_prob,
            "min_delay_s": min_delay_s,
            "max_delay_s": max_delay_s,
            "seed": seed,
            "total_credits": total_credits,
        },
        "timing": {
            "timeout_s": timeout_s,
            "max_sim_time_s": max_sim_time_s,
        },
    }


HIDDEN_SUITE = [
    ("small-1", generate_instance(
        seed=101, modulus=64, dup_prob=0.05, total_credits=6,
        streams_spec=[
            dict(sid="a", n_messages=260, loss_prob=0.15, min_window=1, max_window=4),
            dict(sid="b", n_messages=260, loss_prob=0.15, min_window=1, max_window=4),
        ],
    )),
    ("small-2-diff-rates", generate_instance(
        seed=202, modulus=64, dup_prob=0.08, total_credits=6,
        streams_spec=[
            dict(sid="fast", n_messages=280, loss_prob=0.12, min_window=1, max_window=4),
            dict(sid="slow", n_messages=280, loss_prob=0.32, min_window=1, max_window=4),
        ],
    )),
    ("medium-1-three-stream", generate_instance(
        seed=303, modulus=64, dup_prob=0.10, total_credits=8,
        streams_spec=[
            dict(sid="p", n_messages=260, loss_prob=0.15, min_window=1, max_window=4),
            dict(sid="q", n_messages=260, loss_prob=0.30, min_window=1, max_window=4),
            dict(sid="r", n_messages=260, loss_prob=0.12, min_window=1, max_window=2),
        ],
    )),
    # Different windows AND stream order that does not match sorted-
    # by-rate order (fast has the lowest loss / highest rate but is
    # listed last), so a positional zip between input order and an
    # allocator-internal sorted-by-rate order visibly misassigns
    # windows across streams.
    ("misordered-windows-1", generate_instance(
        seed=404, modulus=64, dup_prob=0.05, total_credits=7,
        streams_spec=[
            dict(sid="mid", n_messages=260, loss_prob=0.22, min_window=1, max_window=4),
            dict(sid="slow", n_messages=260, loss_prob=0.32, min_window=1, max_window=4),
            dict(sid="fast", n_messages=260, loss_prob=0.10, min_window=1, max_window=2),
        ],
    )),
    ("dup-content-1", generate_instance(
        seed=505, modulus=64, dup_prob=0.08, total_credits=5,
        streams_spec=[
            dict(sid="x", n_messages=220, loss_prob=0.18, min_window=1, max_window=3,
                 dup_content_at=(2, 11)),
            dict(sid="y", n_messages=220, loss_prob=0.18, min_window=1, max_window=3,
                 dup_content_at=(5, 17)),
        ],
    )),
    ("wraparound-1", generate_instance(
        seed=606, modulus=8, dup_prob=0.05, total_credits=1,
        streams_spec=[
            dict(sid="only", n_messages=180, loss_prob=0.15, min_window=1, max_window=1),
        ],
        max_sim_time_s=40000.0,
    )),
    ("wraparound-2-dup", generate_instance(
        seed=707, modulus=8, dup_prob=0.10, total_credits=2,
        streams_spec=[
            dict(sid="w1", n_messages=150, loss_prob=0.18, min_window=1, max_window=1,
                 dup_content_at=(4, 20)),
            dict(sid="w2", n_messages=150, loss_prob=0.18, min_window=1, max_window=1),
        ],
        max_sim_time_s=40000.0,
    )),
    ("wide-1", generate_instance(
        seed=808, modulus=64, dup_prob=0.06, total_credits=10,
        streams_spec=[
            dict(sid=f"s{i}", n_messages=150, loss_prob=0.10 + 0.04 * i, min_window=1, max_window=4)
            for i in range(5)
        ],
    )),
    ("lossy-1", generate_instance(
        seed=909, modulus=64, dup_prob=0.15, total_credits=6,
        streams_spec=[
            dict(sid="a", n_messages=260, loss_prob=0.30, min_window=1, max_window=4),
            dict(sid="b", n_messages=260, loss_prob=0.30, min_window=1, max_window=4),
        ],
    )),
]


def _hand_crafted():
    # A tight, low-max stream ("capped") sits alongside two streams
    # with plenty of headroom. The correct allocation gives "capped"
    # its max quickly and puts every remaining credit toward
    # equalizing "harsh" and "light" -- the shipped single-pass
    # equal-division allocator instead gives "capped" more than it can
    # absorb and never revisits the wasted remainder, leaving credit
    # unused. See authoring/evidence/baseline_matrix.md.
    alloc_saturate_1 = generate_instance(
        seed=9001, modulus=64, dup_prob=0.05, total_credits=8,
        streams_spec=[
            dict(sid="harsh", n_messages=260, loss_prob=0.32, min_window=1, max_window=4),
            dict(sid="light", n_messages=260, loss_prob=0.12, min_window=1, max_window=4),
            dict(sid="capped", n_messages=150, loss_prob=0.12, min_window=1, max_window=2),
        ],
    )

    # Three streams with identical attempt_failure_prob (a genuine
    # rate tie at every step) where one saturates its max_window well
    # before the credit budget runs out -- a correct allocator must
    # notice the tie *and* redistribute what the saturated stream
    # cannot absorb to the other two, still-tied, streams.
    alloc_tie_saturate_1 = generate_instance(
        seed=9002, modulus=64, dup_prob=0.05, total_credits=7,
        streams_spec=[
            dict(sid="tie-a", n_messages=150, loss_prob=0.25, min_window=0, max_window=2),
            dict(sid="tie-b", n_messages=260, loss_prob=0.25, min_window=0, max_window=4),
            dict(sid="tie-c", n_messages=260, loss_prob=0.25, min_window=0, max_window=4),
        ],
    )

    # Three streams share a link whose sequence modulus (16) is small
    # enough that alpha's and beta's message counts wrap the wire
    # sequence space multiple times, a tight max_window makes any
    # duplicate-ack over-release or wrong-window assignment immediately
    # visible, and beta repeats content so a content-keyed ack bug
    # corrupts its delivery. The three max_window bounds are
    # deliberately unequal (3 / 2 / 1) so the fair allocation gives all
    # three streams genuinely different windows -- an earlier draft of
    # this scenario gave every stream the same max_window, which let
    # every stream saturate to an identical window regardless of
    # allocation order and made the positional window-assignment defect
    # invisible here; see authoring/evidence/baseline_matrix.md. The
    # streams are also listed in an input order (alpha, gamma, beta)
    # that does not match sorted-by-rate order (beta, alpha, gamma),
    # so a positional pairing between input order and an
    # allocator-internal sorted order visibly misassigns windows.
    combined_stress_1 = generate_instance(
        seed=9003, modulus=16, dup_prob=0.10, total_credits=6,
        streams_spec=[
            dict(sid="alpha", n_messages=100, loss_prob=0.12, min_window=1, max_window=3),
            dict(sid="gamma", n_messages=100, loss_prob=0.10, min_window=1, max_window=2),
            dict(sid="beta", n_messages=100, loss_prob=0.30, min_window=1, max_window=1,
                 dup_content_at=(3, 60)),
        ],
        max_sim_time_s=40000.0,
    )

    return [
        ("alloc-saturate-1", alloc_saturate_1),
        ("alloc-tie-saturate-1", alloc_tie_saturate_1),
        ("combined-stress-1", combined_stress_1),
    ]


HAND_CRAFTED = _hand_crafted()


def hidden_instances():
    for name, instance in HIDDEN_SUITE:
        yield name, instance
    for name, instance in HAND_CRAFTED:
        yield name, instance
