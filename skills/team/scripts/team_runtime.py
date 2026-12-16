"""Verified, local Herdr operations for the job CLI."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from team_server import (
    HC, QUIET_STATES, ROLE_LABEL, ROLE_NAME, TERMINAL_ID, AgentObservation, Config,
    DeliveryNotAttempted, core_id, hc_call, instance_lock, load_state, local_directories, read_decision,
    request_monitoring,
)

SUPERVISOR_LABEL = "watchdog-supervisor"
LAUNCH_LABEL = "watchdog-launch"
TERMINAL_NAME = re.compile(r"[a-z0-9_-]{1,32}")
SERVER_SCRIPT = Path(__file__).with_name("team_server.py").resolve()
WATCHDOG_EVENT = re.compile(r"^\d{2}:\d{2}:\d{2}\s+(Agents|Changes)\s", re.MULTILINE)


def discover_core() -> str:
    return core_id(hc_call(["server", "status", "--json"]))


def validate_terminal(ident):
    if not isinstance(ident, str) or not TERMINAL_ID.fullmatch(ident):
        raise ValueError(f"Expected a canonical local Herdr terminal ID, got {ident!r}")
    return ident


def terminal_status(terminal):
    status = terminal.get("status")
    word = status.get("state") if isinstance(status, dict) else status
    return word if isinstance(word, str) else None


def terminal_labels(terminal):
    labels = terminal.get("labels")
    if not isinstance(labels, dict):
        raise ValueError("Unsupported hc terminal labels")
    return labels


def launch_directory(terminal):
    cwd = terminal.get("cwd")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise RuntimeError(f"Launch directory unavailable for {terminal.get('address')}")
    return Path(cwd).resolve()


class Runtime:
    def __init__(self, config: Config, config_path: Path, job_file: Path | None = None):
        self.cfg = config
        self.config_path = Path(config_path).resolve()
        self.job_file = job_file
        self.client = HC(config)
        self.job_label, self.job_label_value = config.label.split("=", 1)
        if self.job_label in {ROLE_LABEL, SUPERVISOR_LABEL, LAUNCH_LABEL}:
            raise ValueError(f"Reserved Team Server job label: {self.job_label}")

    def _terminal(self, ident):
        validate_terminal(ident)
        # A terminal.get without a caller leaves child notifications pending.
        result = self.client.call(["connect", "--json"], request={
            "jsonrpc": "2.0", "id": 1, "method": "terminal.get", "params": {"terminal": ident},
        })
        if (not isinstance(result, dict) or result.get("address") != ident
                or result.get("state") not in {"live", "finished"}):
            raise ValueError(f"Unsupported hc terminal record for {ident}")
        return result

    def terminal(self, ident) -> dict:
        self.client.verify_core()
        return self._terminal(ident)

    def members(self) -> dict[str, AgentObservation]:
        return self.client.snapshot("")

    def _check_scope(self, *directories):
        if not local_directories(self.cfg.cwd_prefix, *directories):
            raise RuntimeError("Herdr terminals or working directories are outside the job scope")

    def verify_route(self, sender, recipient) -> tuple[dict, dict]:
        self.client.verify_core()
        source = self._terminal(sender)
        target = source if sender == recipient else self._terminal(recipient)
        self._check_scope(self.client.live_directory(source, sender),
                          self.client.live_directory(target, recipient))
        return source, target

    def send(self, sender, recipient, message, *, quiet=False) -> dict:
        try:
            _, target = self.verify_route(sender, recipient)
            status = terminal_status(target)
            if quiet and status not in QUIET_STATES:
                raise RuntimeError(f"Worker {recipient} must be idle or done (observed {status!r})")
            if status == "blocked":
                raise RuntimeError(f"Terminal {recipient} is blocked")
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            raise DeliveryNotAttempted(str(exc)) from exc

        # Herdr can require idle at delivery. A done worker is checked above.
        condition = ["--if", "idle"] if quiet and status == "idle" else []
        result = self.client.call(["send", "--json", *condition, recipient, message], caller=sender)
        if not isinstance(result, dict) or type(result.get("turn")) is not int:
            raise ValueError("Ambiguous hc send response. Inspect delivery before retrying")
        return result

    def _check_label_owner(self, terminal, *, require_label=False):
        labels = terminal_labels(terminal)
        value = labels.get(self.job_label)
        if value != self.job_label_value and (require_label or value is not None):
            raise RuntimeError(f"Terminal {terminal['address']} does not belong to this job run")
        return labels

    @staticmethod
    def _role_label(role):
        if (not isinstance(role, str) or not ROLE_NAME.fullmatch(role)
                or role in {"orchestrator", "workers"}):
            raise ValueError(f"Invalid worker role: {role!r}")
        return f"{ROLE_LABEL}={role}"

    def _worker_id(self, ident):
        validate_terminal(ident)
        if ident == self.cfg.orchestrator:
            raise ValueError("The orchestrator cannot be used as a worker")

    def label_worker(self, sender, terminal, role) -> None:
        self._worker_id(terminal)
        target = self.verify_route(sender, terminal)[1]
        labels = self._check_label_owner(target)
        if SUPERVISOR_LABEL in labels:
            raise ValueError("The Team Server cannot be used as a worker")
        self.client.call(["label", "--json", terminal, self.cfg.label, self._role_label(role)], caller=sender)

    def release_worker(self, sender, terminal) -> None:
        self._worker_id(terminal)
        if terminal in self.cfg.agents:
            raise RuntimeError(f"Update the Team Server configuration before releasing required agent {terminal}")
        self.client.verify_core()
        source = self._terminal(sender)
        source_directory = self.client.live_directory(source, sender)
        self._check_scope(source_directory)
        target = next((record for record in self.client.list_terminals()
                       if isinstance(record, dict) and record.get("address") == terminal), None)
        if target is None:
            return
        directory = (self.client.live_directory(target, terminal) if target["state"] == "live"
                     else launch_directory(target))
        self._check_scope(source_directory, directory)
        if self.job_label not in self._check_label_owner(target):
            return
        self.client.call(["label", "--json", terminal, f"{self.job_label}=", f"{ROLE_LABEL}=", f"{LAUNCH_LABEL}="],
                         caller=sender)

    def reset_worker(self, sender, terminal, command) -> None:
        self._worker_id(terminal)
        if command not in {"/new", "/clear"}:
            raise ValueError("Herdr worker reset must use /new or /clear")
        _, target = self.verify_route(sender, terminal)
        self._check_label_owner(target, require_label=True)
        if terminal_status(target) not in QUIET_STATES:
            raise RuntimeError(f"Worker {terminal} must be idle or done before resetting")
        self.client.call(["keys", "--json", terminal, *command, "enter"], caller=sender)

    def templates(self):
        """Expose the catalog without copying provider command lines into the job."""
        result = self.client.call(["templates", "--json"])
        if not isinstance(result, dict) or not isinstance(result.get("templates"), list):
            raise ValueError("Unsupported hc templates response")
        catalog = {}
        for row in result["templates"]:
            name = row.get("name") if isinstance(row, dict) else None
            if not isinstance(name, str) or not name or name in catalog:
                raise ValueError("Missing or duplicate Herdr template name")
            catalog[name] = row.get("description") or ""
        return catalog

    def interrupt_worker(self, sender, terminal, workspace):
        """Stop a turn. An interruption never resolves an assignment."""
        self._worker_id(terminal)
        _, target = self.verify_route(sender, terminal)
        self._check_label_owner(target, require_label=True)
        if self.client.live_directory(target, terminal) != workspace:
            raise ValueError(f"Worker {terminal} is outside its assigned workspace")
        if terminal_status(target) in QUIET_STATES:
            return "already quiet"
        if not terminal_status(target) and not target.get("stop"):
            # Herdr falls back to Ctrl+C on an unrecognized client, which may exit it.
            return "unknown"
        result = self.client.call(["interrupt", "--json", terminal], caller=sender)
        outcome = result.get("outcome") if isinstance(result, dict) else None
        if outcome not in ("stopped", "exited", "still_working", "unknown"):
            raise RuntimeError(f"Unconfirmed interruption of {terminal}. Inspect the terminal")
        return outcome

    def retire_worker(self, sender, terminal, workspace):
        """Only end a quiet process started by this job. Leave bound sessions alone."""
        self._worker_id(terminal)
        if terminal in self.cfg.agents:
            raise RuntimeError(f"Cannot retire required agent {terminal}")
        target = self.terminal(terminal)
        if target["state"] == "finished":
            return
        labels = self._check_label_owner(target, require_label=True)
        directory = self.client.live_directory(target, terminal)
        self._check_scope(directory, self.client.live_directory(self.terminal(sender), sender))
        if directory != workspace or terminal_status(target) not in QUIET_STATES:
            raise RuntimeError(f"Worker {terminal} must be idle or done in {workspace} before release")
        if LAUNCH_LABEL in labels and target.get("parent") == sender:
            result = self.client.call(["kill", "--json", terminal], caller=sender)
            if (not isinstance(result, dict) or result.get("address") != terminal
                    or result.get("state") != "finished"):
                raise RuntimeError(f"Could not confirm exit of {terminal}")

    def launch_worker(self, sender, name, cwd, argv, role, *, template=None) -> str:
        if not isinstance(name, str) or not TERMINAL_NAME.fullmatch(name):
            raise ValueError("Worker name must contain 1–32 lowercase letters, digits, hyphens, or underscores")
        if (not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(arg, str) for arg in argv)
                or not argv[0] or argv[0].startswith("-")):
            raise ValueError("An approved worker command is required")
        role_label = self._role_label(role)
        parent_cwd = self.client.live_directory(self.terminal(sender), sender)
        directory = Path(cwd).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError(f"Worker workspace must be a directory: {directory}")
        self._check_scope(parent_cwd, directory)
        launch_id = hashlib.sha256(json.dumps([sender, name, str(directory), list(argv), role]).encode()).hexdigest()
        for record in self.client.list_terminals():
            if (not isinstance(record, dict) or record.get("state") != "live"
                    or record.get("name") != name):
                continue
            ident = record.get("address")
            if not isinstance(ident, str) or not TERMINAL_ID.fullmatch(ident):
                continue
            labels = self._check_label_owner(record, require_label=True)
            if (record.get("parent") != sender or launch_directory(record) != directory
                    or (template and record.get("template") != template)
                    or labels.get(LAUNCH_LABEL) != launch_id or labels.get(ROLE_LABEL) != role):
                raise RuntimeError(f"Worker name {name} already belongs to terminal {ident}")
            self._check_scope(parent_cwd, self.client.live_directory(record, ident))
            return ident

        # Herdr appends the task to the template's generic parent-reporting instructions.
        if template:
            argv = [*argv, "Team session. Ignore template instructions to report to the parent. Never use hc send. "
                    "Wait for the assignment without sending a message. Use only its job report command at handoff."]
        # Suppress Herdr's automatic child notes.
        result = self.client.call(["run", "--bg", "--json", "--parent", sender, "--no-notify", "--cwd", str(directory),
                                   "--name", name, "--label", self.cfg.label, "--label", role_label,
                                   "--label", f"{LAUNCH_LABEL}={launch_id}", "--", *argv], caller=sender)
        if template and (not isinstance(result, dict) or result.get("template") != template):
            raise RuntimeError(f"Herdr did not confirm template {template}. Inspect terminal {name} before retrying")
        return self._launch_address(result)

    @staticmethod
    def _launch_address(result):
        if not isinstance(result, dict):
            raise ValueError("Unsupported hc run response")
        return validate_terminal(result.get("address"))

    def _server_invocation(self, record):
        argv = record.get("argv")
        if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
            return False
        return any(Path(script).name in {SERVER_SCRIPT.name, "hc_server.py", "hc_watchdog.py"} and verb == "run" and option == "--config"
                   and Path(path).is_absolute() and Path(path).resolve() == self.config_path
                   for script, verb, option, path in
                   zip(argv, argv[1:], argv[2:], argv[3:]))

    def _server_record(self):
        active = []
        history = []
        self.client.verify_core()
        for record in self.client.list_terminals():
            ident = record.get("address") if isinstance(record, dict) else None
            if not isinstance(ident, str) or not TERMINAL_ID.fullmatch(ident):
                continue
            labels = record.get("labels")
            run_id = labels.get(SUPERVISOR_LABEL) if isinstance(labels, dict) else None
            live = record.get("state") == "live"
            matches = self._server_invocation(record)
            if run_id == self.cfg.run_id and not matches and live:
                raise RuntimeError(f"Team Server {ident} uses a different config for this run")
            if not matches:
                continue
            argv = record["argv"]
            if live and self.job_file and "--job-file" in argv:
                index = argv.index("--job-file") + 1
                if index >= len(argv) or Path(argv[index]).resolve() != self.job_file:
                    raise RuntimeError(f"Team Server {ident} uses a different manifest")
            if run_id not in {None, self.cfg.run_id} or record.get("parent") not in {None, self.cfg.orchestrator}:
                if live:
                    raise RuntimeError(f"Team Server {ident} belongs to a different run or Herdr parent")
                continue
            if live:
                active.append(record)
            elif record.get("state") == "finished":
                history.append(record)
        if len(active) > 1:
            raise RuntimeError("Multiple live Team Server terminals share the same config")
        if active:
            return active[0]
        return max(history, key=lambda record: record.get("created_ms", 0), default=None)

    def _server_directory(self, record):
        ident = record["address"]
        directory = self.client.live_directory(record, ident, server=True)
        if self.cfg.cwd_prefix is not None:
            self._check_scope(directory)
        else:
            orchestrator = self._terminal(self.cfg.orchestrator)
            orchestrator_dir = (self.client.live_directory(orchestrator, self.cfg.orchestrator)
                                if orchestrator["state"] == "live" else launch_directory(orchestrator))
            self._check_scope(directory, orchestrator_dir)

    def _server_status(self, record):
        if record is None:
            return {"terminal": None, "state": "missing", "ready": False}
        ident = record["address"]
        if record["state"] == "finished":
            return {"terminal": ident, "state": "finished", "ready": False, "exit_code": record.get("exit_code")}
        foreground = record.get("foreground")
        if ((not isinstance(foreground, dict) or foreground.get("cwd") is None)
                and (self.cfg.cwd_prefix is None or not record.get("cwd"))):
            return {"terminal": ident, "state": "starting", "ready": False}
        self._server_directory(record)
        starting = {"terminal": ident, "state": "starting", "ready": False}
        if "--job-file" in record["argv"]:
            if record.get("parent") != self.cfg.orchestrator:
                return {**starting, "state": "parentless"}
            state = load_state(self.cfg)
            if state.get("terminal") != ident:
                return starting
            if state["outcome"] != "monitoring":
                return {**starting, "state": state["outcome"]}
            if not state.get("ready") or read_decision(self.cfg):
                return starting
        else:
            # Legacy monitors announced readiness through the terminal log.
            result = self.client.call(["read", "--json", "--lines", "100", ident])
            text = result.get("text") if isinstance(result, dict) else None
            if not isinstance(text, str):
                raise ValueError(f"Unsupported hc terminal read for {ident}")
            if not WATCHDOG_EVENT.search(text):
                return starting
        members = self.members()
        missing = [agent for agent in self.cfg.agents if members[agent].status in {None, "missing", "finished"}]
        result = {"terminal": ident, "state": "starting" if missing else "ready", "ready": not missing,
                  "unavailable_agents": missing}
        if "--job-file" in record["argv"] and state.get("steering"):
            result["steering"] = state["steering"]
        return result

    def server_status(self) -> dict:
        return self._server_status(self._server_record())

    def ensure_server(self) -> dict:
        existing = self._server_record()
        decision = read_decision(self.cfg)
        active = existing is not None and existing["state"] == "live"
        if active and "--job-file" in existing["argv"] and existing.get("parent") != self.cfg.orchestrator:
            raise RuntimeError("Team Server has no orchestrator parent. Run server shutdown, then server start")
        if decision and active:
            return self._server_status(existing)
        sender = self.cfg.orchestrator
        orchestrator = self.terminal(sender)
        directory = self.client.live_directory(orchestrator, sender)
        self._check_scope(directory)
        if not active:
            # A legacy launch can hold this lock even if its command is hidden by a shell wrapper.
            with instance_lock(self.cfg.state):
                pass
        if not decision and self._check_label_owner(orchestrator).get(self.job_label) != self.job_label_value:
            self.client.call(["label", "--json", sender, self.cfg.label], caller=sender)
        if active:
            status = self._server_status(existing)
            if status["state"] not in {"ready", "starting"}:
                request_monitoring(self.cfg, existing["address"], True)
                status["state"] = "starting"
            return status
        if not self.job_file:
            raise ValueError("A job manifest is required to start a Team Server")
        name = "team-" + hashlib.sha256(str(self.config_path).encode()).hexdigest()[:16]
        result = self.client.call(["run", "--bg", "--json", "--parent", sender, "--outlive-parent", "--no-notify",
                                   "--cwd", str(directory), "--name", name,
                                   "--label", f"{SUPERVISOR_LABEL}={self.cfg.run_id}", "--", "uv", "run",
                                   "--no-project", str(SERVER_SCRIPT), "run", "--config", str(self.config_path),
                                   "--job-file", str(self.job_file)], caller=sender)
        ident = self._launch_address(result)
        # PTY foreground metadata and the initial snapshot can arrive after hc run returns.
        return {"terminal": ident, "state": "starting", "ready": False}

    def pause_server(self) -> dict:
        record = self._server_record()
        if not record or record["state"] == "finished":
            return self._server_status(record)
        if "--job-file" not in record["argv"]:
            return self.shutdown_server()
        self._server_directory(record)
        request_monitoring(self.cfg, record["address"], False)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = self.server_status()
            if status["state"] not in {"ready", "starting"}:
                return status
            time.sleep(0.2)
        raise RuntimeError("Team Server has not acknowledged stop. Check server status")

    def shutdown_server(self) -> dict:
        record = self._server_record()
        if record is None or record["state"] == "finished":
            return self._server_status(record)
        self._server_directory(record)
        ident = record["address"]
        result = self.client.call(["kill", "--json", ident])
        if not isinstance(result, dict) or result.get("address") != ident or result.get("state") != "finished":
            raise RuntimeError(f"Stop outcome for Herdr Team Server {ident} could not be confirmed")
        return self._server_status(result)
