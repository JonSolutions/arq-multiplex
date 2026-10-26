"""
Independent event-log replay checker for the arqmux verifier.

Trusts nothing the transport reports about itself. Every check below
recomputes ground truth from the raw wire event log alone (the
`events` list in the returned payload) and only then compares the
transport's own top-level `streams[].delivered` -- or its own
`windows` claim -- against that recomputed truth, never the other way
around.

Checks:
  * schema / numeric validity of the returned payload (windows,
    streams, events).
  * per-stream in-order, exactly-once delivery, recomputed from
    `deliver_app` events (never from the reported `delivered` list).
  * the advertised per-stream window ceiling: a stream may never have
    more than the *returned* windows[stream_id] distinct messages
    sent-but-unacked at once, recomputed from `send_data` (new sends
    only, never `timeout_retransmit`) and `recv_ack` events.
  * the disclosed statistical throughput contract: measured per-stream
    delivered-count / observed run duration must be consistent with
    the closed-form g_i(w_i) = w_i * (1 - attempt_failure_prob_i) /
    timeout_s for the stream's *returned* window, within an
    empirically-derived tolerance (see
    authoring/evidence/validation_status.md for how the tolerance
    constants below were set).
  * channel engagement: the disclosed lossy/duplicating channel model
    must actually show up in the event log when the scenario's
    configured probabilities and attempt volume make a fully clean run
    implausible.
"""
import math

# See authoring/evidence/validation_status.md for the empirical sweep
# that set these constants: with link timing fixed at
# min_delay_s=0.40/max_delay_s=0.48/timeout_s=1.0 (as every shipped
# scenario uses) and loss_prob/window kept in the ranges this suite
# actually uses (loss_prob in [0.1, 0.35], allocated window <= 4), the
# reference simulation's measured throughput stayed within ~34% of the
# closed-form prediction across a seeded sweep of 72 (loss_prob,
# window, seed) combinations. THROUGHPUT_REL_TOLERANCE keeps real
# headroom above that worst observed drift while still catching a
# window that is off by even 1-2 credits from what was actually
# allocated.
THROUGHPUT_REL_TOLERANCE = 0.45
THROUGHPUT_ABS_FLOOR = 0.05  # msgs/s; guards tiny-denominator scenarios


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and not (
        isinstance(x, float) and (math.isnan(x) or math.isinf(x))
    )


def check_schema_and_numeric(payload, result):
    violations = []
    for key in ("windows", "streams", "events"):
        if key not in result:
            return [f"result missing '{key}'"]
    expected_ids = {s["id"] for s in payload["streams"]}
    if set(result["windows"]) != expected_ids:
        violations.append(f"reported windows keys {set(result['windows'])} != input stream ids {expected_ids}")
    for sid, w in result["windows"].items():
        if not _finite(w) or (isinstance(w, float) and not w.is_integer()):
            violations.append(f"windows['{sid}'] = {w!r} is not a finite integer")
    by_id = {s["id"]: s for s in payload["streams"]}
    for sid, w in result["windows"].items():
        if sid in by_id and _finite(w):
            wi = int(w)
            if wi < by_id[sid]["min_window"] or wi > by_id[sid]["max_window"]:
                violations.append(
                    f"windows['{sid}']={wi} outside declared bounds "
                    f"[{by_id[sid]['min_window']}, {by_id[sid]['max_window']}]"
                )
    total_credits = int(payload["link"]["total_credits"])
    if all(_finite(w) for w in result["windows"].values()):
        total = sum(int(w) for w in result["windows"].values())
        if total > total_credits:
            violations.append(f"sum of returned windows {total} exceeds total_credits {total_credits}")

    by_result_id = {s["id"]: s for s in result["streams"]}
    if set(by_result_id) != expected_ids:
        violations.append(f"reported stream ids {set(by_result_id)} != input stream ids {expected_ids}")
    for s in result["streams"]:
        if "delivered" not in s or not isinstance(s["delivered"], list):
            violations.append(f"stream {s.get('id')}: missing or non-list 'delivered'")

    for e in result["events"]:
        for key in ("t", "stream", "type"):
            if key not in e:
                violations.append(f"event missing '{key}': {e}")
                continue
        if "t" in e and not _finite(e["t"]):
            violations.append(f"event has non-finite time: {e}")
        for key in ("seq", "msg_index", "attempt"):
            if key in e and not _finite(e[key]):
                violations.append(f"event field '{key}' is non-finite: {e}")
    return violations


def _sorted_events(result):
    return sorted(enumerate(result["events"]), key=lambda p: (p[1]["t"], p[0]))


def recompute_delivery_order(result):
    """Returns {stream_id: [msg_index, ...]} in true delivery order,
    derived from deliver_app events alone."""
    order = {s["id"]: [] for s in result["streams"]}
    for _, e in _sorted_events(result):
        if e["type"] == "deliver_app":
            order[e["stream"]].append(e["msg_index"])
    return order


def check_delivery_correctness(payload, result):
    violations = []
    order = recompute_delivery_order(result)
    messages_by_stream = {s["id"]: s["messages"] for s in payload["streams"]}
    reported_by_stream = {s["id"]: s["delivered"] for s in result["streams"]}

    for sid, messages in messages_by_stream.items():
        seq_delivered = order.get(sid, [])
        expected = list(range(len(messages)))
        if seq_delivered != expected:
            violations.append(
                f"{sid}: deliver_app events give msg_index order {seq_delivered}, "
                f"expected exactly {expected} (each input message delivered once, in order)"
            )
            continue
        recomputed_content = [messages[i] for i in seq_delivered]
        reported = reported_by_stream.get(sid)
        if reported != recomputed_content:
            violations.append(
                f"{sid}: reported 'delivered' does not match the content the event "
                f"log actually shows was delivered (reported={reported!r}, "
                f"recomputed={recomputed_content!r})"
            )
    return violations


