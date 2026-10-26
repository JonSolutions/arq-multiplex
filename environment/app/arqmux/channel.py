"""arqmux.channel — deterministic per-attempt channel outcome model.

Every simulated wire event (one transmission attempt of a data packet,
or the acknowledgement that may follow it) draws its outcome from a
fresh PRNG keyed by (link seed, stream id, attempt number, kind). No
two attempts ever share a draw, and a stream's attempts never consume
or perturb any other stream's draws.
"""
import random


def _rng(seed, stream_id, attempt_no, kind):
    return random.Random(f"{seed}|{stream_id}|{attempt_no}|{kind}")


def _draw(seed, stream_id, attempt_no, kind, link):
    rng = _rng(seed, stream_id, attempt_no, kind)
    lost = rng.random() < link["loss_prob"]
    duplicated = (not lost) and rng.random() < link["dup_prob"]
    delay = rng.uniform(link["min_delay_s"], link["max_delay_s"])
    dup_delay = rng.uniform(link["min_delay_s"], link["max_delay_s"]) if duplicated else None
    return {"lost": lost, "duplicated": duplicated, "delay": delay, "dup_delay": dup_delay}


def data_outcome(seed, stream_id, attempt_no, link):
    return _draw(seed, stream_id, attempt_no, "data", link)


def ack_outcome(seed, stream_id, attempt_no, link):
    return _draw(seed, stream_id, attempt_no, "ack", link)
