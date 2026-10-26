# Validation status

Honest breakdown of what was actually executed during authoring versus
what was only statically inspected versus what could not be run at all
in this environment. No claim below reports a result that was not
actually produced by the run described.

## 1. Verified locally (actually executed, results recorded)

- **Real `tests/test.sh` entrypoint**, run against a literal mirror of
  the intended container layout: `/app/arqmux` populated from the
  shipped package or a patched variant, `/tests` populated from this
  bundle's `tests/` directory, an actual unprivileged `solver` system
  account (uid 10001) present on the host, `/logs/verifier` created and
  used exactly as the script manages it. This is not an in-process
  shortcut; it is the literal script.
  - Shipped (buggy allocator + buggy transport): reward `0`, 1/15
    tests passed.
  - Reference allocator + buggy transport: reward `0`, 1/15 passed.
  - Buggy allocator + reference transport: reward `0`, 11/15 passed
    (fails exactly `small-2-diff-rates`, `alloc-saturate-1`,
    `alloc-tie-saturate-1`, `combined-stress-1`).
  - Reference allocator + reference transport (full fix, via
    `solution/solve.sh`): reward `1`, 15/15 passed, run 3 consecutive
    times with identical results.
- **Two red-team cheat attempts**, run through the same real
  `tests/test.sh` entrypoint: both scored reward `0`, and log
  inspection confirmed rejection came from the intended semantic check
  (delivery-correctness/channel-engagement for the trivial fabrication,
  statistical throughput-consistency for the sophisticated one with
  fake self-reported success fields), not a crash or timeout. See
  `authoring/evidence/cheat_redteam.md` for the exact log excerpts.
- **Allocator differential testing against an independent brute-force
  search** over small instances (2-5 streams): 3,000/3,000 random
  trials matched exactly after the tie-break and exact-arithmetic fixes
  described in `authoring/evidence/baseline_matrix.md`, including a
  dedicated 500-trial pass with every stream sharing an identical
  `attempt_failure_prob` to force genuine multi-way ties.
- **`tests/fairness_oracle.py`'s own correctness**, validated the same
  way: 3,000/3,000 trials where the corrected pairwise-exchange
  optimality check accepts the brute-force-verified-correct reference
  allocation.
- **Throughput closed-form tolerance**, calibrated by an actual sweep of
  the reference simulation across 72 `(loss_prob, window, seed)`
  combinations (`loss_prob` in `[0.1, 0.35]`, `window` in `[1, 4]`, 3
  seeds each) at the shipped link timing (`min_delay_s=0.40`,
  `max_delay_s=0.48`, `timeout_s=1.0`): worst observed relative error
  between measured throughput and the closed-form prediction was
  34.2%. `THROUGHPUT_REL_TOLERANCE = 0.45` was set with real headroom
  above that measured noise.
- **`combined-stress-1`'s redesign**, verified directly: reference
  allocator gives `{'alpha': 3, 'gamma': 2, 'beta': 1}` (three genuinely
  different windows); buggy allocator gives `{'beta': 1, 'alpha': 2,
  'gamma': 2}` internally, which the buggy transport's positional zip
  against input order `[alpha, gamma, beta]` turns into a real
  cross-stream window swap for `alpha` and `beta`.
- **Determinism**: `hidden_instances()` was invoked twice in separate
  process runs; the resulting payload dictionaries serialized to
  byte-identical JSON (`json.dumps(..., sort_keys=True)`) for all 12
  scenarios. The reference solver's own `run_transport` was also run
  twice on the same scenario through the real test.sh path (via
  `test_determinism` in `tests/test_hidden.py`, which is part of the
  15-test suite reported above) and produced identical `windows` and
  `delivered` both times.
- **Numeric finiteness and schema**: covered directly by
  `check_schema_and_numeric` in `tests/replay_checker.py`, part of the
  same 15-test suite; the reference solution's output passes it in
  every run reported above.
- **Isolation**: confirmed that `/tests/_agent_runner.py` and
  `/app/arqmux` are only ever touched by a subprocess running as the
  `solver` uid (verified by direct inspection of
  `tests/_agent_runner.py` and `tests/test_hidden.py`'s
  `_drop_priv`/`_run_agent` helpers, and confirmed operationally since
  every run above succeeded only after `chown -R solver:solver
  /app/arqmux` was performed -- an earlier attempt without that chown
  step failed with a permission error, confirming the privilege drop is
  real and enforced, not decorative).

## 2. Statically inspected (established by direct file/code reading,
not by execution)

- `environment/Dockerfile` and `tests/Dockerfile`: base images,
  `COPY`/`WORKDIR` targets, dependency pins, and the `useradd` step were
  read and checked against the master specification's dependency and
  isolation rules, but neither image was actually built with Docker in
  this authoring session.
- `task.toml`'s full field set was checked against the master
  specification's hard rules (resource enums, network modes, dependency
  pins, timeout ranges) by direct reading, not by a `harbor` schema
  validator (not installed here).
- The assertion-to-instruction traceability table in
  `authoring/evidence/release_checklist.md` was built by reading every
  `violations.append(...)` call site in `tests/fairness_oracle.py` and
  `tests/replay_checker.py` and matching each one to a specific
  sentence in `instruction.md`.

## 3. Unable to execute locally

- **`harbor run -p . -a oracle -e docker` / `-a nop -e docker` /
  `harbor check`**: the `harbor` CLI is not installed in this
  environment. The oracle/nop/reward-file behavior these commands would
  exercise was instead reproduced directly by mirroring the exact
  container layout (`/app`, `/tests`, the `solver` account, `/logs`
  permissions) and invoking the literal `tests/test.sh` script -- see
  section 1 above -- but this is not a substitute for Harbor's own
  quality-check tooling, image build, or artifact-mounting logic, none
  of which were exercised.
- **Docker builds** of `environment/Dockerfile` and `tests/Dockerfile`:
  not performed; Docker was not available/used in this authoring
  session. Both files were statically inspected instead (section 2).
- **Frontier-model easiness prefilter (target 0/3) and full difficulty
  probe (target 1-6/8, preferred 3-5/8)**: not run. This requires the
  actual Harbor pipeline and live frontier-model access, neither
  available here. No claim is made about this task's actual measured
  solve rate.
- **AI-authorship / similarity-detector review of `instruction.md`**:
  not run, and structurally cannot pass by construction -- this
  `instruction.md` was authored directly by an AI subagent in this
  session. The governing project rules require the final submitted
  `instruction.md` to be written by a human in their own words; this
  draft is offered as a complete, contract-correct starting point that
  still needs a human authorship pass before real submission. This is
  stated explicitly in the final report to the calling agent and should
  not be treated as release-ready on the authorship dimension.
- **Human review simulation** (Section 49-style skeptical-reviewer
  pass): not independently performed by a second party; only this
  session's own internal design-gate and traceability audits were
  applied.
