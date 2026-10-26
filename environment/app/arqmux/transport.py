"""arqmux.transport — computes a fair per-stream window allocation and
then simulates selective-repeat ARQ delivery of every stream under it,
over a shared, lossy, reordering, delay-jittered link.

Public entrypoint: run_transport(payload) -> dict. See
python -m arqmux.cli for the equivalent command-line form.
"""
import heapq
import itertools

from . import channel
from .allocator import allocate_windows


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
        # A newly arrived packet is accepted into the receive window if
        # its wire sequence number falls within `window` positions of
        # the receiver's current base -- but the base and the wire
        # sequence number both live in a space that wraps at `modulus`,
        # so this comparison has to be circular.
        if seq >= self.recv_base:
            self.buffer[seq] = (msg_index, content)
        delivered = []
        while self.recv_base in self.buffer:
            mi, c = self.buffer.pop(self.recv_base)
            delivered.append((mi, c))
            self.recv_base += 1
        return delivered


class _Sender:
    """Tracks one stream's outstanding (sent, unacknowledged) packets
    against its own advertised window and retransmission timer.

    A correct sender may only have messages send_base .. send_base +
    window - 1 outstanding at once, where send_base is the index of
    the oldest message that has not yet been specifically
    acknowledged -- acknowledgement is a property of a message's
    position in the stream, not of what string happens to be in it.
    """

    def __init__(self, messages, window):
        self.messages = messages
        self.window = window
        self.next_index = 0
        self.send_base = 0
        self.acked_content = set()
        self.attempts = {}  # msg_index -> current attempt_no (timeout matching)

    def has_credit(self):
        return (self.next_index - self.send_base) < self.window

    def on_send(self, msg_index, attempt_no):
        self.attempts[msg_index] = attempt_no

    def on_ack(self, msg_index):
        content = self.messages[msg_index]
        if content not in self.acked_content:
            self.acked_content.add(content)
            while self.send_base < len(self.messages) and self.messages[self.send_base] in self.acked_content:
                self.send_base += 1

    def is_pending(self, msg_index):
        return self.messages[msg_index] not in self.acked_content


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

    # Each stream's sender/receiver must be built against its own
    # allocated window.
    for s, w in zip(payload["streams"], windows.values()):
        sid = s["id"]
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
