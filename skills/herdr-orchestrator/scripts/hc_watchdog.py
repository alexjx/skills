#!/usr/bin/env -S uv run
"""Local POSIX hc watchdog. Standard library only; never infers success from idle."""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

QUIET_STATES = {"idle", "done"}


def emit(event, **fields):
    print(json.dumps({"time": time.time(), "event": event, **fields}), flush=True)


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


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
    command_timeout: float = 75
    max_reminders: int = 3
    max_runtime_seconds: float = 86400
    cwd_prefix: Path | None = None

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
        if any(not isinstance(a, str) or not re.fullmatch(r"t[0-9a-z]+", a) for a in agents):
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
                    "command_timeout", "max_runtime_seconds"]:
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

    def fingerprint(self):
        raw = dataclasses.asdict(self)
        if self.cwd_prefix is None:
            del raw["cwd_prefix"]  # Preserve state for configs that predate this option.
        return hashlib.sha256(json.dumps(raw, default=str, sort_keys=True).encode()).hexdigest()


def checked_plan(path):
    data = path.read_bytes()
    text = data.decode("utf-8")
    tasks = []
    fence = None
    for line in text.splitlines():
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
                tasks.append(match[1].lower() == "x")
    if not tasks or not all(tasks):
        raise ValueError("Plan must contain a nonempty, fully checked Markdown checklist")
    return hashlib.sha256(data).hexdigest()


def write_decision(cfg, outcome, evidence):
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Nonempty decision evidence is required")
    decision = {"run_id": cfg.run_id, "status": outcome, "evidence": evidence.strip()}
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


@contextlib.contextmanager
def instance_lock(state):
    state.parent.mkdir(parents=True, exist_ok=True)
    with Path(str(state) + ".lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another watchdog owns this state file") from exc
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def binding():
    return {k: os.environ.get(k, "") for k in ["HC_SESSION", "HC_SOCKET", "XDG_RUNTIME_DIR", "XDG_DATA_HOME"]}


def load_state(cfg):
    initial = {"version": 1, "config": cfg.fingerprint(), "binding": binding(),
               "pending": False, "reminders": 0, "last_sent_wall": 0, "outcome": "monitoring"}
    if not cfg.state.exists():
        return initial
    data = json.loads(cfg.state.read_text())
    if not isinstance(data, dict) or any(data.get(k) != initial[k] for k in ["version", "config", "binding"]):
        raise ValueError("State belongs to a different config or hc session; use a new state file")
    if (type(data.get("pending")) is not bool or type(data.get("reminders")) is not int
            or data["reminders"] < 0 or not isinstance(data.get("last_sent_wall"), (int, float))
            or not math.isfinite(data["last_sent_wall"])):
        raise ValueError("Invalid watchdog state")
    return data


class IdleGate:
    def __init__(self, duration, poll):
        self.duration, self.poll = duration, poll
        self.reset()

    def reset(self):
        self.since = self.previous = None
        self.members = None

    def observe(self, snapshot, now):
        members = frozenset(snapshot)
        if not snapshot or any(s not in QUIET_STATES for s in snapshot.values()):
            self.reset()
            return False
        if (self.since is None or members != self.members or self.previous is None
                or now < self.previous or now - self.previous > self.poll * 2.5):
            self.since = now
        self.previous, self.members = now, members
        return now - self.since >= self.duration


