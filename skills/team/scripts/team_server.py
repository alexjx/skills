#!/usr/bin/env -S uv run
"""Per-job Team Server for local Herdr monitoring and a read-only dashboard."""
from __future__ import annotations

import argparse
from collections import defaultdict
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time

QUIET_STATES = {"idle", "done"}
INACTIVE_STATES = QUIET_STATES | {"finished"}
WORKING_STATES = {"working"}
NOTIFIABLE_STATES = QUIET_STATES | WORKING_STATES
TERMINAL_ID = re.compile(r"t[0-9a-z]+")
ROLE_LABEL = "watchdog-role"
ROLE_NAME = re.compile(r"[a-z][a-z0-9_-]*")
DEFAULT_COMMAND_TIMEOUT = 75
ASSIGNMENT_REMINDER_RESET_SECONDS = 30 * 60
DEFAULT_ORCHESTRATOR_WORKING_SECONDS = 10 * 60
PREVIOUS_ORCHESTRATOR_WORKING_SECONDS = 30 * 60
ORCHESTRATOR_HISTORY_LINES = 100
RECENT_ORCHESTRATOR_MESSAGES = 3
_dashboard = None


class DeliveryNotAttempted(RuntimeError):
    """Herdr did not reach the point of typing the reminder."""


@dataclasses.dataclass(frozen=True)
class AgentObservation:
    status: str | None
    role: str = "worker"
    since_ms: int | None = None
    quiet_status: str | None = dataclasses.field(default=None, compare=False)


def present(method, *args):
    """A broken console must not interrupt a supervisor transition."""
    global _dashboard
    try:
        if _dashboard is not None and _dashboard.active:
            getattr(_dashboard, method)(*args)
            return True
    except Exception:
        _dashboard = None
    return False


def emit(label, message, *, rows=()):
    if present("notice", f"{label}  {message}"):
        return
    width = max(40, min(96, shutil.get_terminal_size(fallback=(96, 24)).columns))
    prefix = f"{time.strftime('%H:%M:%S')}  {label:<8}  "
    indent = " " * len(prefix)
    wrapper = textwrap.TextWrapper(width=width, break_long_words=False, break_on_hyphens=False)
    wrapper.initial_indent = prefix
    wrapper.subsequent_indent = indent
    lines = wrapper.wrap(message)
    label_width = min(max((len(name) for name, _ in rows), default=0), width - len(indent) - 8)
    for name, ids in rows:
        if len(name) > label_width:
            wrapper.initial_indent = wrapper.subsequent_indent = indent
            lines.extend(wrapper.wrap(name))
            name = ""
        wrapper.initial_indent = f"{indent}{name:<{label_width}}  "
        wrapper.subsequent_indent = " " * len(wrapper.initial_indent)
        lines.extend(wrapper.wrap(" ".join(ids)))
    print(*lines, sep="\n", flush=True)


def log_agents(snapshot, previous, orchestrator):
    leader_state = snapshot[orchestrator].status or "unknown"
    by_role = defaultdict(list)
    groups = defaultdict(list)
    for ident in sorted(snapshot.keys() - {orchestrator}, key=lambda ident: (len(ident), ident)):
        agent = snapshot[ident]
        by_role[agent.role].append(agent.status)
        if previous is None or previous.get(ident) != agent:
            groups[f"{agent.role} {agent.status or 'unknown'}"].append(ident)
    if previous is not None:
        removed = previous.keys() - snapshot.keys() - {orchestrator}
        for ident in sorted(removed, key=lambda ident: (len(ident), ident)):
            groups[f"{previous[ident].role} removed"].append(ident)

    counts = []
    for role, statuses in sorted(by_role.items()):
        name = "workers" if role == "worker" else role
        inactive = sum(status in INACTIVE_STATES for status in statuses)
        counts.append(f"{name} {inactive} / {len(statuses)}")
    summary = " | ".join([f"{orchestrator} (orchestrator) {leader_state}", *(counts or ["workers 0 / 0"])])
    emit("Agents" if previous is None else "Changes", summary, rows=sorted(groups.items()))


