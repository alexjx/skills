"""Explicit real-hc smoke test in a private HC_SESSION and XDG tree.

Run after unit tests: uv run --no-project tests/integration_herdr.py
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
JOB_SCRIPT = SCRIPT.with_name("team_job.py")
FIXTURE = Path(__file__).parent / "fixtures/herdr_agent.py"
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


def command(argv, timeout=20, *, caller=None):
    command_env = env if caller is None else {**env, "HC_TERMINAL_ID": caller}
    result = subprocess.run(argv, env=command_env, text=True, capture_output=True, timeout=timeout)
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
    controls[1].write_text("error")
    wait_state(agents[1], "error")
    expect_screen(agents[0], "WORKER_ERROR_RECEIVED")
    wait_state(agents[0], "done")
    alert = (SCRATCH / "orchestrator.received").read_bytes()
    assert alert.count(b"Type: WATCHDOG_WORKER_ERROR") == 1 and f"hc read --lines 100 {agents[1]}".encode() in alert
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
    # The following standalone scenarios reuse the completed run's terminals.
    hc("label", agents[0], label)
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
    expect_screen(agents[0], f"› {report}")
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
    assert b"Exited workers:" not in delivered, delivered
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


def expect_screen(target, text):
    # hc wait --output only observes future writes. Assert what is actually on screen.
    deadline = time.monotonic() + 10
    while True:
        current = hc("read", "--json", "--lines", "0", target)["text"]
        if text in current:
            return
        if time.monotonic() >= deadline:
            raise AssertionError((target, text, current))
        time.sleep(0.1)


def run_job_cli(*, combined=False):
    folder = SCRATCH / ("cli-combined" if combined else "cli-separate")
    folder.mkdir()
    lead_control = folder / "lead.control"
    lead_control.write_text("done")
    lead_received = folder / "lead.received"
    lead = launch(f"{folder.name}-lead", [sys.executable, str(FIXTURE), str(lead_control), str(lead_received)], cwd=folder)
    wait_state(lead, "done", cwd=folder)
    plan = folder / "plan.md"
    plan.write_text("- [ ] Verify blueprint <!-- hc:item design -->\n- [ ] Verify implementation <!-- hc:item implement -->\n")
    manifest = folder / "job.json"

    def job(*args):
        return json.loads(command(["uv", "run", "--no-project", str(JOB_SCRIPT), "--job-file", str(manifest), *args],
                                  caller=lead))

    job("init", "--id", "cli-job", "--project", str(folder), "--plan", str(plan), "--orchestrator", "lead", "--terminal", lead)
    spec = json.loads(manifest.read_text())
    assert spec["version"] == 6
    if not combined:
        # Existing v5 jobs with dedicated terminals still resume.
        state = manifest.with_suffix(".state.json")
        state.write_text(json.dumps(dict(json.loads(state.read_text()), version=5)))
        spec["version"] = 5
    if combined:
        config = Path(spec["server_config"])
        config.write_text(json.dumps(dict(json.loads(config.read_text()), poll_seconds=0.5, idle_seconds=3,
                                               max_reminders=1, cooldown_seconds=3)))
        initial = job("server", "start")
        terminals.append(initial["terminal"])
        assert initial["ready"] and initial["steering"] == "standby", initial
        expect_screen(initial["terminal"], "standby")
    spec.update(designer="lead" if combined else "designer", reviewer="lead" if combined else "reviewer")
    roles = ("coder",) if combined else ("designer", "coder", "reviewer")
    for role in roles:
        workspace = folder / role
        workspace.mkdir()
        control = workspace / "control"
        control.write_text("idle")
        spec["slots"][role] = {"role": role, "workspace": str(workspace), "write_scope": str(workspace),
                               "launch": [sys.executable, str(FIXTURE), str(control), str(workspace / "received")]}
    if combined:
        # Discover a provider from Herdr at runtime, without storing its command in the job.
        templates = config_dir / "templates"
        templates.mkdir(exist_ok=True)
        entry = folder / "synthetic-worker"
        entry.write_text("#!/bin/sh\nexec " + shlex.join(spec["slots"].pop("coder")["launch"]) + "\n")
        entry.chmod(0o700)
        spec["templates"] = {"coder": ["test-a", "test-b"]}
        for name in spec["templates"]["coder"]:
            (templates / f"{name}.md").write_text(
                f"---\nname: {name}\ndescription: Synthetic worker\ncommand: {entry}\n---\n")
    spec["items"]["design"] = {"role": "designer", "context": "Design the change", "writes": True,
                               "action": "Return the blueprint", "done_when": "The blueprint is available"}
    spec["outcomes"]["implement"] = {"design": "design", "worker": "coder", "context": "Use the verified blueprint",
                                     "action": "Implement the blueprint", "done_when": "The checks pass"}
    if combined:
        contract = folder / "contract.md"
        contract.write_text("The CLI accepts positive limits.")
        spec["contracts"] = {"architecture": dict(artifact=str(contract), baseline="base")}
        spec["items"]["design"]["depends_on"] = ["architecture"]
        spec["outcomes"]["implement"]["tickets"] = ["cli-1"]
        spec["outcomes"]["implement"].pop("worker")
        spec["outcomes"]["implement"]["write_scope"] = ["src", "tests"]
    manifest.write_text(json.dumps(spec))
    guides = [Path(guide["path"]).name for guide in job("start")["guides"]]
    assert guides == (["designer.md", "reviewer.md"] if combined else [])
    job("scaffold")
    job("scaffold")
    assert plan.read_text().count("<!-- hc:item ") == (5 if combined else 4)
    def wait_server(state):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            info = job("server", "status")
            if info["state"] == state:
                return info
            time.sleep(0.2)
        raise AssertionError((state, info, hc("read", "--json", watcher)))

    started = job("server", "start")
    watcher = started["terminal"]
    if combined:
        assert watcher == initial["terminal"]
        assert job("queue", "list")["remaining"]
        expect_screen(watcher, "standby")
        assert job("server", "status")["steering"] == "standby"
        job("queue", "start")
        expect_screen(watcher, "monitoring")
        assert job("server", "status")["steering"] == "enabled"
        expect_screen(watcher, "x stop queue")
        hc("keys", watcher, "x")
        expect_screen(watcher, "Stop queue?")
        hc("keys", watcher, "y")
        expect_screen(watcher, "Queue stopped")
        expect_screen(watcher, "standby")
        backlog = job("queue", "list")
        assert backlog["remaining"] and not backlog["running"], backlog
        try:
            job("dispatch", "implement", "--to", "coder")
        except RuntimeError as exc:
            assert "job queue start" in str(exc), exc
        else:
            raise AssertionError("Dashboard stop allowed dispatch")
    else:
        terminals.append(watcher)
    assert started["ready"], (started, hc("get", watcher), hc("read", "--json", watcher))
    assert hc("get", watcher)["parent"] == lead
    legacy = JOB_SCRIPT.with_name("hc_job.py")
    assert json.loads(command(["uv", "run", "--no-project", str(legacy), "--job-file", str(manifest),
                               "watchdog", "start"], caller=lead))["terminal"] == watcher
    assert job("server", "stop")["state"] == "stopped"
    assert job("server", "start")["ready"]
    if combined:
        packet = job("design", "inspect", "architecture")
        assessment = folder / "assessment.json"
        assessment.write_text(json.dumps(dict(reviewer="synthetic-session", revision=packet["revision"],
                                              findings="Checked CLI validation", verdict="approve")))
        job("design", "approve", "architecture", "--assessment", str(assessment),
            "--evidence", "Positive limits cover the agreed behavior")
    job("stage-block", "design", "--evidence", "Missing external contract",
        "--prerequisites", "Only the customer owns the missing contract")
    job("block", "--evidence", "Supply the contract", "--prerequisites", "Checked project inputs",
        "--alternatives", "Only the customer can define this contract")
    blocked = wait_server("blocked")
    assert blocked["terminal"] == watcher and blocked["steering"] == "blocked"
    assert job("server", "start")["state"] == "blocked"
    expect_screen(watcher, "blocked")
    if combined:
        assert job("server", "shutdown")["state"] == "finished"
        blocked = job("server", "start")
        watcher = blocked["terminal"]
        terminals.append(watcher)
        assert blocked["state"] == "blocked" and hc("get", watcher)["parent"] == lead
    job("server", "clear-block")
    assert job("server", "start")["ready"]
    job("reopen", "design", "--evidence", "Contract supplied")
    expect_screen(watcher, "AGENTS")
    expect_screen(watcher, "ELAPSED")
    lead_time = time.strftime("%H:%M:%S", time.localtime(hc("get", lead)["status_ms"] / 1000))
    expect_screen(watcher, lead_time)
    hc("keys", watcher, "tab", "enter")
    expect_screen(watcher, "Acceptance")
    hc("keys", watcher, "esc")
    if combined:
        assert job("server", "shutdown")["state"] == "finished"
        restarted = job("server", "start")
        assert restarted["ready"] and restarted["terminal"] != watcher
        watcher = restarted["terminal"]
        terminals.append(watcher)
        assert hc("get", watcher)["parent"] == lead
    job("queue", "start")
    workers = {}
    for role in roles:
        if combined:
            assert {t["name"] for t in job("templates")["templates"]} >= {"test-a", "test-b"}
            old = job("worker", "add", role, "--template", "test-a", "--workspace", str(folder / role))["terminal"]
            terminals.append(old)
            wait_state(old, "idle", cwd=folder / role)
            expect_screen(old, "TEAM_STARTUP_RECEIVED")
            wait_state(old, "idle", cwd=folder / role)
            worker = job("worker", "replace", role, "--template", "test-b")["terminal"]
            assert worker != old
        else:
            worker = job("launch", role)["terminal"]
        workers[role] = worker
        terminals.append(worker)
        wait_state(worker, "idle", cwd=folder / role)
        job("context", role, "--fresh", "--evidence", "Synthetic worker started in an empty context")

    def receive_assignment(item, role, marker, assignment=None):
        assignment = assignment or job("dispatch", item, "--to", role)["message_id"]
        worker = workers[role]
        if role == "reviewer":
            marker += " " + assignment
        expect_screen(worker, marker)
        text = job("message", assignment)["text"]
        received = (folder / role / "received").read_text()
        assert text in received, f"Incomplete delivery of {assignment}"
        assert f"Message ID: {assignment}" in text and "Action:" in text
        assert "start --assignment" not in text
        if role != "reviewer" or item == "implement.review":
            guide = "worker" if role == "coder" else role
            path = JOB_SCRIPT.parents[1] / "references" / "roles" / f"{guide}.md"
            assert path.read_text().strip() in text, f"Missing inline {guide} guide"
        ack = shlex.split(next(line for line in text.splitlines() if " ack --assignment " in line))
        assert ack[-3:] == ["ack", "--assignment", assignment]
        assert job("status")["active"][assignment]["started"] is False
        assert json.loads(command(ack, caller=worker)) == {"started": True}
        assert job("status")["active"][assignment]["started"] is True
        reply = shlex.split(text.splitlines()[-1])
        assert reply[-5:-1] == ["report", "--assignment", assignment, "--outcome-file"]
        return assignment, text, reply

    def review(item, artifact, evidence, assignment=None):
        if combined:
            job("record-review", item, "--artifact", artifact, "--evidence", evidence)
            return
        reviewer = workers["reviewer"]
        wait_state(reviewer, "idle")
        if not assignment:
            job("context", "reviewer", "--item", item, "--evidence", "Reviewer ready for this handoff")
        assignment, text, reply = receive_assignment(item, "reviewer", "REVIEW_REQUEST_RECEIVED", assignment)
        if item == "implement.review":
            assert "Candidate: abc123" in text and "unplanned edge cases" in text
        if item == "implement.integrate":
            assert f"Write scope: {folder / 'reviewer'}" in text
        Path(reply[-1]).write_text(f"{artifact} {evidence}\n")
        assert json.loads(command(reply, caller=reviewer))["message_id"] == f"{assignment}.report"
        job("resolve", assignment, "verified", "--artifact", artifact, "--evidence", evidence)

    blueprint = (folder if combined else folder / "designer") / "blueprint.md"
    blueprint.write_text("""## Architecture
