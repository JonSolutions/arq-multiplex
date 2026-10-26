"""Reference (correct) implementation of arqmux.transport.

Mirrors the structure of environment/app/arqmux/transport.py, with the
three corrections needed to satisfy instruction.md's contract:

  1. _Receiver.on_arrival uses a modulus-aware circular comparison
     ((seq - recv_base) % modulus < window) to decide whether an
     arriving packet is within the current receive window, and
     advances recv_base with a modulus wrap, so delivery keeps working
     correctly after the wire sequence-number space wraps around, not
     just before the first wrap.

  2. _Sender tracks specifically which message *index* each
     acknowledgement names (never message content), and only advances
     its send window past a message once that particular message's own
     acknowledgement has been processed for the first time. Two
     messages in the same stream that happen to carry identical
     content no longer corrupt each other's credit/delivery state.

  3. run_transport looks each stream's allocated window up by its own
     id (windows[sid]) when constructing that stream's sender/receiver
     state, instead of pairing streams positionally with the
     allocator's result in whatever internal order the allocator
     happened to produce it.

It also uses solution/reference_allocator.py's lexicographically
max-min fair allocate_windows in place of the shipped single-pass
equal-division allocator.

solution/solve.sh copies this file over
environment/app/arqmux/transport.py, and reference_allocator.py over
environment/app/arqmux/allocator.py, as the gold fix that must score
reward 1 against the hidden verifier suite.
"""
import heapq
import itertools

from arqmux import channel
from arqmux.allocator import allocate_windows


class InstanceError(ValueError):
    """Raised when an input payload fails structural validation."""


def _validate(payload):
    for key in ("streams", "link", "timing"):
        if key not in payload:
            raise InstanceError(f"payload missing '{key}'")
    if not payload["streams"]:
        raise InstanceError("payload must contain at least one stream")
    ids = [s["id"] for s in payload["streams"]]
    if len(set(ids)) != len(ids):
        raise InstanceError("stream ids must be unique")
    for s in payload["streams"]:
        for key in ("id", "messages", "attempt_failure_prob", "min_window", "max_window"):
            if key not in s:
                raise InstanceError(f"each stream needs '{key}'")
    link = payload["link"]
    for key in ("modulus", "loss_prob", "dup_prob", "min_delay_s", "max_delay_s", "seed", "total_credits"):
        if key not in link:
            raise InstanceError(f"link missing '{key}'")
    timing = payload["timing"]
    if "timeout_s" not in timing:
        raise InstanceError("timing missing 'timeout_s'")


class _Receiver:
    """Reassembles one stream's in-order, exactly-once delivery from
    out-of-order, lossy, duplicated wire arrivals."""

    def __init__(self, modulus, window):
        self.modulus = modulus
        self.window = window
        self.recv_base = 0
        self.buffer = {}

    def on_arrival(self, seq, msg_index, content):
        # Circular distance from the current receive base: correct
        # under wraparound because it is taken modulo `modulus`
        # instead of compared as raw integers.
        distance = (seq - self.recv_base) % self.modulus
        if distance < self.window:
            self.buffer[seq] = (msg_index, content)
        delivered = []
        while self.recv_base in self.buffer:
            mi, c = self.buffer.pop(self.recv_base)
            delivered.append((mi, c))
            self.recv_base = (self.recv_base + 1) % self.modulus
        return delivered


class _Sender:
    """Tracks one stream's outstanding (sent, unacknowledged) packets
    against its own advertised window and retransmission timer.

    The send window is a genuine sliding window over message *index*:
    message k may be sent only once fewer than `window` messages with
    index >= send_base are still unacknowledged, where send_base is
    the index of the oldest message not yet specifically acknowledged.
    """

    def __init__(self, messages, window):
        self.messages = messages
        self.window = window
        self.next_index = 0
        self.send_base = 0
        self.acked = set()  # message *indices* that have been acknowledged
        self.attempts = {}  # msg_index -> current attempt_no (timeout matching)

    def has_credit(self):
        return (self.next_index - self.send_base) < self.window

    def on_send(self, msg_index, attempt_no):
        self.attempts[msg_index] = attempt_no

    def on_ack(self, msg_index):
        # Acknowledge this specific message index, the first time only
        # -- a duplicate or late ack for an already-acknowledged
        # message is a no-op regardless of what that message's content
        # happens to be, or whether some other message in this stream
        # shares the same content.
        if msg_index not in self.acked:
            self.acked.add(msg_index)
            while self.send_base in self.acked:
                self.send_base += 1

    def is_pending(self, msg_index):
        return msg_index not in self.acked


