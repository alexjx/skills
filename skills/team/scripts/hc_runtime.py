"""Verified, local Herdr operations for the job CLI."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess

from hc_watchdog import (
    HC, QUIET_STATES, ROLE_LABEL, ROLE_NAME, TERMINAL_ID, AgentObservation, Config,
    DeliveryNotAttempted, core_id, hc_call, instance_lock, local_directories, read_decision,
)

SUPERVISOR_LABEL = "watchdog-supervisor"
LAUNCH_LABEL = "watchdog-launch"
TERMINAL_NAME = re.compile(r"[a-z0-9_-]{1,32}")
WATCHDOG_SCRIPT = Path(__file__).with_name("hc_watchdog.py").resolve()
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
    def __init__(self, config: Config, config_path: Path):
        self.cfg = config
        self.config_path = Path(config_path).resolve()
        self.client = HC(config)
        self.job_label, self.job_label_value = config.label.split("=", 1)
        if self.job_label in {ROLE_LABEL, SUPERVISOR_LABEL, LAUNCH_LABEL}:
            raise ValueError(f"Reserved watchdog job label: {self.job_label}")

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
            raise ValueError("The watchdog cannot be used as a worker")
        self.client.call(["label", "--json", terminal, self.cfg.label, self._role_label(role)], caller=sender)

    def release_worker(self, sender, terminal) -> None:
        self._worker_id(terminal)
        if terminal in self.cfg.agents:
            raise RuntimeError(f"Update the watchdog configuration before releasing required agent {terminal}")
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

    def launch_worker(self, sender, name, cwd, argv, role) -> str:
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
                    or labels.get(LAUNCH_LABEL) != launch_id or labels.get(ROLE_LABEL) != role):
                raise RuntimeError(f"Worker name {name} already belongs to terminal {ident}")
            self._check_scope(parent_cwd, self.client.live_directory(record, ident))
            return ident

        result = self.client.call(["run", "--bg", "--json", "--parent", sender, "--cwd", str(directory),
                                   "--name", name, "--label", self.cfg.label, "--label", role_label,
                                   "--label", f"{LAUNCH_LABEL}={launch_id}", "--", *argv], caller=sender)
        return self._launch_address(result)

    @staticmethod
    def _launch_address(result):
        if not isinstance(result, dict):
            raise ValueError("Unsupported hc run response")
        return validate_terminal(result.get("address"))

    def _watchdog_invocation(self, record):
        argv = record.get("argv")
        if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
            return False
        return any(Path(script).name == WATCHDOG_SCRIPT.name and verb == "run" and option == "--config"
                   and Path(path).is_absolute() and Path(path).resolve() == self.config_path
                   for script, verb, option, path in
                   zip(argv, argv[1:], argv[2:], argv[3:]))

    def _watchdog_record(self):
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
            matches = self._watchdog_invocation(record)
            if run_id == self.cfg.run_id and not matches and live:
                raise RuntimeError(f"Watchdog {ident} uses a different config for this run")
            if not matches:
                continue
            if run_id not in {None, self.cfg.run_id} or record.get("parent") not in {None, self.cfg.orchestrator}:
                if live:
                    raise RuntimeError(f"Watchdog {ident} belongs to a different run or Herdr parent")
                continue
            if live:
                active.append(record)
            elif record.get("state") == "finished":
                history.append(record)
        if len(active) > 1:
            raise RuntimeError("Multiple live watchdog terminals share the same config")
        if active:
            return active[0]
        return max(history, key=lambda record: record.get("created_ms", 0), default=None)

    def _watchdog_directory(self, record):
        ident = record["address"]
        directory = self.client.live_directory(record, ident)
        if self.cfg.cwd_prefix is not None:
            self._check_scope(directory)
        else:
            orchestrator = self._terminal(self.cfg.orchestrator)
            orchestrator_dir = (self.client.live_directory(orchestrator, self.cfg.orchestrator)
                                if orchestrator["state"] == "live" else launch_directory(orchestrator))
            self._check_scope(directory, orchestrator_dir)

    def _watchdog_status(self, record):
        if record is None:
            return {"terminal": None, "state": "missing", "ready": False}
        ident = record["address"]
        if record["state"] == "finished":
            return {"terminal": ident, "state": "finished", "ready": False, "exit_code": record.get("exit_code")}
        foreground = record.get("foreground")
        if not isinstance(foreground, dict) or foreground.get("cwd") is None:
            return {"terminal": ident, "state": "starting", "ready": False}
        self._watchdog_directory(record)
        result = self.client.call(["read", "--json", "--lines", "100", ident])
        text = result.get("text") if isinstance(result, dict) else None
        if not isinstance(text, str):
            raise ValueError(f"Unsupported hc terminal read for {ident}")
        if WATCHDOG_EVENT.search(text):
            members = self.members()
            missing = [agent for agent in self.cfg.agents if members[agent].status in {None, "missing", "finished"}]
            return {"terminal": ident, "state": "starting" if missing else "ready", "ready": not missing,
                    "unavailable_agents": missing}
        return {"terminal": ident, "state": "starting", "ready": False}

    def watchdog_status(self) -> dict:
        return self._watchdog_status(self._watchdog_record())

    def ensure_watchdog(self) -> dict:
        existing = self._watchdog_record()
        if decision := read_decision(self.cfg):
            if existing and existing["state"] == "live":
                return self._watchdog_status(existing)
            raise RuntimeError(f"The watchdog already recorded a {decision} decision")
        sender = self.cfg.orchestrator
        orchestrator = self.terminal(sender)
        directory = self.client.live_directory(orchestrator, sender)
        self._check_scope(directory)
        labels = self._check_label_owner(orchestrator)
        active = existing is not None and existing["state"] == "live"
        if not active:
            # A legacy launch can hold this lock even if its command is hidden by a shell wrapper.
            with instance_lock(self.cfg.state):
                pass
        if labels.get(self.job_label) != self.job_label_value:
            self.client.call(["label", "--json", sender, self.cfg.label], caller=sender)
        if active:
            return self._watchdog_status(existing)
        name = "watchdog-" + hashlib.sha256(str(self.config_path).encode()).hexdigest()[:16]
        result = self.client.call(["run", "--bg", "--json", "--parent", sender, "--outlive-parent", "--no-notify",
                                   "--cwd", str(directory), "--name", name,
                                   "--label", f"{SUPERVISOR_LABEL}={self.cfg.run_id}", "--", "uv", "run",
                                   "--no-project", str(WATCHDOG_SCRIPT), "run", "--config", str(self.config_path)],
                                  caller=sender)
        ident = self._launch_address(result)
        # PTY foreground metadata and the initial snapshot can arrive after hc run returns.
        return {"terminal": ident, "state": "starting", "ready": False}

    def stop_watchdog(self) -> dict:
        record = self._watchdog_record()
        if record is None or record["state"] == "finished":
            return self._watchdog_status(record)
        self._watchdog_directory(record)
        ident = record["address"]
        result = self.client.call(["kill", "--json", ident], caller=self.cfg.orchestrator)
        if not isinstance(result, dict) or result.get("address") != ident or result.get("state") != "finished":
            raise RuntimeError(f"Stop outcome for Herdr watchdog {ident} could not be confirmed")
        return self._watchdog_status(result)