def check_window_ceiling(payload, result):
    """A stream may never have more than its *returned* windows[id]
    distinct messages sent-but-unacknowledged at once. Recomputed
    purely from real send_data (new sends only) and recv_ack event
    timestamps -- a timeout_retransmit re-sends an already-outstanding
    message and does not create a new outstanding slot."""
    violations = []
    windows = result.get("windows", {})
    outstanding = {s["id"]: set() for s in payload["streams"]}

    for _, e in _sorted_events(result):
        sid = e["stream"]
        if e["type"] == "send_data":
            mi = e["msg_index"]
            limit = windows.get(sid)
            if limit is not None and len(outstanding[sid]) >= limit:
                violations.append(
                    f"{sid} t={e['t']}: new send for msg_index={mi} while "
                    f"{len(outstanding[sid])} messages were already outstanding "
                    f"(returned window for {sid} is {limit}) -- a window credit was "
                    f"released that should not have been, or this stream is using "
                    f"the wrong window value"
                )
            outstanding[sid].add(mi)
        elif e["type"] == "recv_ack":
            outstanding[sid].discard(e["msg_index"])
    return violations


def check_throughput_matches_closed_form(payload, result):
    """The measured per-stream delivered-count / observed run duration
    must be statistically consistent with the disclosed closed-form
    g_i(w_i) for the *returned* windows[id] -- never for some other
    value, and never for the input's seed allocation (there isn't
    one)."""
    violations = []
    windows = result.get("windows", {})
    timeout_s = float(payload["timing"]["timeout_s"])
    by_id = {s["id"]: s for s in payload["streams"]}

    delivery_times = {s["id"]: [] for s in result["streams"]}
    for _, e in _sorted_events(result):
        if e["type"] == "deliver_app":
            delivery_times[e["stream"]].append(e["t"])

    for sid, times in delivery_times.items():
        if sid not in windows or sid not in by_id:
            continue
        if len(times) < 20:
            continue  # not enough samples for a meaningful rate estimate
        w = windows[sid]
        p = by_id[sid]["attempt_failure_prob"]
        expected_rate = w * (1.0 - p) / timeout_s
        duration = times[-1] - times[0]
        if duration <= 0:
            continue
        measured_rate = (len(times) - 1) / duration
        tolerance = max(THROUGHPUT_ABS_FLOOR, THROUGHPUT_REL_TOLERANCE * expected_rate)
        if abs(measured_rate - expected_rate) > tolerance:
            violations.append(
                f"{sid}: measured delivery throughput {measured_rate:.4f} msgs/s over "
                f"{len(times)} deliveries is inconsistent with the closed-form rate "
                f"{expected_rate:.4f} msgs/s implied by its returned window ({w}) and "
                f"disclosed attempt_failure_prob ({p}) -- tolerance was "
                f"{tolerance:.4f} msgs/s"
            )
    return violations


def check_channel_engagement(payload, result):
    """The disclosed link model is lossy and duplicating; a transport
    whose own event log shows zero dropped packets or zero duplicate
    arrivals anywhere, on a scenario whose configured probabilities and
    attempt volume make a fully clean run statistically implausible, is
    not actually applying the channel model at all."""
    violations = []
    link = payload["link"]
    max_loss_prob = max(
        [link["loss_prob"]] + [s.get("loss_prob", link["loss_prob"]) for s in payload["streams"]]
    )
    max_dup_prob = max(
        [link["dup_prob"]] + [s.get("dup_prob", link["dup_prob"]) for s in payload["streams"]]
    )

    total_attempts = 0
    drop_events = 0
    arrive_counts = {}
    ack_arrive_counts = {}
    for e in result["events"]:
        t = e["type"]
        if t in ("send_data", "timeout_retransmit", "send_ack"):
            total_attempts += 1
        elif t in ("drop_data", "drop_ack"):
            drop_events += 1
        elif t == "recv_data":
            key = (e["stream"], e.get("msg_index"))
            arrive_counts[key] = arrive_counts.get(key, 0) + 1
        elif t == "recv_ack":
            key = (e["stream"], e.get("msg_index"))
            ack_arrive_counts[key] = ack_arrive_counts.get(key, 0) + 1

    duplicate_arrivals = sum(c - 1 for c in arrive_counts.values() if c > 1)
    duplicate_arrivals += sum(c - 1 for c in ack_arrive_counts.values() if c > 1)

    if max_loss_prob >= 0.1 and total_attempts >= 20 and drop_events == 0:
        violations.append(
            f"scenario configures a per-attempt loss probability up to {max_loss_prob} "
            f"over {total_attempts} real transmission attempts, but the returned event "
            f"log contains zero drop_data/drop_ack events"
        )
    if max_dup_prob >= 0.1 and total_attempts >= 20 and duplicate_arrivals == 0:
        violations.append(
            f"scenario configures a per-attempt duplication probability up to "
            f"{max_dup_prob} over {total_attempts} real transmission attempts, but the "
            f"returned event log contains zero duplicate recv_data/recv_ack events"
        )
    return violations


def check_result(payload, result):
    """Runs every independent check and returns (ok, violations)."""
    violations = []
    violations += check_schema_and_numeric(payload, result)
    if violations:
        return False, violations
    violations += check_delivery_correctness(payload, result)
    violations += check_window_ceiling(payload, result)
    violations += check_throughput_matches_closed_form(payload, result)
    violations += check_channel_engagement(payload, result)
    return len(violations) == 0, violations