def run_transport(payload):
    """Simulate the multiplexed, fairly-allocated transport for one
    input payload and return {"windows": ..., "streams": [...],
    "events": [...]}."""
    _validate(payload)
    link = payload["link"]
    modulus = int(link["modulus"])
    seed = link["seed"]
    total_credits = int(link["total_credits"])
    timing = payload["timing"]
    timeout_s = float(timing["timeout_s"])
    max_sim_time = float(timing.get("max_sim_time_s", 10_000.0))

    windows = allocate_windows(payload["streams"], total_credits, timeout_s)

    events = []
    counter = itertools.count()

    def push(t, kind, data):
        heapq.heappush(events, (t, next(counter), kind, data))

    streams = {}
    attempt_counters = {}
    log = []

    def log_event(t, sid, kind, **fields):
        e = {"t": t, "stream": sid, "type": kind}
        e.update(fields)
        log.append(e)

    for s in payload["streams"]:
        sid = s["id"]
        w = windows[sid]  # looked up by this stream's own id, always
        eff_link = dict(link)
        eff_link["loss_prob"] = s.get("loss_prob", link["loss_prob"])
        eff_link["dup_prob"] = s.get("dup_prob", link["dup_prob"])
        streams[sid] = {
            "messages": s["messages"],
            "link": eff_link,
            "receiver": _Receiver(modulus, w),
            "sender": _Sender(s["messages"], w),
            "delivered": [],
        }
        attempt_counters[sid] = 0
        push(0.0, "try_send", {"stream": sid})

    while events:
        t, _, kind, data = heapq.heappop(events)
        if t > max_sim_time:
            break
        sid = data["stream"]
        st = streams[sid]
        sender = st["sender"]
        receiver = st["receiver"]

        if kind == "try_send":
            if sender.next_index < len(sender.messages) and sender.has_credit():
                mi = sender.next_index
                sender.next_index += 1
                seq = mi % modulus
                attempt_no = attempt_counters[sid]
                attempt_counters[sid] += 1
                sender.on_send(mi, attempt_no)
                log_event(t, sid, "send_data", seq=seq, msg_index=mi, attempt=attempt_no)
                outcome = channel.data_outcome(seed, sid, attempt_no, st["link"])
                push(t + timeout_s, "timeout", {"stream": sid, "msg_index": mi, "attempt_no": attempt_no})
                if outcome["lost"]:
                    log_event(t, sid, "drop_data", seq=seq, msg_index=mi, attempt=attempt_no)
                else:
                    push(t + outcome["delay"], "data_arrive",
                         {"stream": sid, "seq": seq, "msg_index": mi, "content": sender.messages[mi]})
                    if outcome["duplicated"]:
                        push(t + outcome["dup_delay"], "data_arrive",
                             {"stream": sid, "seq": seq, "msg_index": mi, "content": sender.messages[mi]})
                push(t, "try_send", {"stream": sid})

        elif kind == "data_arrive":
            delivered = receiver.on_arrival(data["seq"], data["msg_index"], data["content"])
            log_event(t, sid, "recv_data", seq=data["seq"], msg_index=data["msg_index"])
            for mi, content in delivered:
                st["delivered"].append(content)
                log_event(t, sid, "deliver_app", msg_index=mi)
            ack_attempt = attempt_counters[sid]
            attempt_counters[sid] += 1
            log_event(t, sid, "send_ack", seq=data["seq"], msg_index=data["msg_index"], attempt=ack_attempt)
            outcome = channel.ack_outcome(seed, sid, ack_attempt, st["link"])
            if outcome["lost"]:
                log_event(t, sid, "drop_ack", seq=data["seq"], msg_index=data["msg_index"], attempt=ack_attempt)
            else:
                push(t + outcome["delay"], "ack_arrive", {"stream": sid, "msg_index": data["msg_index"]})
                if outcome["duplicated"]:
                    push(t + outcome["dup_delay"], "ack_arrive", {"stream": sid, "msg_index": data["msg_index"]})

        elif kind == "ack_arrive":
            mi = data["msg_index"]
            log_event(t, sid, "recv_ack", msg_index=mi)
            sender.on_ack(mi)
            push(t, "try_send", {"stream": sid})

        elif kind == "timeout":
            mi = data["msg_index"]
            if sender.attempts.get(mi) == data["attempt_no"] and sender.is_pending(mi):
                seq = mi % modulus
                new_attempt = attempt_counters[sid]
                attempt_counters[sid] += 1
                sender.attempts[mi] = new_attempt
                log_event(t, sid, "timeout_retransmit", seq=seq, msg_index=mi, attempt=new_attempt)
                outcome = channel.data_outcome(seed, sid, new_attempt, st["link"])
                push(t + timeout_s, "timeout", {"stream": sid, "msg_index": mi, "attempt_no": new_attempt})
                if outcome["lost"]:
                    log_event(t, sid, "drop_data", seq=seq, msg_index=mi, attempt=new_attempt)
                else:
                    push(t + outcome["delay"], "data_arrive",
                         {"stream": sid, "seq": seq, "msg_index": mi, "content": sender.messages[mi]})
                    if outcome["duplicated"]:
                        push(t + outcome["dup_delay"], "data_arrive",
                             {"stream": sid, "seq": seq, "msg_index": mi, "content": sender.messages[mi]})

    out_streams = []
    for s in payload["streams"]:
        sid = s["id"]
        out_streams.append({"id": sid, "delivered": streams[sid]["delivered"]})

    return {"windows": windows, "streams": out_streams, "events": log}