Use the existing CLI entry point.
## Components
The parser owns option validation.
## Interfaces
Accept --limit as a positive integer.
## Implementation
Register --limit on the parser and pass it to the handler.
## Verification
Check that --limit 0 exits with status 2.
""")
    if combined:
        assert job("status")["ready"] == {}
        job("record-blueprint", "design", "--artifact", str(blueprint), "--evidence", "Verified local blueprint")
    else:
        assert job("status")["ready"] == {"design": ["designer"]}
        design, text, design_reply = receive_assignment("design", "designer", "DESIGN_TASK_RECEIVED")
        assert "Action: Return the blueprint" in text
        Path(design_reply[-1]).write_text(f"Artifact {blueprint}\n")
        delivered = json.loads(command(design_reply, caller=workers["designer"]))
        assert delivered["message_id"] == f"{design}.report"
        expect_screen(lead, "WORKER_OUTCOME_RECEIVED")
        assert delivered["message_id"].encode() in lead_received.read_bytes()
        assert json.loads(command(design_reply, caller=workers["designer"]))["turn"] == delivered["turn"]
        job("resolve", design, "verified", "--artifact", str(blueprint), "--evidence", "Verified blueprint contents")

    if combined:
        extra = folder / "extra.json"
        extra.write_text(json.dumps(dict(spec["outcomes"]["implement"], id="extra")))
        assert job("queue", "add", "--file", str(extra))["total"] == 2
        expect_screen(watcher, "extra")
        assert job("queue", "list")["remaining"] == 2
        assert job("status")["queue"]["state"] == "unfinished"
        assert job("queue", "remove", "extra", "--reason", "Narrowed scope")["total"] == 1
        assert job("server", "status")["terminal"] == watcher
    assert "implement.approve" not in job("item", "implement")["stages"].values()
    assert job("status")["ready"] == {"implement": ["coder"]}
    assert job("queue", "list")["queue"][0]["eligible"] == ["coder"]
    implementation, text, code_reply = receive_assignment("implement", "coder", "IMPLEMENTATION_TASK_RECEIVED")
    assert str(blueprint) in text and blueprint.read_text().strip() in text
    if combined:
        expect_screen(workers["coder"], "WORKER_RECONCILE_RECEIVED")
        reminder = (folder / "coder" / "received").read_bytes().split(b"Type: TEAM_SERVER_WORKER_RECONCILE", 1)[1]
        assert b"your assignment target and your to-do list from memory. Continue" in reminder
        assert b"job report" in reminder and b"BLOCKED to the lead" in reminder and b"Provider: Lead" in reminder
        deadline = time.monotonic() + 12
        received = folder / "coder" / "received"
        while received.read_bytes().count(b"Type: TEAM_SERVER_WORKER_RECONCILE") < 2:
            assert time.monotonic() < deadline, "No direct reminder after max_reminders"
            time.sleep(0.1)
        assert not lead_received.exists() or b"TEAM_SERVER_WORKER_RECOVERY" not in lead_received.read_bytes()
        wait_state(workers["coder"], "idle")
    Path(code_reply[-1]).write_text("READY\nContext: Review cache invalidation on rollback.\nCandidate: abc123\nChecks: unit tests passed\n")
    assert json.loads(command(code_reply, caller=workers["coder"]))["message_id"] == f"{implementation}.report"
    assert job("status", "--next")["reconcile"][implementation]["report"] == "sent"
    assert job("queue", "list")["queue"][0]["state"] == "reported"
    routed = job("review", implementation)
    assert routed["reviewer"] == spec["reviewer"] and routed["candidate"] == "abc123"
    assert ("local" if combined else "message_id") in routed, routed
    review("implement.review", "abc123", "Approved exact candidate abc123", routed.get("message_id"))
    review("implement.integrate", "def456", "Integrated abc123 at def456 and verified the result")
    expected = {"implement", "implement.review", "implement.integrate"}
    if not combined:
        expected.add("design")
    assert set(job("sync-checklist")["updated"]) == expected
    assert plan.read_text().count("- [x]") == (5 if combined else 4)
    assert job("queue", "check")["state"] == "finished"
    for role in workers:
        wait_state(workers[role], "idle")
        job("release", role)
    status = job("status", "--full")
    assert status["unbound_slots"] == ([] if combined else sorted(roles)), status
    assert status["queue"]["state"] == "finished"
    assert "worker_history" not in json.loads(manifest.with_suffix(".state.json").read_text())
    job("complete", "--evidence", "Verified synthetic implementation and integration at def456")
    assert wait_server("complete")["terminal"] == watcher
    assert hc("get", watcher)["state"] == "live"
    summary = job("efficiency")
    assert summary["accepted_outcomes"] == 1 and summary["wall_clock_ms"] > 0, summary
    assert summary["tokens"]["total"] is None, summary
    expect_screen(watcher, "1 hidden")
    hc("keys", watcher, "e")
    expect_screen(watcher, "Integrated 1")
    hc("keys", watcher, "q")
    expect_screen(watcher, "1 hidden")
    hc("keys", watcher, "f")
    expect_screen(watcher, "hide finished")
    assert "implement" in hc("read", "--json", "--lines", "0", watcher)["text"]
    assert "watchdog-job" not in hc("get", lead)["labels"]
    assert job("server", "shutdown")["state"] == "finished"
    if combined:
        reopened = job("server", "start")
        terminals.append(reopened["terminal"])
        assert reopened["state"] == "complete" and not reopened["ready"]
        assert hc("get", reopened["terminal"])["parent"] == lead
        assert "watchdog-job" not in hc("get", lead)["labels"]
        assert job("server", "shutdown")["state"] == "finished"
    print(json.dumps({"result": "passed", "designer": spec["designer"], "reviewer": spec["reviewer"],
                      "checks": ["design staffing", "verified blueprint delivered at dispatch",
                                 "inline role guides and direct assignment delivery", "generated reply", "item verification",
                                 "direct implementation", "candidate review", "integration", "idempotent checklist scaffold",
                                 "worker release", "job completion", "orchestrator label release",
                                 "Team Server pause and resume", "TUI inspection", "persistent dashboard"]}))


try:
    run()
    run_job_cli()
    run_job_cli(combined=True)
finally:
    for terminal in reversed(terminals):
        subprocess.run(["hc", "kill", terminal], env=env, capture_output=True, timeout=10)
        subprocess.run(["hc", "rm", terminal], env=env, capture_output=True, timeout=10)
    subprocess.run(["hc", "server", "stop"], env=env, capture_output=True, timeout=15)