def atomic_text(path: Path, text, *, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            if mode is not None:
                os.fchmod(stream.fileno(), mode)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def atomic_json(path: Path, value):
    atomic_text(path, json.dumps(value, allow_nan=False) + "\n")


@dataclasses.dataclass(frozen=True)
class Config:
    run_id: str
    core_id: str
    orchestrator: str
    agents: list[str]
    label: str
    plan: Path
    completion: Path
    state: Path
    poll_seconds: float = 10
    idle_seconds: float = 60
    cooldown_seconds: float = 300
    command_timeout: float = DEFAULT_COMMAND_TIMEOUT
    max_reminders: int = 3
    max_runtime_seconds: float = 86400
    cwd_prefix: Path | None = None
    orchestrator_working_seconds: float = DEFAULT_ORCHESTRATOR_WORKING_SECONDS

    @classmethod
    def load(cls, path):
        raw = json.loads(Path(path).read_text())
        if not isinstance(raw, dict):
            raise ValueError("Config must be an object")
        allowed = {f.name for f in dataclasses.fields(cls)}
        if raw.keys() - allowed:
            raise ValueError("Unknown config fields")
        for key in ["run_id", "core_id", "orchestrator", "label"]:
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise ValueError(f"Missing or invalid {key}")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", raw["run_id"]):
            raise ValueError("run_id must be a unique simple token")
        agents = raw.get("agents")
        if not isinstance(agents, list) or not agents:
            raise ValueError("agents must be a nonempty list of unique local terminal IDs")
        if any(not isinstance(a, str) or not TERMINAL_ID.fullmatch(a) for a in agents):
            raise ValueError("PoC supports local canonical tN terminal IDs only")
        if len(set(agents)) != len(agents):
            raise ValueError("Duplicate required agents")
        if raw["orchestrator"] not in agents:
            raise ValueError("orchestrator must be in required agents")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+=[A-Za-z0-9_.-]+", raw["label"]):
            raise ValueError("label must be key=value")
        paths = []
        for key in ["plan", "completion", "state"]:
            value = raw.get(key)
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise ValueError(f"{key} must be an absolute path")
            raw[key] = Path(value).resolve()
            paths.append(raw[key])
        if len(set(paths + [Path(path).resolve()])) != 4:
            raise ValueError("Config, plan, completion, state must be distinct files")
        if (prefix := raw.get("cwd_prefix")) is not None:
            if not isinstance(prefix, str) or not Path(prefix).is_absolute():
                raise ValueError("cwd_prefix must be an absolute directory path")
            raw["cwd_prefix"] = Path(prefix).resolve()
        cfg = cls(**raw)
        for key in ["poll_seconds", "idle_seconds", "cooldown_seconds",
                    "command_timeout", "max_runtime_seconds", "orchestrator_working_seconds"]:
            value = getattr(cfg, key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{key} must be finite and positive")
        if cfg.idle_seconds < cfg.poll_seconds * 2:
            raise ValueError("idle_seconds must allow at least three observations")
        if type(cfg.max_reminders) is not int or cfg.max_reminders < 1:
            raise ValueError("max_reminders must be a positive integer")
        if cfg.max_runtime_seconds < cfg.idle_seconds:
            raise ValueError("max_runtime_seconds is shorter than idle_seconds")
        return cfg

    def fingerprint(self, *, omit_working_threshold=False):
        raw = dataclasses.asdict(self)
        if self.cwd_prefix is None:
            del raw["cwd_prefix"]  # Preserve state for configs that predate this option.
        if omit_working_threshold:
            del raw["orchestrator_working_seconds"]
        return hashlib.sha256(json.dumps(raw, default=str, sort_keys=True).encode()).hexdigest()


def checklist_entries(text):
    fence = None
    for index, line in enumerate(text.splitlines()):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            marker = match[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is None:
            match = re.match(r"^\s*[-*+]\s+\[([ xX])\](?:\s|$)", line)
            if match:
                yield index, match.start(1), match[1].lower() == "x"


def checklist_status(text):
    return [checked for _, _, checked in checklist_entries(text)]


def checked_plan(path):
    data = path.read_bytes()
    tasks = checklist_status(data.decode("utf-8"))
    if not tasks or not all(tasks):
        raise ValueError("Plan must contain a nonempty, fully checked Markdown checklist")
    return hashlib.sha256(data).hexdigest()


def write_decision(cfg, outcome, evidence, *, review=None):
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Nonempty decision evidence is required")
    decision = {"run_id": cfg.run_id, "status": outcome, "evidence": evidence.strip()}
    if review is not None:
        decision["review"] = review
    if outcome == "complete":
        decision["plan_sha256"] = checked_plan(cfg.plan)
    atomic_json(cfg.completion, decision)


def read_decision(cfg):
    try:
        data = json.loads(cfg.completion.read_text())
        if (not isinstance(data, dict) or data.get("run_id") != cfg.run_id
                or not isinstance(data.get("evidence"), str) or not data["evidence"].strip()):
            return None
        if data.get("status") == "blocked":
            return "blocked"
        if data.get("status") == "complete" and data.get("plan_sha256") == checked_plan(cfg.plan):
            return "complete"
    except (OSError, ValueError, UnicodeError):
        return None
    return None


def request_monitoring(cfg, terminal, enabled):
    """Signal just the current server. A replacement never inherits this request."""
    atomic_json(cfg.state.with_suffix(".control.json"),
                {"run_id": cfg.run_id, "terminal": terminal, "enabled": enabled})


def take_request(cfg, terminal):
    path = cfg.state.with_suffix(".control.json")
    try:
        request = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return None
    if (isinstance(request, dict) and request.get("run_id") == cfg.run_id
            and request.get("terminal") == terminal and type(request.get("enabled")) is bool):
        path.unlink(missing_ok=True)
        return request["enabled"]
    return None


def clear_block(cfg):
    if read_decision(cfg) != "blocked":
        raise ValueError("No blocked decision for this run")
    try:
        with instance_lock(cfg.state):
            cfg.completion.unlink()
    except RuntimeError:
        # A live Team Server keeps the instance lock while the dashboard is open.
        # Wait for its acknowledgement before removing the decision it observes.
        state = load_state(cfg)
        if not state.get("terminal") or state["outcome"] != "blocked":
            raise ValueError("Wait for the Team Server to acknowledge the block") from None
        cfg.completion.unlink()


@contextlib.contextmanager
def instance_lock(state, *, owner="watchdog", wait=False):
    state.parent.mkdir(parents=True, exist_ok=True)
    with Path(str(state) + ".lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"Another {owner} owns this state file") from exc
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def binding():
    return {k: os.environ.get(k, "") for k in ["HC_SESSION", "HC_SOCKET", "XDG_RUNTIME_DIR", "XDG_DATA_HOME"]}


def load_state(cfg):
    initial = {"version": 1, "config": cfg.fingerprint(), "binding": binding(),
               "pending": False, "reminders": 0, "idle_attempts": 0, "last_sent_wall": 0, "outcome": "monitoring",
               "working_reminder_attempted": False, "working_reminders": 0,
               "worker_error_alerted": [], "worker_error_reminders": 0}
    if not cfg.state.exists():
        return initial
    data = json.loads(cfg.state.read_text())
    fingerprints = [initial["config"]]
    # Older state omitted the working threshold when it was the 30-minute default.
    if cfg.orchestrator_working_seconds in {DEFAULT_ORCHESTRATOR_WORKING_SECONDS,
                                           PREVIOUS_ORCHESTRATOR_WORKING_SECONDS}:
        fingerprints.append(cfg.fingerprint(omit_working_threshold=True))
    if (not isinstance(data, dict) or data.get("config") not in fingerprints
            or any(data.get(k) != initial[k] for k in ["version", "binding"])):
        raise ValueError("State belongs to a different config or hc session; use a new state file")
    data["config"] = initial["config"]
    data.setdefault("idle_attempts", 0)
    data.setdefault("working_reminder_attempted", False)
    data.setdefault("working_reminders", 0)
    alerted = data.setdefault("worker_error_alerted", [])
    data.setdefault("worker_error_reminders", 0)
    if (type(data.get("pending")) is not bool or type(data.get("reminders")) is not int
            or data["reminders"] < 0 or type(data["idle_attempts"]) is not int or data["idle_attempts"] < 0
            or not isinstance(data.get("last_sent_wall"), (int, float))
            or not math.isfinite(data["last_sent_wall"])
            or type(data["working_reminder_attempted"]) is not bool
            or type(data["working_reminders"]) is not int or data["working_reminders"] < 0
            or not isinstance(alerted, list)
            or any(not isinstance(ident, str) or not TERMINAL_ID.fullmatch(ident) for ident in alerted)
            or type(data["worker_error_reminders"]) is not int or data["worker_error_reminders"] < 0):
        raise ValueError("Invalid Team Server state")
    return data


class StatusGate:
    def __init__(self, duration, poll, states):
        self.duration, self.poll, self.states = duration, poll, states
        self.reset()

    def reset(self):
        self.since = self.previous = None
        self.members = None

    def observe(self, snapshot, now):
        members = frozenset(snapshot)
        if not snapshot or any(s not in self.states for s in snapshot.values()):
            self.reset()
            return False
        if (self.since is None or members != self.members or self.previous is None
                or now < self.previous or now - self.previous > self.poll * 2.5):
            self.since = now
        self.previous, self.members = now, members
        return now - self.since >= self.duration


def hc_call(args, *, timeout=DEFAULT_COMMAND_TIMEOUT, request=None, caller=None):
    input_text = json.dumps(request) + "\n" if request is not None else None
    env = {**os.environ, "HC_TERMINAL_ID": caller} if caller is not None else None
    try:
        result = subprocess.run(["hc", *args], input=input_text, capture_output=True, text=True,
                                timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired as exc:
        raise subprocess.TimeoutExpired(f"hc {args[0]}", exc.timeout) from exc
    if result.returncode:
        stderr = result.stderr.strip()
        try:
            error = json.loads(stderr)["error"]
            detail = str(error["message"])
            if hint := error.get("hint"):
                detail += f" | {hint}"
        except (ValueError, TypeError, KeyError):
            detail = stderr
        detail = f"hc {args[0]} exited {result.returncode} | {detail[:1000]}"
        if args[0] == "send" and result.returncode in {3, 9, 10, 11}:
            # herdr-core rejects missing, blocked, mismatched, and finished targets before typing.
            raise DeliveryNotAttempted(detail)
        raise RuntimeError(detail)
    response = json.loads(result.stdout)
    if request is None:
        return response
    if isinstance(response, dict) and response.get("id") == request["id"]:
        if "result" in response:
            return response["result"]
        error = response.get("error")
        if isinstance(error, dict) and error.get("message"):
            raise RuntimeError(f"{request['method']} failed | {error['message']}")
    raise ValueError(f"Unsupported hc response for {request['method']}")


def core_id(server):
    core = server.get("core") if isinstance(server, dict) else None
    ident = core.get("id") if isinstance(core, dict) else None
    if not isinstance(ident, str) or not ident:
        raise RuntimeError("hc core identity changed or is unavailable")
    return ident


def local_directories(prefix, *directories):
    if prefix is None:
        return all(directory == directories[0] for directory in directories)
    return all(directory.is_relative_to(prefix) for directory in directories)


class HC:
    def __init__(self, cfg):
        self.cfg = cfg
        self.versions = {}
        self.roles = {}

    def call(self, args, *, request=None, caller=None):
        return hc_call(args, timeout=self.cfg.command_timeout, request=request, caller=caller)

    def verify_core(self):
        if core_id(self.call(["server", "status", "--json"])) != self.cfg.core_id:
            raise RuntimeError("hc core identity changed or is unavailable")

    def release_orchestrator(self):
        # Standalone watchdogs can monitor a pre-existing shared label.
        if self.cfg.label != f"watchdog-job={self.cfg.run_id}":
            return
        self.verify_core()
        owner = self.cfg.orchestrator
        members = self.list_terminals(labels={"watchdog-job": self.cfg.run_id})
        if any(entry["address"] == owner and entry["state"] == "live" for entry in members):
            self.call(["label", "--json", owner, "watchdog-job="])

    def observed_role(self, ident, labels):
        if ident == self.cfg.orchestrator:
            return "orchestrator"
        role = labels.get(ROLE_LABEL) if isinstance(labels, dict) else None
        if isinstance(role, str) and ROLE_NAME.fullmatch(role) and role not in {"orchestrator", "workers"}:
            return role
        return "worker"

    def snapshot(self, self_id):
        self.verify_core()
        # hc ls omits terminal labels. Fetch the full records in one request.
        key, value = self.cfg.label.split("=", 1)
        snapshot = {}
        for entry in self.list_terminals(labels={key: value}):
            ident = entry.get("address") if isinstance(entry, dict) else None
            if not isinstance(ident, str) or not TERMINAL_ID.fullmatch(ident):
                raise ValueError("Invalid hc terminal record")
            if ident == self_id:
                continue
            if ident in snapshot:
                raise ValueError("Duplicate hc terminal ID")
            quiet_status = None
            if entry.get("state") == "live":
                status = entry.get("status")
                word = status.get("state") if isinstance(status, dict) else status if isinstance(status, str) else None
                version = (entry.get("created_ms"), entry.get("turn"), entry.get("status_ms"))
                changed = ident in self.versions and self.versions[ident] != version
                self.versions[ident] = version
                since_ms = entry.get("status_ms") if word else None
                if changed and word in QUIET_STATES:
                    # Preserve the actual state for display during the monitor's
                    # one-poll activity signal.
                    quiet_status = word
                    word = "changed"
            else:
                self.versions.pop(ident, None)
                word = "finished" if entry.get("state") == "finished" else None
                since_ms = entry.get("finished_ms") if word else None
            snapshot[ident] = AgentObservation(word, self.observed_role(ident, entry.get("labels")),
                                               since_ms, quiet_status)
        for ident in self.cfg.agents:
            if ident not in snapshot:
                role = self.roles.get(ident) or self.observed_role(ident, None)
                snapshot[ident] = AgentObservation("missing", role)
        self.roles = {ident: agent.role for ident, agent in snapshot.items()}
        return snapshot

    def list_terminals(self, *, labels=None):
        data = self.call(["connect", "--json"], request={
            "jsonrpc": "2.0", "id": 1, "method": "terminal.list",
            "params": {"all": True, "labels": labels or {}},
        })
        if not isinstance(data, dict) or not isinstance(data.get("terminals"), list):
            raise ValueError("Unsupported hc terminal list")
        return data["terminals"]

    def live_directory(self, terminal, expected_id, *, server=False):
        if (not isinstance(terminal, dict) or terminal.get("address") != expected_id
                or terminal.get("state") != "live"):
            raise RuntimeError(f"Unable to verify live hc terminal {expected_id}")
        foreground = terminal.get("foreground")
        cwd = foreground.get("cwd") if isinstance(foreground, dict) else None
        # Herdr's top-level cwd is the launch directory. It can corroborate
        # the project scope for the orchestrator or server, never a worker checkout.
        project = self.cfg.cwd_prefix
        if (cwd is None and (foreground is None or isinstance(foreground, dict))
                and project is not None and (server or expected_id == self.cfg.orchestrator)):
            launch = terminal.get("cwd")
            if isinstance(launch, str) and Path(launch).is_absolute():
                if not Path(launch).resolve().is_relative_to(project):
                    raise RuntimeError(f"Launch directory for {expected_id} is outside the job scope")
                return project
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            raise RuntimeError(f"Current working directory unavailable for {expected_id}")
        return Path(cwd).resolve()

    def has_recent_hc_message(self):
        result = self.call(["read", "--json", "--lines", str(ORCHESTRATOR_HISTORY_LINES),
                            self.cfg.orchestrator])
        if not isinstance(result, dict) or not isinstance(result.get("text"), str):
            raise ValueError("Unsupported hc terminal read")

        prompts = 0
        for line in reversed(result["text"].splitlines()):
            message = line.lstrip()
            if message.startswith(("›", "❯")):
                message = message[1:].lstrip()
                if message:
                    prompts += 1
            if message.startswith("<hc"):
                return True
            if prompts == RECENT_ORCHESTRATOR_MESSAGES:
                break
        return False

    def send(self, message, *, statuses=QUIET_STATES, before_send=None, worker=None):
        try:
            route = self.delivery_route(statuses, worker)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            raise DeliveryNotAttempted(str(exc)) from exc
        if before_send:
            before_send()
        return self.call(["send", "--json", *route, message])

    def delivery_route(self, statuses, worker=None):
        self.verify_core()
        self_id = os.environ.get("HC_TERMINAL_ID", "")
        if not TERMINAL_ID.fullmatch(self_id):
            raise RuntimeError("Unable to verify local Team Server terminal ID")
        sender = self.call(["get", "--json", self_id])
        sender_cwd = self.live_directory(sender, self_id, server=True)
        recipient = worker.terminal if worker else self.cfg.orchestrator
        target = self.call(["get", "--json", recipient])
        target_cwd = self.live_directory(target, recipient)
        if not local_directories(self.cfg.cwd_prefix, sender_cwd, target_cwd):
            owner = "Team Server" if _dashboard is not None else "watchdog"
            raise RuntimeError(f"Recipient {recipient} is outside the {owner}'s directory scope")
        if worker:
            key, value = self.cfg.label.split("=", 1)
            labels = target.get("labels")
            if (target_cwd != worker.workspace or not isinstance(labels, dict)
                    or labels.get(key) != value or labels.get(ROLE_LABEL) != "coder"):
                raise RuntimeError("Worker workspace or assignment labels changed")
        status = target.get("status")
        word = status.get("state") if isinstance(status, dict) else status
        if word not in statuses:
            raise RuntimeError(f"Recipient status {word!r} does not allow this reminder")
        # hc supports --if idle/working. For done, rely on the live status check above.
        condition = ["--if", word] if word != "done" else []
        return [*condition, recipient]


def work_blocked(job):
    """An explicit stage block silences steering only if it stops all remaining work."""
    if not job.blocked or job.active() or job.state.get("revisions"):
        return False
    roots = job.dependency_roots()
    return bool(roots) and all(ident in job.blocked for ident in roots)


@dataclasses.dataclass(frozen=True)
class OpenAssignment:
    assignment: str
    item: str
    name: str
    terminal: str
    workspace: Path
    role: str
    started: bool
    ack_required: bool = False


def open_assignments(job):
    from team_protocol import parse_message
    for ident, record in job.assignments.items():
        if ("resolution" in record or "report" in record or "brief" not in record
                or record.get("delivery") not in {"sent", "observed"}):
            continue
        name, item = record["worker"], record["item"]
        if (name in job.state.get("draining", {}) or name in job.state.get("retired", {})
                or item in job.blocked or job.suspended(item)):
            continue
        recipient = parse_message(record["text"]).recipient
        if (recipient == job.endpoint(name)
                and record["workspace"] == str(job.spec.slots[name].workspace)):
            ack_required = bool(record.get("ack_required"))
            started = record.get("started") or (record.get("direct") and not ack_required)
            yield OpenAssignment(ident, item, name, recipient.terminal, Path(record["workspace"]),
                                 recipient.role, bool(started), ack_required)


@dataclasses.dataclass(frozen=True)
class Steering:
    mode: str = "enabled"
    hint: str = ""
    actionable: bool = False
    run: str | None = None
    workers: tuple[OpenAssignment, ...] = ()


def queue_hint(job_file, snapshot):
    """A live roster alone never creates a reason to steer the orchestrator."""
    if not job_file:
        return Steering()
    from team_job import Job
    from team_queue import queue_summary, stage_action
    try:
        job = Job(job_file)
        run = job.state.get("queue_run")
        if not run:
            return Steering("standby")
        if work_blocked(job):
            return Steering("blocked")
        workers = tuple(open_assignments(job))
        if snapshot.get(job.spec.config.orchestrator, AgentObservation(None)).status not in QUIET_STATES:
            return Steering(workers=workers, run=run)
        rows = job.queue(snapshot)
        stage = stage_action(job, snapshot)
    except (ValueError, OSError, LookupError, TypeError, AttributeError):
        # Never infer unattended work from a partial manifest. Retry on the next poll.
        return Steering("waiting for job data")
    actions = [stage] if stage else []
    for record in job.active():
        if record.get("report"):
            actions.insert(0, f"Reconcile report for {record['item']}.")
            break
        if record["delivery"] in {"rejected", "uncertain"}:
            actions.insert(0, f"Inspect {record['delivery']} assignment delivery for {record['item']} before retrying.")
            break
    for row in rows:
        if row["eligible"]:
            actions.append(f"Dispatch {row['item']} to an eligible worker such as {row['eligible'][0]}.")
            break
    if actions:
        return Steering(workers=workers, run=run, hint=" ".join(actions), actionable=True)
    counts = queue_summary(job, rows)
    if counts["remaining"]:
        return Steering(workers=workers, run=run,
                        hint=f"{counts['remaining']} unfinished. Check {counts['first_unfinished']}.")
    if rows:
        return Steering(workers=workers, run=run, hint="All queue entries are finished. Check remaining acceptance and cleanup.")
    return Steering(workers=workers, run=run)


class Engine:
    def __init__(self, cfg, terminal=None, *, job_file=None):
        self.job_file = job_file
        self.cfg = cfg
        self.client = HC(cfg)
        self.state = load_state(cfg)
        if terminal:
            self.state.update(terminal=terminal, ready=False)
        else:
            self.state.pop("terminal", None)
            self.state.pop("ready", None)
        if not terminal or self.state["outcome"] != "complete" or read_decision(cfg) != "complete":
            self.state["outcome"] = "monitoring"
        self.assignment_gates = {}
        self.idle_gate = StatusGate(cfg.idle_seconds, cfg.poll_seconds, INACTIVE_STATES)
        self.working_gate = StatusGate(cfg.orchestrator_working_seconds, cfg.poll_seconds, WORKING_STATES)
        # A restart never restores a partially observed interval.
        self.cooldown_until = None
        self.idle_suppression = None

    def save(self):
        if self.state["outcome"] != "monitoring" and "ready" in self.state:
            self.state["ready"] = False
            self.state["steering"] = self.state["outcome"]
        atomic_json(self.cfg.state, self.state)

    def finish_if_decided(self):
        outcome = read_decision(self.cfg)
        if outcome:
            self.state["outcome"] = outcome
            if outcome == "complete" and self.state.get("terminal"):
                # Release ownership before advertising completion to the next job.
                try:
                    self.client.release_orchestrator()
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    emit("Release failed", str(exc))
            self.save()
            emit(outcome.capitalize(), self.cfg.run_id)
        return outcome

    def step(self, snapshot, now, send, *, steering=Steering()):
        if outcome := self.finish_if_decided():
            return outcome
        orchestrator_status = snapshot.get(self.cfg.orchestrator)
        if orchestrator_status == "finished":
            self.state["outcome"] = "orchestrator_finished"
            self.save()
            emit("Stopped", f"Orchestrator {self.cfg.orchestrator} exited before a job decision")
            return "orchestrator_finished"
        if self.state.get("terminal"):
            if (self.state.get("steering") != steering.mode or self.state.get("queue_run") != steering.run):
                self.assignment_gates.clear()
                self.state["queue_run"] = steering.run
                self.state["steering"] = steering.mode
                self.state["working_reminder_attempted"] = False
                self.idle_gate.reset()
                self.working_gate.reset()
                self.save()
            if steering.mode != "enabled":
                return "monitoring"
        if self.cooldown_until is None:
            remaining = max(0, self.cfg.cooldown_seconds - (time.time() - self.state["last_sent_wall"]))
            self.cooldown_until = now + remaining if self.state["reminders"] else now
        resumed = self.state["pending"] and orchestrator_status in {"working", "changed"}
        budget_reset = self.state["idle_attempts"] and (
            orchestrator_status == "working" or (not steering.actionable and "working" in snapshot.values()))
        if budget_reset:
            self.state["idle_attempts"] = 0
        if resumed:
            self.state["pending"] = False
        if resumed or budget_reset:
            self.save()
        if resumed:
            emit("Activity", f"Orchestrator {self.cfg.orchestrator} resumed after the idle reminder")
        # A busy teammate does not prevent the lead from using other idle capacity.
        idle_snapshot = {self.cfg.orchestrator: orchestrator_status} if steering.actionable else snapshot
        ready = self.idle_gate.observe(idle_snapshot, now)
        working_ready = self.working_gate.observe({self.cfg.orchestrator: orchestrator_status}, now)
        if self.notify_worker_errors(snapshot, send):
            return "sent"
        if self.job_file and self.reconcile_assignments(steering, snapshot, now, send):
            self.idle_gate.reset()
            return "sent"
        if working_ready and not self.state["working_reminder_attempted"]:
            if self.client.has_recent_hc_message():
                return "monitoring"
            return self.remind_working(send)
        if (self.state["working_reminder_attempted"]
                and orchestrator_status in {"idle", "done", "changed", "blocked", "error"}):
            self.state["working_reminder_attempted"] = False
            self.save()
        if not ready:
            self.idle_suppression = None
            return "monitoring"
        if self.state["pending"]:
            reason = "awaiting_orchestrator_activity"
        elif self.state["idle_attempts"] >= self.cfg.max_reminders:
            reason = "idle_attempt_limit"
        elif now < self.cooldown_until:
            reason = "cooldown"
        else:
            reason = None
        if reason != self.idle_suppression:
            self.idle_suppression = reason
            if reason == "awaiting_orchestrator_activity":
                emit("Waiting", "Watching for orchestrator activity after uncertain delivery")
            elif reason == "idle_attempt_limit":
                emit("Waiting", f"Idle reminder limit reached ({self.state['idle_attempts']} attempts)")
            elif reason == "cooldown":
                emit("Waiting", f"Idle reminder cooldown ({math.ceil(self.cooldown_until - now)}s left)")
        if reason:
            return "monitoring"
        number = self.state["reminders"] + 1
        workers = ", ".join(sorted(ident for ident in snapshot if ident != self.cfg.orchestrator)) or "none"
        exited = ", ".join(sorted(ident for ident, state in snapshot.items() if state == "finished")) or "none"
        body = (f"Workers: {workers}. Exited workers: {exited}.\n"
                "Reconcile reports and checkpoints. Resolve blockers, dispatch eligible work and "
                "finish local tasks. Verify the result before recording completion.")
        if steering.hint:
            body = steering.hint + "\n\n" + body
        # Persist intent BEFORE sending: a crash/timeout cannot cause an automatic duplicate.
        previous = self.state.copy()
        previous_cooldown = self.cooldown_until
        self.state.update(pending=True, reminders=number, idle_attempts=self.state["idle_attempts"] + 1,
                          last_sent_wall=time.time(), outcome="monitoring")
        self.save()
        self.cooldown_until = now + self.cfg.cooldown_seconds
        self.idle_gate.reset()
        try:
            outcome = self.send_reminder(send, "WATCHDOG_RECONCILE", "Reconcile idle job", number, body)
        except DeliveryNotAttempted:
            # Require a new idle interval, but only charge possible deliveries.
            self.state = previous
            self.cooldown_until = previous_cooldown
            self.save()
            raise
        self.state["pending"] = False
        self.save()
        return outcome

    def reconcile_assignments(self, steering, snapshot, now, send):
        recovery = self.state.setdefault("assignment_recovery", {})
        active = {worker.assignment for worker in steering.workers}
        for ident in self.assignment_gates.keys() - active:
            del self.assignment_gates[ident]
        stale = recovery.keys() - active
        if stale:
            for ident in stale:
                del recovery[ident]
            self.save()
        for worker in steering.workers:
            ident = worker.assignment
            status = snapshot.get(worker.terminal, "missing")
            absent = status in {"missing", "finished"}
            record = recovery.get(ident, {})
            if record.get("run") != steering.run or record.get("started") != worker.started:
                record = {"run": steering.run, "started": worker.started, "attempts": 0}
                recovery[ident] = record
                self.assignment_gates.pop(ident, None)
            if status == "working" and (record.get("alert") or record.get("cooldown")):
                record.pop("alert", None)
                record.pop("cooldown", None)
                self.save()
            states = {"missing", "finished"} if absent else QUIET_STATES
            gate = self.assignment_gates.get(ident)
            if gate is None or gate.states != states:
                gate = StatusGate(self.cfg.idle_seconds, self.cfg.poll_seconds, states)
                self.assignment_gates[ident] = gate
            gate.duration = self.cfg.idle_seconds
            if not absent and record.get("cooldown"):
                gate.duration = max(gate.duration, self.cfg.cooldown_seconds)
            if not gate.observe({worker.terminal: status}, now):
                continue
            if (not absent and worker.role == "coder" and record["attempts"]
                    and not record.get("uncertain") and not record.get("rejected")):
                # Older ledgers have no timestamp. Start their quiet period on first observation.
                if "last_direct_wall" not in record:
                    record["last_direct_wall"] = time.time()
                    self.save()
                if time.time() - record["last_direct_wall"] >= ASSIGNMENT_REMINDER_RESET_SECONDS:
                    record["attempts"] = 0
                    record.pop("alert", None)
            missing = "acknowledgement" if worker.ack_required and not worker.started else "report"
            if absent:
                reason = "worker terminal is missing or finished"
            elif worker.role != "coder":
                reason = f"{worker.role} is idle awaiting {missing}"
            elif record.get("rejected"):
                reason = "worker reminder route was rejected"
            elif record.get("uncertain"):
                reason = "reminder delivery is uncertain"
            elif record["attempts"] >= self.cfg.max_reminders:
                reason = f"worker reminder limit reached awaiting {missing}"
            else:
                reason = None
            if reason:
                if record.get("alert") == reason or snapshot.get(self.cfg.orchestrator) not in NOTIFIABLE_STATES:
                    continue
            gate.reset()
            return self.send_assignment_reminder(worker, record, reason, send)

    def send_assignment_reminder(self, worker, record, reason, send):
        ident = worker.assignment
        label = f"{ident} ({worker.item})"
        previous = record.copy()
        if reason:
            record["alert"] = reason
            body = (f"Assignment {label} on {worker.terminal} needs recovery because {reason}. "
                    "Check delivery and the last checkpoint. Confirm ownership before "
                    "resuming or reassigning. Continue independent work.")
            kind, subject = "TEAM_SERVER_WORKER_RECOVERY", "Recover stalled assignment"
            delivery = {"statuses": NOTIFIABLE_STATES, "assignment": worker}
        else:
            if worker.started:
                action = "Continue from your current context."
            elif worker.ack_required:
                action = "Run the original job ack command now to acknowledge receipt. Continue from the supplied handoff."
            else:
                action = "Follow the original assignment notice."
            body = (f"{action} Review the goal and remaining tasks for {label}. No report is recorded. "
                    "Finish all authorized work, then use the original job report command once for READY, "
                    "DESIGN QUESTION or BLOCKED. Never use hc send.")
            kind, subject = "TEAM_SERVER_WORKER_RECONCILE", "Resume open assignment"
            delivery = {"worker": worker}
            record["attempts"] += 1
            # A crash after delivery must lead to inspection, never a blind resend.
            record["uncertain"] = True
        number = self.state.get("assignment_reminders", 0) + 1
        self.state["assignment_reminders"] = number
        self.save()
        try:
            result = self.send_reminder(send, kind, subject, number, body, channel=".assignment", **delivery)
        except DeliveryNotAttempted:
            record.clear()
            record.update(previous)
            if not reason:
                record["rejected"] = True
            self.save()
            raise
        if not reason:
            record.pop("uncertain", None)
            record["last_direct_wall"] = time.time()
            record["cooldown"] = True
            self.save()
        return result

    def notify_worker_errors(self, snapshot, send):
        alerted = self.state["worker_error_alerted"]
        still_alerted = [ident for ident in alerted if snapshot.get(ident) in {"error", "missing", None}]
        if still_alerted != alerted:
            self.state["worker_error_alerted"] = still_alerted
            self.save()
        failed = sorted(ident for ident, state in snapshot.items()
                        if state == "error" and ident != self.cfg.orchestrator and ident not in still_alerted)
        if not failed or snapshot.get(self.cfg.orchestrator) not in NOTIFIABLE_STATES | {"changed"}:
            return

        reads = "\n".join(f"- hc read --lines 100 {ident}" for ident in failed)
        body = (f"The watchdog observed error status for {', '.join(failed)}. Inspect the affected "
                f"terminals to diagnose the failure.\n\n{reads}\n\n"
                f"Keep their assignments pending in {self.cfg.plan}. Use the output and job plan to "
                "recover the assigned worker from its last checkpoint or follow the agreed reassignment "
                "and blocker process.")
        number = self.state["worker_error_reminders"] + 1
        # Persist the attempted notification before delivery to avoid duplicates after an uncertain send.
        self.state.update(worker_error_alerted=still_alerted + failed, worker_error_reminders=number)
        self.save()
        try:
            return self.send_reminder(send, "WATCHDOG_WORKER_ERROR", "Recover failed workers", number, body,
                                      channel=".worker-error", statuses=NOTIFIABLE_STATES)
        except DeliveryNotAttempted:
            self.state.update(worker_error_alerted=still_alerted, worker_error_reminders=number - 1)
            self.save()
            raise

    def remind_working(self, send):
        number = self.state["working_reminders"] + 1
        self.state.update(working_reminder_attempted=True, working_reminders=number)
        self.save()
        body = ("Reconcile worker reports, delegate ready work and finish independent local tasks. "
                "Use incoming messages without polling. Yield only when all remaining work depends on reports.")
        try:
            return self.send_reminder(send, "WATCHDOG_ORCHESTRATOR_WORKING", "Delegate ready work",
                                      number, body, channel=".working", statuses=WORKING_STATES)
        except DeliveryNotAttempted:
            self.state.update(working_reminder_attempted=False, working_reminders=number - 1)
            self.save()
            raise

    def confirm_steering(self, worker=None):
        # A block can arrive during a slow snapshot or working-history check.
        if self.state.get("terminal") and read_decision(self.cfg):
            raise DeliveryNotAttempted("Steering stopped by the job decision")
        if self.job_file:
            from team_job import state_path
            try:
                if worker:
                    from team_job import Job
                    job = Job(self.job_file)
                    if worker not in open_assignments(job):
                        raise DeliveryNotAttempted("Worker assignment changed")
                    run = job.state.get("queue_run")
                else:
                    run = json.loads(state_path(self.job_file).read_text()).get("queue_run")
            except (ValueError, OSError, AttributeError, LookupError, TypeError) as exc:
                raise DeliveryNotAttempted("Cannot confirm queue execution") from exc
            if not run or run != self.state.get("queue_run"):
                raise DeliveryNotAttempted("Queue execution stopped or changed")

    def send_reminder(self, send, kind, subject, number, body, *, channel="", assignment=None, **delivery):
        role = "watchdog"
        if self.state.get("terminal"):
            role = "team-server"
            kind = kind.replace("WATCHDOG_", "TEAM_SERVER_")
            body = body.replace("The watchdog", "The Team Server")
        worker = delivery.get("worker")
        recipient = (f"{worker.name} | {worker.terminal} | coder" if worker else
                     f"{self.cfg.orchestrator} | {self.cfg.orchestrator} | orchestrator")
        message_id = f"{self.cfg.run_id}.{role}{channel}.{number}"
        message = (f"Type: {kind}\nSubject: {subject}\n"
                   f"Job/item: {self.cfg.run_id}\nMessage ID: {message_id}\n"
                   f"From: {role}-{self.cfg.run_id} | {os.environ.get('HC_TERMINAL_ID', role)} | {role}\n"
                   f"To: {recipient}\n\n{body}")
        summary = f"{subject} to {recipient} (#{number})"
        if self.job_file:
            # Herdr checks the live route first. A stop can arrive during those calls.
            delivery["before_send"] = lambda: self.confirm_steering(assignment or worker)
        else:
            self.confirm_steering()
        emit("Sending", summary)
        result = send(message, **delivery)
        if not isinstance(result, dict) or type(result.get("turn")) is not int:
            raise ValueError("Ambiguous hc send response. Reminder remains pending")
        confirmation = f"{summary} | turn {result['turn']}"
        if result.get("started") is False:
            confirmation += " | activity unconfirmed"
        emit("Sent", confirmation)
        return "sent"


@contextlib.contextmanager
def display(job_file):
    global _dashboard
    with contextlib.ExitStack() as stack:
        if job_file is not None:
            try:
                from team_dashboard import Dashboard
                _dashboard = stack.enter_context(Dashboard(job_file))
            except Exception as exc:
                emit("Dashboard unavailable", str(exc))
        try:
            yield
        finally:
            _dashboard = None


def run(cfg, job_file=None):
    self_id = os.environ.get("HC_TERMINAL_ID", "")
    if not TERMINAL_ID.fullmatch(self_id):
        raise ValueError("Launch the Team Server inside local hc run --bg")
    if self_id in cfg.agents:
        raise ValueError("Team Server cannot be a monitored agent or orchestrator")
    stop = threading.Event()
    def request_stop(signum, _frame):
        stop.set()
    for sig in [signal.SIGTERM, signal.SIGINT, signal.SIGHUP]:
        signal.signal(sig, request_stop)
    owner = "Team Server" if job_file else "watchdog"
    with instance_lock(cfg.state, owner=owner), display(job_file):
        return serve(cfg, self_id, stop, persistent=job_file is not None, job_file=job_file)


def serve(cfg, self_id, stop, *, persistent, job_file=None):
    """One server may supervise several active periods separated by pauses."""
    engine = Engine(cfg, self_id if persistent else None, job_file=job_file)
    engine.save()
    started = time.monotonic()
    next_poll = started
    last_snapshot = None
    emit("Started", f"{cfg.run_id} | Team Server {self_id} | idle {cfg.idle_seconds:g}s | "
         f"handoff {cfg.orchestrator_working_seconds:g}s")
    if engine.state["outcome"] == "complete":
        present("update", {}, "complete")
    while not stop.is_set():
        request = take_request(cfg, self_id) if persistent else None
        previous = engine.state["outcome"]
        # The completed dashboard is immutable. Avoid re-hashing the plan on each tick.
        if previous == "complete" and request is None:
            stop.wait(0.25)
            continue
        decision = read_decision(cfg)
        if decision and decision != previous:
            engine.finish_if_decided()
        elif not decision and request is True and previous != "monitoring":
            # Reset observation timers, preserving durable reminder budgets.
            engine = Engine(cfg, self_id, job_file=job_file)
            engine.save()
            last_snapshot = None
            started = next_poll = time.monotonic()
        elif not decision and (previous == "blocked" or (request is False and previous == "monitoring")):
            engine.state["outcome"] = "stopped"
            engine.save()

        if engine.state["outcome"] == "monitoring":
            now = time.monotonic()
            # A persistent dashboard can wait days for its first task. Limit only
            # an active monitoring period, never time spent in standby or blocked.
            if started is not None and now - started >= cfg.max_runtime_seconds:
                engine.state["outcome"] = "expired"
                engine.save()
                emit("Expired", "Maximum runtime reached. Job remains incomplete")
            elif now >= next_poll:
                try:
                    snapshot = engine.client.snapshot(self_id)
                    if snapshot != last_snapshot:
                        log_agents(snapshot, last_snapshot, cfg.orchestrator)
                        last_snapshot = snapshot
                    statuses = {ident: agent.status for ident, agent in snapshot.items()}
                    steering = queue_hint(job_file, snapshot)
                    if steering.mode != "enabled":
                        started = None
                    elif started is None or steering.run != engine.state.get("queue_run"):
                        started = time.monotonic()
                    engine.step(statuses, time.monotonic(), engine.client.send, steering=steering)
                    if persistent and engine.state["outcome"] == "monitoring" and not engine.state["ready"]:
                        engine.state["ready"] = True
                        engine.save()
                except DeliveryNotAttempted as exc:
                    emit("Rejected", str(exc))
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    engine.idle_gate.reset()
                    engine.working_gate.reset()
                    last_snapshot = None
                    if persistent and engine.state["ready"]:
                        engine.state["ready"] = False
                        engine.save()
                    emit("Error", str(exc))
                next_poll = time.monotonic() + cfg.poll_seconds
                if engine.state["outcome"] == "monitoring":
                    mode = engine.state.get("steering", "enabled")
                    status = {"enabled": "monitoring", "blocked": "steering blocked"}.get(mode, mode)
                    present("update", last_snapshot or {}, status)

        outcome = engine.state["outcome"]
        if outcome != "monitoring":
            if previous != outcome:
                present("update", {}, outcome)
            if not persistent:
                if outcome == "complete":
                    engine.client.release_orchestrator()
                    return 0
                return 2
        # While paused only check local control and decision files. Never poll Herdr.
        delay = max(0, next_poll - time.monotonic()) if outcome == "monitoring" else 0.25
        stop.wait(min(delay, 0.25) if persistent else delay)

    if engine.state["outcome"] == "monitoring":
        engine.state["outcome"] = "stopped"
        engine.save()
        emit("Stopped", "Job remains incomplete")
    return 130


def has_manifest(config):
    # Generated configs sit beside their manifest and ledger. The standalone
    # tool must not bypass the stage, ownership and worktree checks in job complete.
    for suffix in (".server.json", ".watchdog.json"):
        if config.name.endswith(suffix):
            stem = config.name.removesuffix(suffix)
            return any(config.with_name(stem + ext).exists() for ext in (".json", ".state.json"))
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "complete", "block", "clear-block"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--job-file", type=Path, help="Keep the job dashboard available after monitoring ends")
    parser.add_argument("--evidence", help="Verification evidence for complete or human blocker for block")
    args = parser.parse_args()
    try:
        cfg = Config.load(args.config)
        if args.command != "run" and (args.job_file or has_manifest(args.config.resolve())):
            raise ValueError("Manage this job's decisions through team_job.py --job-file")
        if args.command == "clear-block":
            clear_block(cfg)
            emit("Decision", f"Cleared blocked decision for {cfg.run_id}")
            return 0
        if args.command == "run":
            return run(cfg, args.job_file)
        outcome = "complete" if args.command == "complete" else "blocked"
        write_decision(cfg, outcome, args.evidence)
        emit("Decision", f"Marked {cfg.run_id} {outcome}")
        return 0
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        emit("Error", str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
