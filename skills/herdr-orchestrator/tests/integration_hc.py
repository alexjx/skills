"""Explicit real-hc smoke test in a private HC_SESSION and XDG tree.

Run after unit tests: uv run --no-project tests/integration_hc.py
All synthetic terminals and the isolated server are cleaned up in finally.
"""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/hc_watchdog.py"
JOB_SCRIPT = SCRIPT.with_name("hc_job.py")
FIXTURE = Path(__file__).parent / "fixtures/hc_agent.py"
SCRATCH = ROOT / ".agents/tasks/watchdog-poc" / uuid.uuid4().hex[:8]
SCRATCH.mkdir(parents=True)
env = os.environ.copy()
for key in ["HC_TERMINAL_ID", "HC_SOCKET"]:
    env.pop(key, None)
env["HC_SESSION"] = "w" + uuid.uuid4().hex[:4]
for index, key in enumerate(["XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"]):
    directory = SCRATCH / str(index)
    directory.mkdir(mode=0o700)
    env[key] = str(directory)
# Disable input holding delays only in this private test runtime.
config_dir = Path(env["XDG_CONFIG_HOME"]) / "herdr-core"
config_dir.mkdir()
(config_dir / "config.toml").write_text("draft_wait = 0\nnotes = false\n")
terminals = []