class HC:
    def __init__(self, cfg):
        self.cfg = cfg
        self.versions = {}

    def call(self, args):
        result = subprocess.run(["hc", *args], capture_output=True, text=True,
                                timeout=self.cfg.command_timeout, check=False)
        if result.returncode:
            raise RuntimeError(f"hc {args[0]} failed ({result.returncode}): {result.stderr.strip()[:1000]}")
        return json.loads(result.stdout)

    def verify_core(self):
        server = self.call(["server", "status", "--json"])
        if (not isinstance(server, dict) or not isinstance(server.get("core"), dict)
                or server["core"].get("id") != self.cfg.core_id):
            raise RuntimeError("hc core identity changed or is unavailable")

    def snapshot(self, self_id):
        self.verify_core()
        data = self.call(["ls", "--json", "--all", "--label", self.cfg.label])
        if not isinstance(data, dict) or not isinstance(data.get("terminals"), list):
            raise ValueError("Unsupported hc ls JSON")
        snapshot = {}
        for entry in data["terminals"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("address"), str):
                raise ValueError("Invalid hc terminal record")
            ident = entry["address"]
            if ident == self_id:
                continue
            if ident in snapshot:
                raise ValueError("Duplicate hc terminal ID")
            status = entry.get("status")
            word = status.get("state") if isinstance(status, dict) else status if isinstance(status, str) else None
            version = (entry.get("created_ms"), entry.get("turn"), entry.get("status_ms"))
            changed = ident in self.versions and self.versions[ident] != version
            self.versions[ident] = version
            snapshot[ident] = ("changed" if changed and word in QUIET_STATES else word) if entry.get("state") == "live" else "finished"
        for ident in self.cfg.agents:
            snapshot.setdefault(ident, "missing")
        return snapshot

    @staticmethod
    def live_directory(terminal, expected_id):
        if (not isinstance(terminal, dict) or terminal.get("address") != expected_id
                or terminal.get("state") != "live"):
            raise RuntimeError(f"Unable to verify live hc terminal {expected_id}")
        foreground = terminal.get("foreground")
        cwd = foreground.get("cwd") if isinstance(foreground, dict) else None
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            raise RuntimeError(f"Current working directory unavailable for {expected_id}")
        return Path(cwd).resolve()

    def send(self, message):
        self.verify_core()
        self_id = os.environ.get("HC_TERMINAL_ID", "")
        if not re.fullmatch(r"t[0-9a-z]+", self_id):
            raise RuntimeError("Unable to verify local watchdog terminal ID")
        sender = self.call(["get", "--json", self_id])
        sender_cwd = self.live_directory(sender, self_id)
        recipient = self.cfg.orchestrator
        target = self.call(["get", "--json", recipient])
        target_cwd = self.live_directory(target, recipient)
        prefix = self.cfg.cwd_prefix
        local = (sender_cwd == target_cwd if prefix is None else
                 sender_cwd.is_relative_to(prefix) and target_cwd.is_relative_to(prefix))
        if not local:
            raise RuntimeError(f"Orchestrator {recipient} is outside the watchdog's directory scope")
        status = target.get("status")
        word = status.get("state") if isinstance(status, dict) else status
        if word not in QUIET_STATES:
            raise RuntimeError("Orchestrator is no longer idle/done; reminder remains pending")
        # hc supports --if idle, but not --if done. Never force delivery.
        condition = ["--if", "idle"] if word == "idle" else []
        return self.call(["send", "--json", *condition, recipient, message])


