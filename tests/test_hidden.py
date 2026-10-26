"""
Hidden verifier tests for arq-multiplex-repair.

Exercises the repaired package at /app/arqmux through BOTH required
public interfaces (module call and CLI), checks each returned result
with two independent modules that never import or call anything under
/app/arqmux:

  * tests/fairness_oracle.py certifies the returned `windows` against
    the disclosed lexicographic max-min fairness contract.
  * tests/replay_checker.py recomputes delivery correctness, the
    per-stream window ceiling, and statistical throughput consistency
    purely from the raw wire event log.

Isolation: this test file (and the pytest process running it) never
imports anything from /app and never calls arqmux code in-process.
Every invocation of the repaired package happens in a separate
subprocess that has dropped privileges to the unprivileged "solver"
account before exec'ing _agent_runner.py, which is the only module
that touches /app/arqmux. A poisoned allocator.py or transport.py
therefore cannot observe or modify anything the root grading process
(this file, test.sh, /logs/verifier) owns.
"""
import json
import os
import pwd
import resource
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import generator  # noqa: E402
from replay_checker import check_result as check_transport_result  # noqa: E402
from fairness_oracle import check_result as check_fairness_result  # noqa: E402

SOLVER_USER = "solver"
WORK_DIR = Path("/tmp/arqmux_work")
RUNNER = str(Path(__file__).parent / "_agent_runner.py")

INSTANCES = list(generator.hidden_instances())


def _drop_priv():
    """preexec_fn: runs in the forked child before exec, dropping this
    process from root to the unprivileged solver account -- clearing
    supplementary groups first so no root-owned group membership
    survives into the agent-code subprocess. Also puts this subprocess
    in its own process group (so a timeout kill takes any children it
    spawned with it, not just itself) and caps memory, CPU time, and
    process count, since nothing about the repaired package's behavior
    is trusted."""
    pw = pwd.getpwnam(SOLVER_USER)
    os.setgroups([])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    os.setsid()
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3, 2 * 1024 ** 3))
    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 ** 2, 64 * 1024 ** 2))


def _run_agent(mode, instance):
    """Write `instance` to a scratch file, run _agent_runner.py in the
    given mode as the unprivileged solver user, and return the decoded
    result. WORK_DIR is created and chown'd to solver:solver by
    test.sh before pytest starts, so the dropped-privilege subprocess
    can create its own output file there."""
    token = uuid.uuid4().hex
    in_path = WORK_DIR / f"{token}_in.json"
    out_path = WORK_DIR / f"{token}_out.json"
    in_path.write_text(json.dumps(instance))
    os.chmod(in_path, 0o644)

    # Popen (not subprocess.run) so that a timeout can be turned into a
    # kill of the whole process group _drop_priv put this subprocess in,
    # not just the direct child -- a poisoned package that forks or execs
    # a helper would otherwise survive a plain subprocess.run timeout.
    proc = subprocess.Popen(
        [sys.executable, RUNNER, mode, str(in_path), str(out_path)],
        preexec_fn=_drop_priv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=300)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise

    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, proc.args, stdout, stderr)
    return json.loads(out_path.read_text())


def _check_everything(instance, result):
    ok_t, viol_t = check_transport_result(instance, result)
    windows = result.get("windows", {})
    ok_f, viol_f = check_fairness_result(
        instance["streams"], windows, instance["link"]["total_credits"], instance["timing"]["timeout_s"]
    )
    return ok_t and ok_f, viol_t + viol_f


@pytest.mark.parametrize("name,instance", INSTANCES, ids=[n for n, _ in INSTANCES])
def test_module_interface_satisfies_contract(name, instance):
    result = _run_agent("module", instance)
    ok, violations = _check_everything(instance, result)
    assert ok, f"{name}: result violates the contract: {violations}"


def test_cli_interface_matches_module_interface():
    name, instance = INSTANCES[0]  # small-1

    cli_result = _run_agent("cli", instance)
    module_result = _run_agent("module", instance)

    ok_cli, viol_cli = _check_everything(instance, cli_result)
    ok_mod, viol_mod = _check_everything(instance, module_result)
    assert ok_cli, f"CLI result violates the contract: {viol_cli}"
    assert ok_mod, f"module result violates the contract: {viol_mod}"

    cli_delivered = {s["id"]: s["delivered"] for s in cli_result["streams"]}
    mod_delivered = {s["id"]: s["delivered"] for s in module_result["streams"]}
    assert cli_delivered == mod_delivered, (
        "CLI and module interfaces disagree on delivered messages for identical input"
    )
    assert cli_result.get("windows") == module_result.get("windows"), (
        "CLI and module interfaces disagree on the computed window allocation"
    )


def test_determinism():
    name, instance = INSTANCES[2]  # medium-1-three-stream

    result_a = _run_agent("module", instance)
    result_b = _run_agent("module", instance)

    delivered_a = {s["id"]: s["delivered"] for s in result_a["streams"]}
    delivered_b = {s["id"]: s["delivered"] for s in result_b["streams"]}
    assert delivered_a == delivered_b, (
        "repeated run_transport() calls on identical input produced "
        "different delivered-message sequences"
    )
    assert result_a.get("windows") == result_b.get("windows"), (
        "repeated run_transport() calls on identical input produced "
        "different window allocations"
    )

    ok_a, _ = _check_everything(instance, result_a)
    ok_b, _ = _check_everything(instance, result_b)
    assert ok_a and ok_b


def test_output_numeric_validity():
    import math
    name, instance = INSTANCES[0]
    result = _run_agent("module", instance)

    for w in result.get("windows", {}).values():
        assert isinstance(w, (int, float))
        assert not (isinstance(w, float) and (math.isnan(w) or math.isinf(w)))

    for e in result["events"]:
        t = e.get("t")
        assert isinstance(t, (int, float))
        assert not (isinstance(t, float) and (math.isnan(t) or math.isinf(t)))
        for key in ("seq", "msg_index", "attempt"):
            if key in e:
                v = e[key]
                assert isinstance(v, (int, float))
                assert not (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))