def command(argv, timeout=20):
    result = subprocess.run(argv, env=env, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{argv[:3]}: {result.returncode} {result.stderr} {result.stdout}")
    return result.stdout


def hc(*args, timeout=20):
    return json.loads(command(["hc", *args], timeout))


def launch(name, argv, label=None, cwd=SCRATCH, *, parent=None):
    args = ["run", "--bg", "--no-notify", "--name", name, "--cwd", str(cwd)]
    args += ["--no-parent"] if parent is None else ["--parent", parent, "--outlive-parent"]
    if label:
        args += ["--label", label]
    result = hc(*args, *argv)
    # Keep actual launch payload for diagnosing future CLI schema changes.
    (SCRATCH / (name + "-launch.json")).write_text(json.dumps(result, indent=2))
    address = result.get("address") or result.get("terminal", {}).get("address")
    if not address:
        raise RuntimeError(f"Unknown hc run output: {result}")
    terminals.append(address)
    return address


def wait_state(target, wanted, cwd=None):
    # hc wait is the wait mechanism; get checks the observed status afterward.
    for _ in range(60):
        state = hc("get", target)
        terminal = state.get("terminal", state)
        (SCRATCH / "observed-state.json").write_text(json.dumps(state, indent=2))
        if (terminal.get("status") or {}).get("state") == wanted:
            if cwd is None or (terminal.get("foreground") or {}).get("cwd") == str(cwd):
                return
            # Foreground metadata can refresh after status. hc wait has no cwd condition.
            time.sleep(0.1)
        else:
            hc("wait", target, "--timeout", "1")
    raise RuntimeError(f"{target} did not report status {wanted} and expected cwd {cwd}")


def run():
    hc("server", "start")
    core_id = hc("server", "status")["core"]["id"]
    label = "watchdog-job=" + SCRATCH.name
    controls = []
    agents = []
    other_directory = SCRATCH / "other-directory"
    other_directory.mkdir()
    orchestrator_cwd = SCRATCH / "orchestrator.cwd"
    orchestrator_cwd.write_text(str(SCRATCH))
    for name in ["orchestrator", "worker"]:
        control = SCRATCH / (name + ".control")
        control.write_text("working" if name == "worker" else "done")
        controls.append(control)
        argv = [sys.executable, str(FIXTURE), str(control), str(SCRATCH / (name + ".received"))]
        cwd = SCRATCH
        if name == "orchestrator":
            argv += ["--cwd-file", str(orchestrator_cwd)]
            cwd = other_directory
        address = launch(name, argv, label, cwd)
        wait_state(address, "working" if name == "worker" else "done", cwd=SCRATCH)
        agents.append(address)
    hc("label", agents[1], "watchdog-role=reviewer")
    orchestrator = hc("get", agents[0])
    assert orchestrator["cwd"] == str(other_directory), orchestrator
    assert orchestrator["foreground"]["cwd"] == str(SCRATCH), orchestrator
    plan = SCRATCH / "plan.md"
    plan.write_text("- [ ] Implement\n- [ ] Verify\n")
    cfg_path = SCRATCH / "config.json"
    cfg = dict(run_id="integration-" + SCRATCH.name, core_id=core_id,
               orchestrator=agents[0], agents=agents, label=label, plan=str(plan),
               completion=str(SCRATCH / "complete.json"), state=str(SCRATCH / "state.json"),
               poll_seconds=0.2, idle_seconds=1, cooldown_seconds=30,
               command_timeout=10, max_reminders=1, max_runtime_seconds=40)
    cfg_path.write_text(json.dumps(cfg))
    # A stale completion signal cannot finish this run.
    Path(cfg["completion"]).write_text('{"run_id":"old","status":"complete"}')
    watcher = launch("watchdog", ["uv", "run", "--no-project", sys.executable, str(SCRIPT), "run", "--config", str(cfg_path)], label)
    hc("wait", watcher, "--timeout", "2")
    assert json.loads(Path(cfg["state"]).read_text())["reminders"] == 0, "Working worker must prevent reminder"
    controls[1].write_text("blocked")
    wait_state(agents[1], "blocked")
    hc("wait", watcher, "--timeout", "1")
    assert hc("get", watcher)["state"] == "live", "Blocked worker must not stop watchdog"
    assert json.loads(Path(cfg["state"]).read_text())["reminders"] == 0
    controls[1].write_text("done")
    wait_state(agents[1], "done")
    hc("wait", agents[0], "--output", "WATCHDOG_REMINDER_RECEIVED", "--timeout", "15")
    (SCRATCH / "list.json").write_text(json.dumps(hc("ls", "--all"), indent=2))
    (SCRATCH / "watchdog.log").write_text(command(["hc", "read", "--lines", "100", watcher]))
    received = SCRATCH / "orchestrator.received"
    assert received.exists() and b"WATCHDOG_RECONCILE" in received.read_bytes(), "Reminder was not delivered"
    wait_state(agents[0], "done")
    state = json.loads(Path(cfg["state"]).read_text())
    assert state["reminders"] == 1
    duplicate = subprocess.run(["uv", "run", "--no-project", sys.executable, str(SCRIPT), "run", "--config", str(cfg_path)],
                               env={**env, "HC_TERMINAL_ID": watcher}, capture_output=True)
    assert duplicate.returncode == 2 and b"Another watchdog" in duplicate.stdout
    # Unchecked plan cannot produce a completion signal.
    invalid = subprocess.run(["uv", "run", "--no-project", sys.executable, str(SCRIPT), "complete", "--config", str(cfg_path), "--evidence", "test"], env=env, capture_output=True)
    assert invalid.returncode == 2
    plan.write_text("- [x] Implement\n- [x] Verify\n")
    controls[0].write_text("working")
    wait_state(agents[0], "working")
    command(["uv", "run", "--no-project", sys.executable, str(SCRIPT), "complete", "--config", str(cfg_path),
             "--evidence", "Real hc background launch and conditional reminder delivered to synthetic orchestrator"])
    hc("wait", watcher, "--timeout", "10")
    result = hc("get", watcher)
    terminal = result.get("terminal", result)
    assert terminal["state"] == "finished" and terminal["exit_code"] == 0, result
    state = json.loads(Path(cfg["state"]).read_text())
    assert state["outcome"] == "complete" and state["reminders"] == 1
    log = command(["hc", "read", "--lines", "100", watcher])
    (SCRATCH / "watchdog.log").write_text(log)
    assert "Started" in log and "Agents" in log and any(event in log for event in ("Sending", "Sent")), log
    log_words = " ".join(log.split())
    assert f"{agents[0]} (orchestrator) done | reviewer 0 / 1" in log_words, log
    assert "reviewer 1 / 1" in log_words, log
    assert f"reviewer blocked {agents[1]}" in log_words, log
    hc("label", watcher, "watchdog-job=")
    Path(cfg["completion"]).unlink()
    plan.write_text("- [x] Implement\n- [ ] Verify human decision\n")
    controls[0].write_text("blocked")
    wait_state(agents[0], "blocked")
    stopped = launch("blocked-watchdog", ["uv", "run", "--no-project", sys.executable, str(SCRIPT), "run", "--config", str(cfg_path)])
    hc("wait", stopped, "--timeout", "1")
    assert hc("get", stopped)["state"] == "live", "Agent status must not decide job shutdown"
    command([sys.executable, str(SCRIPT), "block", "--config", str(cfg_path),
             "--evidence", "Human approval needed for verification"])
    hc("wait", stopped, "--timeout", "10")
    assert hc("get", stopped)["exit_code"] == 2
    assert json.loads(Path(cfg["state"]).read_text())["outcome"] == "blocked"
    command([sys.executable, str(SCRIPT), "clear-block", "--config", str(cfg_path)])
    assert not Path(cfg["completion"]).exists(), "Resuming a blocked job must clear its stop decision"

    for control, address in zip(controls, agents):
        control.write_text("working")
        wait_state(address, "working")
    working_cfg = {**cfg, "run_id": cfg["run_id"] + "-working", "orchestrator_working_seconds": 2,
                   "state": str(SCRATCH / "working-state.json")}
    working_config = SCRATCH / "working-config.json"
    working_config.write_text(json.dumps(working_cfg))
    working_start = len(received.read_bytes())
    report = f'<hc from="{agents[1]} worker">Review is ready</hc>'
    hc("send", "--if", "working", agents[0], report)
    assert f"› {report}" in hc("read", "--json", agents[0])["text"]
    working_watcher = launch("working-watchdog", [sys.executable, str(SCRIPT), "run", "--config", str(working_config)])
    hc("wait", working_watcher, "--timeout", "4")
    working_state = json.loads(Path(working_cfg["state"]).read_text())
    assert working_state["working_reminders"] == 0 and not working_state["working_reminder_attempted"], working_state
    for message in ["Check the plan", "Review the diff", "Run the tests"]:
        hc("send", "--if", "working", agents[0], message)
    hc("wait", agents[0], "--output", "WATCHDOG_WORKING_REMINDER_RECEIVED", "--timeout", "10")
    working_notice = b"Type: WATCHDOG_ORCHESTRATOR_WORKING"
    idle_notice = b"Type: WATCHDOG_RECONCILE"
    assert working_notice in received.read_bytes()[working_start:], "Reminder did not reach working orchestrator"
    hc("wait", working_watcher, "--timeout", "2")
    working_state = json.loads(Path(working_cfg["state"]).read_text())
    assert working_state["working_reminders"] == 1 and working_state["reminders"] == 0, working_state
    assert hc("get", working_watcher)["state"] == "live", "Working steer must keep the watchdog running"
    controls[0].write_text("done")
    wait_state(agents[0], "done")
    hc("wait", working_watcher, "--timeout", "2")
    assert idle_notice not in received.read_bytes()[working_start:], "Working worker must still suppress reconciliation"
    controls[1].write_text("exit")
    hc("wait", agents[1], "--timeout", "10")
    worker = hc("get", agents[1])
    assert (worker["state"], worker["exit_code"]) == ("finished", 0), worker
    hc("wait", agents[0], "--output", "WATCHDOG_REMINDER_RECEIVED", "--timeout", "10")
    working_log = command(["hc", "read", "--lines", "100", working_watcher])
    (SCRATCH / "working-watchdog.log").write_text(working_log)
    working_log_words = " ".join(working_log.split())
    assert "reviewer 1 / 1" in working_log_words, working_log
    assert f"reviewer finished {agents[1]}" in working_log_words, working_log
    delivered = received.read_bytes()[working_start:]
    assert delivered.count(working_notice) == 1, delivered
    assert idle_notice in delivered, "Watchdog must reconcile after the orchestrator yields and the worker exits"
    assert f"Exited workers: {agents[1]}.".encode() in delivered, delivered
    assert hc("get", working_watcher)["state"] == "live", "Idle steer must keep the watchdog running"
    working_state = json.loads(Path(working_cfg["state"]).read_text())
    assert working_state["outcome"] == "monitoring" and working_state["reminders"] == 1, working_state
    hc("kill", working_watcher)

    previous_delivery = received.read_bytes()
    new_cwd = orchestrator_cwd.with_suffix(".next")
    new_cwd.write_text(str(other_directory))
    new_cwd.replace(orchestrator_cwd)
    controls[0].write_text("done")
    wait_state(agents[0], "done", cwd=other_directory)
    outside_label = label + "-outside"
    for address in agents:
        hc("label", address, outside_label)
    outside_config = SCRATCH / "outside-config.json"
    outside_config.write_text(json.dumps({**cfg, "run_id": cfg["run_id"] + "-outside",
                                          "label": outside_label,
                                          "state": str(SCRATCH / "outside-state.json")}))
    watcher = launch("outside-watchdog", [sys.executable, str(SCRIPT), "run", "--config", str(outside_config)],
                     parent=agents[0])
    rejection = "outside the watchdog's directory scope"
    hc("wait", watcher, "--output", rejection, "--timeout", "10")
    outside_log = command(["hc", "read", "--lines", "100", watcher])
    (SCRATCH / "outside-watchdog.log").write_text(outside_log)
    assert rejection in outside_log, "Missing directory rejection"
    assert received.read_bytes() == previous_delivery, "Reminder was delivered outside the current directory"
    controls[0].write_text("exit")
    hc("wait", watcher, "--timeout", "10")
    orchestrator = hc("get", agents[0])
    assert (orchestrator["state"], orchestrator["exit_code"]) == ("finished", 0), orchestrator
    result = hc("get", watcher)
    assert (result["state"], result["exit_code"]) == ("finished", 2), result
    outside_state = json.loads((SCRATCH / "outside-state.json").read_text())
    assert outside_state["outcome"] == "orchestrator_finished", outside_state
    (SCRATCH / "outside-watchdog.log").write_text(command(["hc", "read", "--lines", "100", watcher]))
    print(json.dumps({"result": "passed", "evidence": str(SCRATCH),
                      "checks": ["isolated core", "OSC idle states", "background launch", "self excluded",
                                 "role counts reflect working, blocked, done, and finished terminals",
                                 "stale signal ignored", "conditional reminder delivered", "unchecked plan rejected",
                                 "recent hc-tagged message defers the working steer",
                                 "working reminder delivered once after the tag ages out, with both agents working",
                                 "same watchdog reconciles after the orchestrator yields and the worker exits",
                                 "completion stops watchdog while orchestrator is working", "one reminder only", "working worker suppresses reminder", "duplicate instance refused", "done counts as idle", "done orchestrator receives reminder",
                                 "blocked status keeps watchdog running", "explicit human blocker stops watchdog", "recorded block clears on resume",
                                 "current directory permits delivery across different launch folders",
                                 "current directory change prevents delivery",
                                 "watchdog outlives its orchestrator to record the incomplete outcome"]}))


def run_job_cli():
    folder = SCRATCH / "cli-job"
    folder.mkdir()
    lead_control, worker_control = folder / "lead.control", folder / "worker.control"
    lead_control.write_text("done")
    worker_control.write_text("idle")
    lead_received, worker_received = folder / "lead.received", folder / "worker.received"
    lead = launch("cli-lead", [sys.executable, str(FIXTURE), str(lead_control), str(lead_received)], cwd=folder)
    wait_state(lead, "done", cwd=folder)
    plan = folder / "plan.md"
    plan.write_text("- [ ] Verify plan <!-- hc:item plan -->\n")
    manifest = folder / "job.json"

    def job(*args):
        return json.loads(command(["uv", "run", "--no-project", str(JOB_SCRIPT), "--job-file", str(manifest), *args]))

    job("init", "--id", "cli-job", "--project", str(folder), "--plan", str(plan), "--orchestrator", "lead", "--terminal", lead)
    spec = json.loads(manifest.read_text())
    spec["slots"]["planner"] = {"role": "planner", "workspace": str(folder),
                                "launch": [sys.executable, str(FIXTURE), str(worker_control), str(worker_received)]}
    spec["items"]["plan"] = {"role": "planner", "context": "Plan the verified change",
                             "action": "Return the plan artifact", "done_when": "The plan is available"}
    manifest.write_text(json.dumps(spec))
    started = job("watchdog", "start")
    watcher = started["terminal"]
    terminals.append(watcher)
    assert started["ready"], (started, hc("get", watcher), hc("read", "--json", watcher))
    assert job("watchdog", "start")["terminal"] == watcher
    worker = job("launch", "planner")["terminal"]
    terminals.append(worker)
    wait_state(worker, "idle", cwd=folder)
    job("context", "planner", "--fresh", "--evidence", "Synthetic worker started in an empty context")
    assert job("status")["ready"] == {"plan": ["planner"]}
    dispatched = job("dispatch", "plan", "--to", "planner")
    assignment = dispatched["message_id"]
    hc("wait", worker, "--output", "PLAN_TASK_RECEIVED", "--timeout", "10")
    assert assignment.encode() in worker_received.read_bytes()
    reply = shlex.split(job("message", assignment)["text"].splitlines()[-1])
    artifact = folder / "verified-plan.md"
    artifact.write_text("# Verified work plan\n")
    Path(reply[-1]).write_text(f"Artifact {artifact}\n\nSkills read: herdr-orchestrator, hc --skill\n")
    delivered = json.loads(command(reply))
    assert delivered["message_id"] == f"{assignment}.report"
    hc("wait", lead, "--output", "WORKER_OUTCOME_RECEIVED", "--timeout", "10")
    assert delivered["message_id"].encode() in lead_received.read_bytes()
    assert json.loads(command(reply))["turn"] == delivered["turn"]
    job("resolve", assignment, "verified", "--artifact", str(artifact), "--evidence", "Verified plan contents")
    assert job("sync-checklist")["updated"] == ["plan"]
    assert "- [x]" in plan.read_text()
    job("release", "planner")
    assert job("status")["unbound_slots"] == ["planner"]
    assert [event["action"] for event in job("worker", "planner")["events"]] == ["launched", "context", "released"]
    job("complete", "--evidence", "Verified synthetic plan and CLI handoff")
    hc("wait", watcher, "--timeout", "15")
    assert hc("get", watcher)["exit_code"] == 0
    print(json.dumps({"result": "passed", "checks": ["job initialization", "watchdog reuse", "worker launch",
                      "stored assignment and generated reply", "duplicate report protection", "item verification",
                      "linked checklist", "worker release", "job completion"]}))


try:
    run()
    run_job_cli()
finally:
    for terminal in reversed(terminals):
        subprocess.run(["hc", "kill", terminal], env=env, capture_output=True, timeout=10)
        subprocess.run(["hc", "rm", terminal], env=env, capture_output=True, timeout=10)
    subprocess.run(["hc", "server", "stop"], env=env, capture_output=True, timeout=15)