class Engine:
    def __init__(self, cfg):
        self.cfg = cfg
        self.state = load_state(cfg)
        self.state["outcome"] = "monitoring"
        self.gate = IdleGate(cfg.idle_seconds, cfg.poll_seconds)
        # A restart never restores a partially observed idle interval.
        self.cooldown_until = None

    def save(self):
        atomic_json(self.cfg.state, self.state)

    def finish_if_decided(self):
        outcome = read_decision(self.cfg)
        if outcome:
            self.state["outcome"] = outcome
            self.save()
            emit(outcome, run_id=self.cfg.run_id)
        return outcome

    def step(self, snapshot, now, send):
        if outcome := self.finish_if_decided():
            return outcome
        if self.cooldown_until is None:
            remaining = max(0, self.cfg.cooldown_seconds - (time.time() - self.state["last_sent_wall"]))
            self.cooldown_until = now + remaining if self.state["reminders"] else now
        if self.state["pending"] and snapshot.get(self.cfg.orchestrator) == "working":
            self.state["pending"] = False
            self.save()
            emit("orchestrator_resumed")
        ready = self.gate.observe(snapshot, now)
        if (not ready or self.state["pending"] or now < self.cooldown_until
                or self.state["reminders"] >= self.cfg.max_reminders):
            return "monitoring"
        number = self.state["reminders"] + 1
        message = (f"Type: WATCHDOG_RECONCILE\nSubject: Reconcile idle job\n"
                   f"Job/item: {self.cfg.run_id}\nMessage ID: {self.cfg.run_id}.watchdog.{number}\n"
                   f"From: watchdog-{self.cfg.run_id} | {os.environ.get('HC_TERMINAL_ID', 'watchdog')} | watchdog\n"
                   f"To: {self.cfg.orchestrator} | {self.cfg.orchestrator} | orchestrator\n\n"
                   f"Reconcile the checklist at {self.cfg.plan} with worker reports already received. "
                   "Continue eligible work. If the job is complete or requires human intervention, "
                   "stop the watchdog with its complete or block command.")
        # Persist intent BEFORE sending: a crash/timeout cannot cause an automatic duplicate.
        self.state.update(pending=True, reminders=number, last_sent_wall=time.time(), outcome="monitoring")
        self.save()
        self.cooldown_until = now + self.cfg.cooldown_seconds
        self.gate.reset()
        emit("reminder_attempt", number=number, destination=self.cfg.orchestrator)
        result = send(message)
        if not isinstance(result, dict) or type(result.get("turn")) is not int:
            raise ValueError("Ambiguous hc send response; reminder remains pending")
        emit("reminder_returned", result=result)
        return "sent"


def run(cfg):
    self_id = os.environ.get("HC_TERMINAL_ID", "")
    if not re.fullmatch(r"t[0-9a-z]+", self_id):
        raise ValueError("Launch watchdog inside local hc run --bg")
    if self_id in cfg.agents:
        raise ValueError("Watchdog cannot be a monitored agent or orchestrator")
    stop = threading.Event()
    def request_stop(signum, _frame):
        emit("stop_requested", signal=signum)
        stop.set()
    for sig in [signal.SIGTERM, signal.SIGINT, signal.SIGHUP]:
        signal.signal(sig, request_stop)
    with instance_lock(cfg.state):
        engine, client = Engine(cfg), HC(cfg)
        engine.save()
        started = time.monotonic()
        last_snapshot = None
        emit("started", run_id=cfg.run_id, watchdog=self_id)
        while not stop.is_set():
            if outcome := engine.finish_if_decided():
                return 0 if outcome == "complete" else 2
            if time.monotonic() - started >= cfg.max_runtime_seconds:
                engine.state["outcome"] = "expired"
                engine.save()
                emit("expired", reason="maximum runtime reached; job remains incomplete")
                return 2
            try:
                snapshot = client.snapshot(self_id)
                if snapshot != last_snapshot:
                    emit("agents", states=snapshot)
                    last_snapshot = snapshot
                outcome = engine.step(snapshot, time.monotonic(), client.send)
                if outcome == "complete":
                    return 0
                if outcome == "blocked":
                    return 2
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                engine.gate.reset()
                emit("observation_or_delivery_error", detail=str(exc))
            stop.wait(cfg.poll_seconds)
        engine.state["outcome"] = "stopped"
        engine.save()
        emit("stopped", reason="job completion not asserted")
        return 130


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "complete", "block", "clear-block"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--evidence", help="Verification evidence for complete or human blocker for block")
    args = parser.parse_args()
    try:
        cfg = Config.load(args.config)
        if args.command == "clear-block":
            with instance_lock(cfg.state):
                if read_decision(cfg) != "blocked":
                    raise ValueError("No blocked decision for this run")
                cfg.completion.unlink()
            emit("block_cleared", run_id=cfg.run_id)
            return 0
        if args.command == "run":
            return run(cfg)
        outcome = "complete" if args.command == "complete" else "blocked"
        write_decision(cfg, outcome, args.evidence)
        emit("decision_written", run_id=cfg.run_id, status=outcome)
        return 0
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        emit("fatal", detail=str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
