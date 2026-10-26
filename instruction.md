Fair-share window allocation and ARQ delivery repair

There's a package at /app/arqmux that does two jobs for a link shared by several logical streams, and it needs to get both of them right at once. First, given each stream's failure rate and window bounds and the link's total credit budget, it has to decide how many credits (how big a flow-control window) to hand each stream. Second, once that's decided, it actually has to run the delivery: selective-repeat ARQ for every stream, all sharing one lossy, delay-jittered, reordering link, each stream using exactly the window it was given.

It gets both wrong right now. It runs to completion, returns something shaped right, and on plenty of inputs that's even correct. But the allocation isn't actually the fairest one achievable, and delivery drifts from the rules below on some inputs even though nothing crashes or reports an error. Find what's wrong and fix it.

Both parts of the public contract need to work:

arqmux.transport.run_transport(payload) -> dict
python -m arqmux.cli INPUT_JSON OUTPUT_JSON

Input shape. Each entry in `streams` has an `id`, an ordered `messages` list (plain strings -- no assumption that they're all distinct, and no assumption that they're all different from each other even within the same stream), an `attempt_failure_prob` (already given to you -- the probability that any single transmission attempt for that stream, data packet or its ack, fails to get through in time; you don't need to derive this from anything), and `min_window`/`max_window` integer bounds on how big that stream's flow-control window is allowed to be. `link` covers the shared channel and the budget: `modulus` is where wire sequence numbers wrap back to zero, `loss_prob`/`dup_prob` govern the channel (a stream can override its own `loss_prob`/`dup_prob` if it wants different numbers than the link default), `min_delay_s`/`max_delay_s` bound per-packet transit time, `seed` pins the channel down completely -- given the seed plus a packet's stream, attempt number, and kind, the outcome is fully determined, nothing depends on wall-clock or host. `total_credits` is the whole budget every stream's window has to fit inside. `timing.timeout_s` is the retransmission timeout every stream's sender uses; `timing.max_sim_time_s` bounds how long the simulation runs.

The allocation problem: pick an integer window w_i for every stream i, with min_window_i <= w_i <= max_window_i and the sum of every w_i at most total_credits, so that the achieved goodput

g_i(w_i) = w_i * (1 - attempt_failure_prob_i) / timeout_s

is lexicographically max-min fair across streams -- first make the smallest g_i as large as possible, then, keeping that, make the second-smallest as large as possible, and so on. Nobody's handing you an infeasible budget (the sum of every min_window always fits). If more than one allocation reaches the exact same achieved rate vector (the g_i values, sorted ascending), any of them is fine -- what's graded is the rate vector actually achieved, not which specific w_i you picked among ties. There's no requirement here to use any particular algorithm; get the rate vector right by whatever means.

Once the windows are decided, run the actual delivery. Sequence numbers are assigned per message and wrap at `link.modulus`; a receiver has to correctly tell a genuinely new arrival apart from a stale duplicate no matter how many times the sequence-number space has already wrapped around, not just for however long it takes before the first wrap happens. Acks name one specific message. The very first time a given message's ack is processed, its window credit comes back, and a second ack for that same message -- duplicate or just late -- does nothing further; a message's acknowledgement status is a property of that message alone, holding independently for every message in a stream regardless of what any other message in that same stream looks like. Flow control is entirely per stream: each stream runs against exactly the window it was assigned, regardless of what's happening to any other stream sharing the same link.

Output looks like this:

```json
{
  "windows": {"stream-id": 3, "...": "..."},
  "streams": [
    {"id": "...", "delivered": ["...", "..."]}
  ],
  "events": [
    {"t": 0.0, "stream": "...", "type": "send_data", "seq": 0, "msg_index": 0, "attempt": 0}
  ]
}
```

`windows` is the computed integer allocation, one entry per input stream id. `streams` has one entry per input stream (match by `id`, order doesn't matter) with `delivered` being the actual payload list in delivery order. `events` is the full wire-level log for the whole run, one entry per thing that happened, and `delivered` has to match what `events` itself implies happened -- no daylight between the two.

Every event carries `t`, `stream`, and `type`, plus whatever else that particular kind of event needs to be unambiguous. There are exactly eight `type` strings, and here's exactly what rides along with each one:

- `send_data` -- a new data transmission attempt: `seq`, `msg_index`, `attempt`.
- `drop_data` -- that attempt's packet was lost: `seq`, `msg_index`, `attempt`.
- `recv_data` -- a data packet arrived at the receiver: `seq`, `msg_index`.
- `deliver_app` -- a message became available to the application, in order: `msg_index`.
- `send_ack` -- an acknowledgement was sent: `seq`, `msg_index`, `attempt`.
- `drop_ack` -- that ack was lost: `seq`, `msg_index`, `attempt`.
- `recv_ack` -- an ack arrived back at the sender: `msg_index`.
- `timeout_retransmit` -- a retransmission fired because the timeout elapsed before that attempt's ack came back: `seq`, `msg_index`, `attempt`.

Stick to these exact type strings and field names -- nothing extra required, nothing above left out.

A few more things that hold across the board: every number coming back has to be finite JSON (`NaN`/`Infinity`/`-Infinity` are all out). Same input, called twice, gives the same windows and the same delivered messages both times. All of this needs to hold generally across the input shape described above, not just for whatever specific cases you happen to test with while building the fix. And the data itself is synthetic: every scenario is generated from this exact disclosed channel and goodput model with a seed, not pulled from any real network capture or real measurement.

One more thing worth saying plainly: the channel really is lossy and duplicating, not lossy in name only. On a scenario whose loss/duplication probabilities and message volume make a totally clean run essentially impossible, an event log that shows zero drops or zero duplicate arrivals anywhere isn't a correct run -- it's a sign the channel model isn't actually being applied. A real simulation of the disclosed model will naturally show real drops and duplicates when the numbers call for them; that's not something to special-case, just a consequence of actually running the thing.

You have 14400 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
