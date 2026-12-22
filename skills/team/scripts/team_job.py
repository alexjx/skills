#!/usr/bin/env -S uv run
"""Manage a local Herdr job and its durable assignment and delivery records."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid

import team_efficiency
import team_queue
import team_worktree
from team_job_spec import (BLUEPRINT_VERSION, CONTRACT_VERSION, DIRECT_REVIEW_VERSION, OUTCOME_VERSION,
                           JobSpec, absolute_path, nonempty, object_fields, token, unique_object)
from team_protocol import (Endpoint, guide_paths, load_guides, parse_message, read_guide, render_assignment,
                         render_report, report_status, scoped_blueprint, validate_blueprint, validate_coder_reply)
from team_runtime import Runtime, discover_core
from team_server import (Config, DeliveryNotAttempted, QUIET_STATES, TERMINAL_ID,
                       atomic_json, atomic_text, checklist_entries, clear_block, instance_lock, read_decision,
                       write_decision)


ASSIGNMENT_KINDS = {"planner": "PLAN_TASK", "designer": "DESIGN_TASK", "coder": "IMPLEMENTATION_TASK",
                    "reviewer": "REVIEW_REQUEST", "integrator": "INTEGRATION_TASK"}
RETRY_REASONS = ("decision", "dependency", "review", "boundary", "authority", "context", "runtime", "checkpoint", "other")
NEW_INPUT = {"decision", "dependency", "review"}
CHECKLIST_LINK = re.compile(r"<!--\s*hc:item\s+(\S+)\s*-->\s*$")


def state_path(job_file):
    return job_file.with_suffix(".state.json")


def fingerprint(value):
    return hashlib.sha256(json.dumps(asdict(value), default=str, sort_keys=True).encode()).hexdigest()


def require_terminal(terminal):
    if os.environ.get("HC_TERMINAL_ID") != terminal:
        raise ValueError(f"Run this command in the assigned Herdr terminal {terminal}")


def task_readings(paths):
    """Role guides are selected from assigned duties, never from extra task readings."""
    roles = {guide_paths(role)[0] for role in ASSIGNMENT_KINDS}
    return [path for path in paths if path.resolve() not in roles]


def content_revision(value):
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def reported_candidate(report):
    body = parse_message(report["text"]).body
    if not body.startswith("READY\n"):
        raise ValueError("Only READY can advance to independent review")
    validate_coder_reply(body)
    return next(line.partition(":")[2].strip() for line in body.splitlines() if line.startswith("Candidate:"))


def init(args, job_file):
    if job_file.exists() or state_path(job_file).exists():
        raise ValueError("A job or ledger already exists at this location")
    ident = token(args.id, "job ID")
    orchestrator = token(args.orchestrator, "orchestrator agent ID")
    project, plan = args.project.resolve(), args.plan.resolve()
    if not (project.is_dir() and plan.is_file() and plan.is_relative_to(project) and job_file.is_relative_to(project)):
        raise ValueError("Use an existing project and keep the job manifest and Markdown plan in the project")
    if not TERMINAL_ID.fullmatch(args.terminal):
        raise ValueError("Use a canonical local orchestrator terminal ID")
    config_path = args.watchdog_config or job_file.with_suffix(".server.json")
    config_path = config_path.resolve()
    if args.watchdog_config:
        config = Config.load(config_path)
        if (config.plan != plan or config.orchestrator != args.terminal
                or config.cwd_prefix not in {None, project}):
            raise ValueError("Existing Team Server config must match the plan, orchestrator, and project scope")
    else:
        if config_path.exists():
            raise ValueError(f"Pass --server-config to adopt {config_path}")
        run_id = f"{ident}-{uuid.uuid4().hex[:8]}"
        raw_config = {
            "run_id": run_id, "core_id": discover_core(), "orchestrator": args.terminal,
            "agents": [args.terminal], "label": f"watchdog-job={run_id}", "plan": str(plan),
            "cwd_prefix": str(project), "completion": str(job_file.with_suffix(".decision.json")),
            "state": str(job_file.with_suffix(".server-state.json")),
        }
        config = Config(**{**raw_config, "plan": plan, "cwd_prefix": project,
                          "completion": Path(raw_config["completion"]), "state": Path(raw_config["state"])})
    if len({job_file, state_path(job_file), config_path, plan, config.state, config.completion}) != 6:
        raise ValueError("The job manifest, plan, and state files must have distinct paths")
    runtime = Runtime(config, config_path)
    leader, _ = runtime.verify_route(args.terminal, args.terminal)
    workspace = runtime.client.live_directory(leader, args.terminal)
    if not workspace.is_relative_to(project):
        raise ValueError("The orchestrator's live workspace is outside the project")
    task_dir = team_worktree.prepare_task_dir(project, ident)
    if not args.watchdog_config:
        atomic_json(config_path, raw_config)
    atomic_json(job_file, {
        "version": CONTRACT_VERSION,
        "job_id": ident, "project": str(project), "plan": str(plan), "server_config": str(config_path),
        "orchestrator": orchestrator, "slots": {orchestrator: {"role": "orchestrator", "workspace": str(workspace)}},
        "items": {}, "outcomes": {},
    })
    atomic_json(state_path(job_file), {
        "version": CONTRACT_VERSION,
        "job_id": ident, "terminals": {orchestrator: args.terminal}, "contexts": {},
        "assignments": {}, "verified": {}, "blocked": {}, "created_at": time.time_ns() // 1_000_000,
    })
    return {"job_file": str(job_file), "server_config": str(config_path), "task_dir": str(task_dir)}


class Job:
    def __init__(self, path, *, runtime=None):
        self.path = path
        self.spec = JobSpec.load(path)
        self.state = json.loads(state_path(path).read_text())
        self.runtime = runtime if runtime is not None else Runtime(self.spec.config, self.spec.watchdog_config, path)
        self.assignments = self.state["assignments"]
        self.terminals = self.state["terminals"]
        self.contexts = self.state["contexts"]
        self.verified = self.state["verified"]
        self.blocked = self.state["blocked"]
        if (self.state["job_id"] != self.spec.job_id
                or self.terminals.get(self.spec.orchestrator) != self.spec.config.orchestrator):
            raise ValueError("Job manifest and ledger identities differ")
        if self.state.get("version", 1) != self.spec.version:
            raise ValueError("Job manifest version differs from the initialized ledger")

    def save(self):
        atomic_json(state_path(self.path), self.state)

    def update_manifest(self, edit):
        """Validate a proposed mutation under the job CLI lock before publishing it."""
        require_terminal(self.spec.config.orchestrator)
        if read_decision(self.spec.config):
            raise ValueError("Cannot edit a completed or blocked job")
        raw = json.loads(self.path.read_text())
        edit(raw)
        previous = self.spec
        self.spec = JobSpec.parse(raw)
        try:
            self.lint(allow_empty=True)
            if self.spec.items.keys() - previous.items.keys():
                self.scaffold(dry_run=True)
            atomic_json(self.path, raw)
        except Exception:
            self.spec = previous
            raise

    def queue(self, snapshot):
        return team_queue.queue(self, snapshot)

    def orchestrator_guides(self):
        self.spec.require_staffing()
        paths = []
        if self.spec.designer == self.spec.orchestrator:
            paths.extend(guide_paths("designer"))
            for item in self.spec.items.values():
                if item.role == "designer":
                    paths.extend(task_readings(item.skills))
        if self.spec.reviewer in {None, self.spec.orchestrator}:
            paths.extend(guide_paths("reviewer"))
        return load_guides("orchestrator", paths)

    def start(self, assignment_id=None, *, retained=False):
        if assignment_id is None:
            terminal = self.spec.config.orchestrator
            require_terminal(terminal)
            self.runtime.verify_route(terminal, terminal)
            guides = self.orchestrator_guides()
            revision = content_revision(guides)
            if retained and self.state.get("orchestrator_guides") == revision:
                return {"guides": []}
            self.state["orchestrator_guides"] = revision
            self.save()
            return {"guides": guides[1:]}

        self.ack(assignment_id)
        record = self.assignments[assignment_id]
        # Explicit recovery replays all readings, even in a retained session.
        if "guide_chars" in record:
            chars = sum(len(g["text"]) for g in record["guides"])
            record["guide_chars"] += chars
            record["repeated_guide_chars"] += chars
            cache = self.state.get("reading_cache", {}).get(record["worker"])
            if cache:
                cache["versions"] = {g["path"]: content_revision(g) for g in record["guides"]}
            self.save()
        return {"guides": record["guides"], "assignment": record["brief"]}

    def ack(self, assignment_id):
        """Record acceptance without transferring the brief or guides again."""
        record = self.assignments[assignment_id]
        if "brief" not in record:
            raise ValueError("This saved assignment uses its original instructions")
        if "resolution" in record or record["delivery"] == "rejected":
            raise ValueError(f"Assignment {assignment_id} is closed or was not delivered")
        if reason := self.suspended(record["item"]):
            raise ValueError(reason)
        recipient = parse_message(record["text"]).recipient
        require_terminal(recipient.terminal)
        if "report" in record:
            raise ValueError("Assignment already reported. Leave delivery reconciliation to the orchestrator")
        self.lint()
        self.verify_workspace(record["worker"], recipient.terminal)
        if not record["started"]:
            self.require_running()
            record.update(started=True, started_at=time.time_ns() // 1_000_000)
            if record["delivery"] == "uncertain":
                record.update(delivery="observed", delivery_evidence="Assigned worker opened the assignment")
            self.save()
        return {"started": True}

    def require_orchestrator_guides(self):
        require_terminal(self.spec.config.orchestrator)
        if self.state.get("orchestrator_guides") != content_revision(self.orchestrator_guides()):
            raise ValueError("Run job start in the orchestrator terminal to load the current guides")

    def require_dispatch(self):
        self.require_orchestrator_guides()
        if not self.state.get("queue_run"):
            self.require_open_job()
            raise ValueError("Queue is stopped. Run job queue start before dispatch")
        self.lint()

    def set_queue_running(self, running):
        require_terminal(self.spec.config.orchestrator)
        if running:
            self.require_orchestrator_guides()
            if not (self.spec.items.keys() - self.verified.keys() or self.active() or self.state.get("revisions")):
                raise ValueError("No unfinished work to start")
            self.require_running()
            if not self.state.get("queue_run"):
                self.state["queue_run"] = uuid.uuid4().hex
                self.save()
        else:
            self.stop_queue()
        return {"running": running}

    def stop_queue(self):
        if self.state.pop("queue_run", None):
            self.save()

    def start_server(self):
        result = self.runtime.ensure_server()
        deadline = time.monotonic() + 5
        # During resume the old paused state can still be visible until the
        # server consumes its control request and takes a fresh snapshot.
        while (not result["ready"] and result["state"] not in {"missing", "finished"}
               and time.monotonic() < deadline):
            if result["state"] != "starting" and read_decision(self.spec.config):
                break
            time.sleep(0.2)
            result = self.runtime.server_status()
        return result

    def active(self):
        return [record for record in self.assignments.values() if "resolution" not in record]

    def slot(self, name):
        slot = self.spec.slots[name]
        if name == self.spec.orchestrator:
            raise ValueError("Use a worker slot for this operation")
        return slot

    def free_slot(self, name):
        slot = self.slot(name)
        if any(record["worker"] == name for record in self.active()):
            raise ValueError(f"Resolve the active assignment for {name} first")
        return slot

    def endpoint(self, name):
        return Endpoint(name, self.terminals[name], self.spec.slots[name].role)

    def verify_workspace(self, name, terminal):
        _, worker = self.runtime.verify_route(self.spec.config.orchestrator, terminal)
        if Path(worker["foreground"]["cwd"]).resolve() != self.spec.slots[name].workspace:
            raise ValueError(f"{name} is outside its assigned workspace")
        return worker

    def bind(self, name, terminal):
        slot = self.free_slot(name)
        if terminal in self.terminals.values() and self.terminals.get(name) != terminal:
            raise ValueError(f"Terminal {terminal} is already assigned to a different slot")
        if name in self.terminals and self.terminals[name] != terminal:
            raise ValueError(f"Release the current terminal for {name} before binding a replacement")
        if name in self.state.get("retired", {}):
            raise ValueError("Cannot bind a retired worker")
        target = self.verify_workspace(name, terminal)
        if slot.role in self.spec.templates and (not slot.template or target.get("template") != slot.template):
            raise ValueError("Bind a terminal launched with the approved slot template")
        self.runtime.label_worker(self.spec.config.orchestrator, terminal, slot.role)
        self.terminals[name] = terminal
        self.state.get("pending_launch", {}).pop(name, None)
        self.save()
        return {"worker": name, "terminal": terminal}

    def launch(self, name):
        slot = self.free_slot(name)
        if name in self.state.get("retired", {}):
            raise ValueError("Cannot launch a retired worker")
        if name in self.terminals or not (slot.launch or slot.template):
            raise ValueError(f"{name} needs an unbound slot with an approved launch command")
        if not slot.workspace.is_dir():
            raise ValueError(f"Workspace for {name} does not exist")
        if slot.template:
            from team_workers import launch_template
            terminal = launch_template(self, name, slot.template)
        else:
            terminal = self.launch_command(name, slot)
        self.terminals[name] = terminal
        self.state.get("pending_launch", {}).pop(name, None)
        self.save()
        return {"worker": name, "terminal": terminal}

    def launch_command(self, name, slot):
        stem = re.sub(r"[^a-z0-9_-]", "-", name.lower())[:22]
        suffix = hashlib.sha256(f"{self.spec.config.run_id}/{name}".encode()).hexdigest()[:8]
        return self.runtime.launch_worker(self.spec.config.orchestrator, f"{stem}-{suffix}",
                                          slot.workspace, slot.launch, slot.role)

    def prune_slot(self, name):
        """Drop a released template slot once its operational references are gone."""
        if (name in self.terminals or name in self.state.get("worktrees", {})
                or name in self.state.get("draining", {}) or name in self.state.get("pending_launch", {})
                or name in {self.spec.designer, self.spec.reviewer}
                or any(outcome.worker == name for outcome in self.spec.outcomes.values())
                or not self.slot(name).template):
            return
        self.update_manifest(lambda raw: raw["slots"].pop(name))
        if self.state.get("retired", {}).pop(name, None):
            self.save()

    def release(self, name):
        require_terminal(self.spec.config.orchestrator)
        self.free_slot(name)
        terminal = self.terminals[name]
        self.runtime.release_worker(self.spec.config.orchestrator, terminal)
        del self.terminals[name]
        self.contexts.pop(name, None)
        self.state.get("reading_cache", {}).pop(name, None)
        if self.state.get("draining", {}).get(name, {}).get("action") == "drain":
            del self.state["draining"][name]
        self.save()
        if not read_decision(self.spec.config):
            self.prune_slot(name)
        return {"released": name, "terminal": terminal}

    def mark_context(self, name, item, evidence):
        slot = self.free_slot(name)
        if item and self.spec.items[item].role != slot.role:
            raise ValueError(f"{name} and {item} have different roles")
        self.require_quiet(name)
        prior = self.contexts.get(name, {}).get("last_assignment")
        self.contexts[name] = {"item": item, "evidence": nonempty(evidence, "context evidence")}
        if item and prior:
            self.contexts[name]["last_assignment"] = prior
        self.save()
        return self.contexts[name]

    def require_quiet(self, name):
        terminal = self.verify_workspace(name, self.terminals[name])
        status = terminal.get("status")
        if (status.get("state") if isinstance(status, dict) else status) not in QUIET_STATES:
            raise ValueError(f"{name} must be idle or done")

    def reset(self, name, evidence):
        slot = self.free_slot(name)
        if not slot.reset:
            raise ValueError(f"No approved reset command for {name}")
        if self.contexts.get(name, {}).get("reset_pending"):
            raise ValueError(f"Inspect the pending reset for {name} before recording its context")
        self.require_quiet(name)
        self.contexts[name] = {"reset_pending": True, "evidence": nonempty(evidence, "prompt evidence")}
        self.save()
        self.runtime.reset_worker(self.spec.config.orchestrator, self.terminals[name], slot.reset)
        return self.contexts[name]

    def eligibility(self, item_id, worker, *, active=None):
        item = self.spec.items[item_id]
        slot = self.spec.slots[worker]
        if reason := self.suspended(item_id):
            return reason
        if reason := team_queue.deferred_reason(self, item_id):
            return reason
        if worker in self.state.get("draining", {}) or worker in self.state.get("retired", {}):
            return "worker is draining or retired"
        if item.role != slot.role:
            return "role mismatch"
        owner = self.spec.owner(item_id)
        if owner is not None and worker != owner:
            return f"assigned to the designated {item.role} {owner}"
        if item_id in self.verified or item_id in self.blocked:
            return "item already resolved or blocked"
        if missing := [dep for dep in item.depends_on if dep not in self.verified]:
            return "unverified dependencies: " + ", ".join(missing)
        if missing_blueprints := [dep for dep in self.spec.designer_dependencies(item)
                                   if "blueprint" not in self.assignments[self.verified[dep]["assignment"]]]:
            return "reverify designer blueprints: " + ", ".join(missing_blueprints)
        if paths := [str(path) for path in item.inputs if not path.exists()] + [
                str(path) for path in item.skills if not path.is_file()]:
            return "missing inputs: " + ", ".join(paths)
        if worker not in self.terminals:
            return "worker has no bound terminal"
        context = self.contexts.get(worker)
        if not context or context.get("reset_pending") or context.get("item") not in {None, item_id}:
            return "worker context needs verification"
        if item.writes and not self.write_scope(item_id, slot):
            return "worker needs a recorded write scope"
        if active is None:
            active = self.active()
        if self.spec.max_parallel is not None and len(active) >= self.spec.max_parallel:
            return "job concurrency limit reached"
        for record in active:
            if record["item"] == item_id or record["worker"] == worker:
                return "item or worker already has an active assignment"
        return self.writer_wait(item, slot.workspace, active)

    def writer_wait(self, item, workspace, active):
        if not item.writes:
            return None
        for record in active:
            if not record["writes"]:
                continue
            if team_worktree.writer_conflict(workspace, Path(record["workspace"])):
                return f"active writer {record['worker']} overlaps the workspace"
        return None

    def require_open_job(self):
        if read_decision(self.spec.config):
            raise ValueError("The Team Server has a terminal job decision")

    def require_running(self):
        self.require_open_job()
        status = self.runtime.server_status()
        if (status.get("state") in {"missing", "finished"}
                and os.environ.get("HC_TERMINAL_ID") == self.spec.config.orchestrator):
            status = self.start_server()
        if not status["ready"]:
            raise ValueError("Start and verify the Team Server before dispatch")

    def outcome_for(self, item_id):
        for name, outcome in self.spec.outcomes.items():
            if item_id in (name, outcome.stages.get("brief_approval"), outcome.stages["review"]):
                return name, outcome
        return None, None

    def write_scope(self, item_id, slot):
        outcome = self.spec.outcomes.get(item_id)
        return outcome.write_scope if outcome else slot.write_scope

    def brief(self, name):
        item = self.spec.items[name]
        worker = self.spec.outcomes[name].worker
        tickets = self.spec.outcomes[name].tickets
        return {**({"tickets": tickets} if tickets else {}),
                **({"worker": worker} if worker else {}), "scope": self.spec.outcomes[name].write_scope,
                "context": item.context, "action": item.action, "done_when": item.done_when,
                "inputs": list(map(str, item.inputs)), "skills": list(map(str, item.skills)),
                "sections": self.spec.outcomes[name].sections}

    def approval_snapshot(self, item_id):
        name, outcome = self.outcome_for(item_id)
        if outcome and item_id == outcome.stages.get("brief_approval", name):
            return {"approved_brief": content_revision([self.brief(name), self.spec.items[name].depends_on])}
        return {}

    def approval_changed(self, record):
        return ("approved_brief" in record
                and self.approval_snapshot(record["item"]).get("approved_brief") != record["approved_brief"])

    def design_briefs(self, item_id):
        return {name: self.brief(name) for name, outcome in self.spec.outcomes.items()
                if outcome.design == item_id}

    def blueprints(self, item_id):
        _, outcome = self.outcome_for(item_id)
        sections = outcome.sections if outcome else ()
        return [scoped_blueprint(self.assignments[self.verified[dep]["assignment"]]["blueprint"], sections)
                for dep in self.spec.designer_dependencies(self.spec.items[item_id])]

    def previous_resolution(self, item_id):
        return next((r["resolution"] for r in reversed(self.assignments.values())
                     if r["item"] == item_id and "resolution" in r), {})

    def needs_diagnosis(self, item_id):
        previous = self.previous_resolution(item_id)
        return previous.get("decision") == "retry" and previous.get("retry_reason") not in NEW_INPUT

    def dispatch(self, item_id, worker):
        self.require_dispatch()
        if reason := self.eligibility(item_id, worker):
            raise ValueError(f"Cannot dispatch {item_id} to {worker}: {reason}")
        self.require_running()
        self.require_quiet(worker)
        item, slot = self.spec.items[item_id], self.spec.slots[worker]
        previous = next((record for record in reversed(self.assignments.values()) if record["item"] == item_id), None)
        follows = parse_message(previous["report"]["text"]).message_id if previous and previous.get("report") else None
        message_id = f"{item_id}-{uuid.uuid4().hex[:8]}"
        dependencies = {dep: self.verified[dep]["evidence"] for dep in item.depends_on}
        for dep, proof in dependencies.items():
            if artifact := self.verified[dep].get("artifact"):
                dependencies[dep] = f"{artifact}\n{proof}"
        shared = item.context
        name, outcome = self.outcome_for(item_id)
        if item.role == "coder" and outcome and outcome.tickets:
            shared += "\nTickets: " + ", ".join(outcome.tickets)
        if item.role == "designer" and (briefs := self.design_briefs(item_id)):
            shared += "\nOutcome briefs: " + json.dumps(briefs, ensure_ascii=False)
        updates = ""
        if item.role == "designer":
            updates += ("\nDeliver a self-contained blueprint for each worker. Trace the main path against the baseline. "
                        "Resolve material choices, identify existing contracts and assign each missing prerequisite. "
                        "Show the runnable check and expected result.")
        if outcome and item.role == "reviewer":
            # Approval and review share the brief but have different stage targets.
            shared = "Implementation brief: " + json.dumps(self.brief(name), ensure_ascii=False)
            updates = "\n" + item.context
        if outcome and item_id == outcome.stages["review"]:
            candidate = team_queue.saved_assignment(self, name)
            updates += ("\nGate approval on the planned main path and explicit user checks. Return all required "
                        "fixes together. Flag unplanned edge cases separately for the user without delaying approval.")
            if workspace := candidate.get("workspace"):
                updates += f"\nCandidate workspace: {workspace}"
            if report := candidate.get("report"):
                updates += "\nWorker handoff for independent verification:\n" + parse_message(report["text"]).body
        if item.inputs:
            shared += "\nInputs:\n" + "\n".join(map(str, item.inputs))
        if previous:
            resolution = previous["resolution"]
            updates += "\nPrevious decision: " + resolution["evidence"]
            if item.role == "coder" and resolution["decision"] == "retry":
                updates += "\nChoose the steps and continue through all acceptance checks. Keep checkpoints local."
            if feedback_id := previous.get("review_feedback"):
                feedback = self.assignments[feedback_id]
                updates += f"\nRequired fixes for {resolution['artifact']} from independent review:\n"
                updates += parse_message(feedback["report"]["text"]).body
                updates += "\nKeep any items for user discussion outside this correction."
            if reason := self.state.get("reopened", {}).get(item_id):
                updates += "\nReopened: " + reason
        action = item.action
        if item.writes:
            action += "\nWrite scope: " + self.write_scope(item_id, slot)
        blueprints = self.blueprints(item_id)
        blueprint_paths = {Path(blueprint["path"]) for blueprint in blueprints}
        guides = load_guides(item.role, [path for path in task_readings(item.skills) if path not in blueprint_paths])
        guides[1:1] = blueprints
        # The full brief remains available for local inspection and recovery. Only
        # reuse snapshots acknowledged by this worker in the retained session.
        prior_id = self.contexts[worker].get("last_assignment")
        prior = self.assignments.get(prior_id, {})
        if (not prior.get("report") or prior.get("worker") != worker
                or parse_message(prior["text"]).recipient != self.endpoint(worker)):
            prior_id, prior = None, {}
        shared_hash = hashlib.sha256(shared.encode()).hexdigest()
        # Cache by path and content within this acknowledged session only.
        cache = self.state.setdefault("reading_cache", {})
        history = cache.get(worker, {}) if prior_id else {}
        retained = history.get("versions", {})
        seen = set(history.get("seen", ()))
        versions = {g["path"]: content_revision(g) for g in guides}
        fresh = [g for g in guides if retained.get(g["path"]) != versions[g["path"]]]
        repeated = sum(len(g["text"]) for g in fresh if versions[g["path"]] in seen)
        delta = shared if prior.get("shared_hash") != shared_hash else "Same brief."
        if prior_id:
            removed = [g["path"] for g in prior["guides"] if not any(n["path"] == g["path"] for n in guides)]
            resumed = [path for path, version in versions.items() if retained.get(path) == version
                       and not any(g["path"] == path for g in prior["guides"])]
            if resumed:
                delta += "\nReuse retained readings: " + ", ".join(resumed)
            if removed:
                delta += "\nReadings no longer assigned: " + ", ".join(removed)
        args = dict(job_id=self.spec.job_id, item_id=item_id, message_id=message_id,
                    sender=self.endpoint(self.spec.orchestrator), recipient=self.endpoint(worker),
                    job_file=self.path, plan=self.spec.plan, core_id=self.spec.config.core_id,
                    project=self.spec.config.cwd_prefix, workspace=slot.workspace, action=action,
                    done_when=item.done_when, skills=[Path(guide["path"]) for guide in guides[1:]],
                    dependencies=dependencies, follows=follows)
        kind = ASSIGNMENT_KINDS[item.role]
        brief = render_assignment(kind, context=shared + updates, **args)
        message = render_assignment(kind, context=delta + updates, snapshots=fresh, continuation=prior_id, **args)
        record = {"text": message, "brief": brief, "direct": True, "ack_required": True, "shared_hash": shared_hash,
                  "dispatched_at": time.time_ns() // 1_000_000,
                  "guide_chars": sum(len(g["text"]) for g in fresh), "repeated_guide_chars": repeated,
                  "guides": guides, "started": False, "item": item_id, "worker": worker,
                  "workspace": str(slot.workspace), "writes": item.writes,
                  "item_fingerprint": fingerprint(item), "slot_fingerprint": fingerprint(slot)}
        record.update(self.approval_snapshot(item_id))
        if self.spec.version >= DIRECT_REVIEW_VERSION and item_id in self.spec.outcomes:
            self.state.setdefault("assigned_briefs", {})[item_id] = record["approved_brief"]
        cache[worker] = {"versions": retained | versions, "seen": sorted(seen.union(versions.values()))}
        self.assignments[message_id] = record
        self.contexts[worker].update(item=item_id, last_assignment=message_id)
        return self.deliver(record, quiet=True)

    def deliver(self, record, *, quiet):
        message = parse_message(record["text"])
        for endpoint in (message.sender, message.recipient):
            if endpoint != self.endpoint(endpoint.agent):
                raise ValueError(f"The saved route for {endpoint.agent} has changed")
        record["delivery"] = "uncertain"
        self.save()
        try:
            result = self.runtime.send(message.sender.terminal, message.recipient.terminal, record["text"], quiet=quiet)
        except DeliveryNotAttempted:
            record["delivery"] = "rejected"
            self.save()
            raise
        if type(result.get("turn")) is not int:
            raise ValueError(f"Ambiguous delivery of {message.message_id}; inspect it before retrying")
        record.update(delivery="sent", turn=result["turn"])
        if record.get("direct") and not record.get("ack_required"):
            record.update(started=True, started_at=time.time_ns() // 1_000_000)
        self.save()
        return {"message_id": message.message_id, "turn": result["turn"]}

    def report(self, ident, outcome):
        assignment = self.assignments[ident]
        legacy = "brief" not in assignment
        if not legacy:
            require_terminal(parse_message(assignment["text"]).recipient.terminal)
            if assignment.get("ack_required") and not assignment["started"]:
                raise ValueError(f"Run job ack --assignment {ident} before reporting")
            if assignment.get("direct"):
                if assignment["delivery"] == "rejected":
                    raise ValueError("Assignment delivery was rejected")
                if not assignment["started"]:
                    self.verify_workspace(assignment["worker"], self.terminals[assignment["worker"]])
                    assignment.update(started=True, started_at=time.time_ns() // 1_000_000,
                                      delivery="observed", delivery_evidence="Worker returned the assignment result")
            elif not assignment["started"]:
                raise ValueError(f"Run job start --assignment {ident} to load the required guides before reporting")
        text = render_report(assignment.get("brief", assignment["text"]), outcome, require_skills_read=legacy)
        if report := assignment.get("report"):
            if report["text"] == text and report["delivery"] in {"sent", "observed"}:
                return {"message_id": f"{ident}.report", "turn": report.get("turn"), "delivery": report["delivery"]}
            raise ValueError(f"Report {ident}.report is already recorded; inspect its delivery before retrying")
        if "resolution" in assignment:
            raise ValueError(f"Assignment {ident} is closed")
        report = {"text": text}
        assignment["reported_at"] = time.time_ns() // 1_000_000
        assignment["report"] = report
        return self.deliver(report, quiet=False)

    def message_record(self, ident):
        if ident in self.assignments:
            return self.assignments[ident], True
        if not ident.endswith(".report"):
            raise ValueError(f"Unknown message ID {ident}")
        return self.assignments[ident.removesuffix(".report")]["report"], False

    def recover_delivery(self, ident, disposition, evidence):
        record, assignment = self.message_record(ident)
        parent = record if assignment else self.assignments[ident.removesuffix(".report")]
        if "resolution" in parent or record["delivery"] not in {"uncertain", "rejected"}:
            raise ValueError(f"Delivery of {ident} is already resolved")
        record["delivery_evidence"] = nonempty(evidence, "delivery evidence")
        if disposition == "observed":
            record["delivery"] = "observed"
            if record.get("direct") and not record.get("ack_required") and not record["started"]:
                record.update(started=True, started_at=time.time_ns() // 1_000_000)
            self.save()
            return {"message_id": ident, "delivery": "observed"}
        if assignment:
            if record.get("report"):
                raise ValueError(f"Worker already reported for {ident}")
            self.require_dispatch()
            if reason := self.suspended(record["item"]):
                raise ValueError(reason)
            self.require_running()
            self.require_quiet(record["worker"])
        return self.deliver(record, quiet=assignment)

    def review_ready(self, ident):
        """Route a completed candidate without asking the lead to review it twice."""
        self.require_dispatch()
        record = self.assignments[ident]
        item = record["item"]
        outcome = self.spec.outcomes.get(item)
        if not outcome or "report" not in record:
            raise ValueError("Expected a reported implementation outcome")
        candidate = reported_candidate(record["report"])
        stage = outcome.stages["review"]
        reviewer = self.spec.reviewer
        self.resolve(ident, "verified", "Candidate submitted for independent review", candidate, False, False)
        result = {"review": stage, "reviewer": reviewer, "candidate": candidate}
        if reviewer == self.spec.orchestrator:
            return {**result, "local": stage}
        if reason := self.eligibility(stage, reviewer):
            return {**result, "pending": reason}
        observation = self.runtime.members().get(self.terminals[reviewer])
        if observation and observation.status not in QUIET_STATES:
            return {**result, "pending": "reviewer is not idle"}
        return {**result, **self.dispatch(stage, reviewer)}

    def verified_artifact(self, item_id, artifact):
        artifact = nonempty(artifact, "verified artifact or exact revision")
        name, outcome = self.outcome_for(item_id)
        if outcome and item_id == outcome.stages["review"]:
            candidate = self.verified.get(name, {}).get("artifact")
            if not candidate:
                raise ValueError(f"Verify the candidate revision for {name} before review")
            if artifact != candidate:
                raise ValueError(f"Review of {name} must identify the exact candidate revision {candidate}")
        return artifact

    def resolve(self, ident, decision, evidence, artifact, recovered, progress, *, prerequisites=None,
                retry_reason=None, diagnosis=None):
        self.require_orchestrator_guides()
        record = self.assignments[ident]
        if "resolution" in record:
            raise ValueError(f"Assignment {ident} is already resolved")
        report = record.get("report", {})
        if report.get("delivery") not in {"sent", "observed"} and not recovered:
            raise ValueError("Verify the report delivery or supply --recovered with checkpoint evidence")
        item_id = record["item"]
        blueprint = None
        status = report_status(parse_message(report["text"]).body) if report else None
        if decision == "blocked" and status == "DESIGN QUESTION":
            raise ValueError("Resolve the legacy question as retry and restore authority through acceptance")
        if decision == "verified":
            if status:
                raise ValueError("Resolve the question or missing prerequisite before verifying a candidate")
            if reason := self.suspended(item_id):
                raise ValueError(reason)
            if record.get("started") is False:
                raise ValueError(f"The worker must open assignment {ident} before it can be verified")
            self.lint()
            artifact = self.verified_artifact(item_id, artifact)
            if self.spec.version >= DIRECT_REVIEW_VERSION and item_id in self.spec.outcomes:
                if not report or reported_candidate(report) != artifact:
                    raise ValueError("Use the exact READY candidate for independent review")
            if self.spec.version >= BLUEPRINT_VERSION and self.spec.items[item_id].role == "designer":
                blueprint = self.read_blueprint(item_id, artifact)
                artifact = blueprint["path"]
        resolution = {"decision": decision, "evidence": nonempty(evidence, "resolution evidence"),
                      "artifact": artifact, "progress": progress or decision == "verified"}
        if decision == "retry":
            if retry_reason not in RETRY_REASONS:
                raise ValueError("Specify --reason for retry: " + ", ".join(RETRY_REASONS))
            resolution["retry_reason"] = retry_reason
            if retry_reason not in NEW_INPUT and self.needs_diagnosis(item_id):
                if not diagnosis or not diagnosis.strip():
                    raise ValueError(f"Repeated handoffs for {item_id}. Supply --diagnosis with the cause and correction "
                                     "before redispatch. Check scope, conflicting guidance, authority, context and runtime.")
            if diagnosis is not None:
                resolution["diagnosis"] = nonempty(diagnosis, "retry diagnosis")
        elif retry_reason is not None or diagnosis is not None:
            raise ValueError("--reason and --diagnosis apply only to retry")
        if decision == "blocked":
            resolution["prerequisites"] = nonempty(prerequisites, "prerequisite investigation (--prerequisites)")
        if retry_reason == "review" and report:
            name, outcome = self.outcome_for(item_id)
            if outcome and item_id == outcome.stages["review"] and name in self.verified:
                team_queue.saved_assignment(self, name)["review_feedback"] = ident
        record["resolved_at"] = time.time_ns() // 1_000_000
        record["resolution"] = resolution
        if blueprint is not None:
            record["blueprint"] = blueprint
        if decision == "verified":
            self.verified[item_id] = {**resolution, "assignment": ident}
        elif decision == "blocked":
            self.record_block(item_id, evidence, resolution["prerequisites"])
        self.save()
        return self.resolution_result(item_id, resolution)

    def resolution_result(self, item_id, resolution):
        result = {"item": item_id, **resolution}
        if resolution["decision"] == "verified" and self.spec.outcomes:
            # Dependency readiness only. Dispatch checks live worker availability.
            result["unlocked"] = [ident for ident, item in self.spec.items.items()
                                  if item_id in item.depends_on and ident not in self.blocked and not self.suspended(ident)
                                  and not team_queue.deferred_reason(self, ident)
                                  and all(dep in self.verified for dep in item.depends_on)]
        return result

    def read_blueprint(self, item_id, artifact):
        path = absolute_path(artifact, "verified designer blueprint")
        if not path.is_relative_to(self.spec.project) or not path.is_file():
            raise ValueError("The verified designer blueprint must be a file inside the project")
        guide = read_guide(path)
        if self.spec.version >= OUTCOME_VERSION:
            targets = {name: outcome.sections for name, outcome in self.spec.outcomes.items()
                       if outcome.design == item_id}
            for name, sections in (targets or {item_id: ()}).items():
                try:
                    validate_blueprint(scoped_blueprint(guide, sections))
                except ValueError as exc:
                    raise ValueError(f"Blueprint for {name}: {exc}") from exc
        return guide

    def inspect_contract(self, name):
        if name not in self.spec.contracts:
            raise ValueError(f"Unknown contract review {name}")
        item = self.spec.items[name]
        if reason := self.suspended(name) or self.local_wait(item):
            raise ValueError(reason)
        upstream = {dep: self.verified[dep]["artifact"] for dep in item.depends_on}
        snapshot = read_guide(item.inputs[0])
        revision = content_revision([name, item.context, upstream, snapshot])
        return {"contract": name, "baseline": item.context, "upstream": upstream,
                "snapshot": snapshot, "revision": revision}

    def approve_contract(self, name, path, evidence):
        packet = self.inspect_contract(name)
        assessment = object_fields(json.loads(path.read_text(), object_pairs_hook=unique_object),
                                   "independent assessment", required={"reviewer", "revision", "verdict", "findings"})
        reviewer = nonempty(assessment["reviewer"], "reviewer session").strip()
        prior = {record["resolution"]["assessment"]["reviewer"] for record in self.assignments.values()
                 if "assessment" in record.get("resolution", {})}
        if reviewer in self.spec.slots or reviewer in self.terminals.values() or reviewer in prior:
            raise ValueError("Use a fresh independent review session outside the team roster")
        assessment["reviewer"] = reviewer
        if assessment["revision"] != packet["revision"]:
            raise ValueError("Assessment does not match the current contract revision")
        nonempty(assessment["findings"], "assessment findings")
        if assessment["verdict"] != "approve":
            raise ValueError("Resolve findings and obtain an approving independent assessment")
        return self.record_local(name, packet["revision"], evidence, "reviewer",
                                 contract=packet, assessment=assessment)

    def preview_design(self, name, artifact):
        outcome = self.spec.outcomes[name]
        guide = self.read_blueprint(outcome.design, artifact)
        return {"outcome": name, "design": outcome.design, "brief": self.brief(name),
                "blueprint": scoped_blueprint(guide, outcome.sections)}

    def record_blueprint(self, item_id, artifact, evidence):
        return self.record_local(item_id, artifact, evidence, "designer")

    def record_local(self, item_id, artifact, evidence, role, *, contract=None, assessment=None):
        self.require_orchestrator_guides()
        if item_id in self.spec.contracts and assessment is None:
            raise ValueError("Use design approve with an independent assessment for shared contracts")
        item = self.spec.items[item_id]
        if reason := self.suspended(item_id):
            raise ValueError(reason)
        if reason := team_queue.deferred_reason(self, item_id):
            raise ValueError(reason)
        if item.role != role or not self.spec.local(item):
            raise ValueError(f"Only the orchestrator designated as {role} can record this local stage")
        self.lint()
        if read_decision(self.spec.config):
            raise ValueError("The Team Server has a terminal job decision")
        if item_id in self.verified or item_id in self.blocked or any(
                record["item"] == item_id for record in self.active()):
            raise ValueError(f"Reconcile or reopen {item_id} before recording this stage")
        if reason := self.local_wait(item):
            raise ValueError(reason)
        artifact = self.verified_artifact(item_id, artifact)
        ident = f"{item_id}-{uuid.uuid4().hex[:8]}"
        record = {"item": item_id, "worker": self.spec.orchestrator,
                  "text": f"Local {role} stage {item_id}", "item_fingerprint": fingerprint(item)}
        if role == "designer":
            record["blueprint"] = self.read_blueprint(item_id, artifact)
            artifact = record["blueprint"]["path"]
        resolution = {"decision": "verified", "evidence": nonempty(evidence, "verification evidence"),
                      "artifact": artifact, "progress": True}
        if contract is not None:
            record["contract"] = contract
            resolution["assessment"] = assessment
        self.assignments[ident] = {**record, **self.approval_snapshot(item_id), "resolution": resolution, "resolved_at": time.time_ns() // 1_000_000}
        self.verified[item_id] = {**resolution, "assignment": ident}
        self.save()
        return self.resolution_result(item_id, resolution)

    def local_wait(self, item):
        if missing := [dep for dep in item.depends_on if dep not in self.verified]:
            return "Unverified dependencies: " + ", ".join(missing)
        if missing := [str(path) for path in item.inputs if not path.exists()]:
            return "Missing inputs: " + ", ".join(missing)
        if item.writes:
            return self.writer_wait(item, self.spec.slots[self.spec.orchestrator].workspace, self.active())
        return None

    def affected(self, item_id):
        self.spec.items[item_id]
        dependents = {}
        for ident, item in self.spec.items.items():
            for dep in item.depends_on:
                dependents.setdefault(dep, []).append(ident)
        affected, todo = {item_id}, [item_id]
        while todo:
            for child in dependents.get(todo.pop(), ()):
                if child not in affected:
                    affected.add(child)
                    todo.append(child)
        return affected

    def suspended(self, item_id):
        for design, revision in self.state.get("revisions", {}).items():
            # Include dependents added since suspension as well as the original checkpoints.
            if item_id in revision["affected"] or item_id in self.affected(design):
                return f"Design {design} suspended: {revision['reason']}"
        return None

    def revise_design(self, design, reason, *, drain=False):
        """Persist the dispatch/acceptance barrier before contacting any worker."""
        from team_workers import interrupt
        self.require_orchestrator_guides()
        if read_decision(self.spec.config) or (design not in self.spec.contracts
                                               and self.spec.items[design].role != "designer"):
            raise ValueError("Select a design in an open job")
        affected = self.affected(design)
        revision = {"reason": nonempty(reason, "revision reason"), "affected": sorted(affected),
                    "mode": "drain" if drain else "interrupt"}
        self.state.setdefault("revisions", {})[design] = revision
        self.save()
        pending = {}
        for ident, record in self.assignments.items():
            if record["item"] not in affected or "resolution" in record:
                continue
            worker = record["worker"]
            outcome = "reconcile report" if record.get("report") else "draining"
            if not drain and not record.get("report"):
                try:
                    outcome = interrupt(self, worker)
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    outcome = f"Interruption unconfirmed: {exc}"
            pending[ident] = {"worker": worker, "status": outcome}
        return {**revision, "pending": pending, "next": f"Reconcile checkpoints as retry, then reopen {design}"}

    def reopen(self, item_id, evidence, *, review_finding=False):
        self.require_orchestrator_guides()
        self.spec.items[item_id]
        if review_finding and (item_id not in self.spec.outcomes or item_id not in self.verified
                               or self.spec.reviewer != self.spec.orchestrator):
            raise ValueError("--review-finding requires a verified candidate and local reviewer")
        evidence = nonempty(evidence, "reopening evidence")
        affected = self.affected(item_id)
        if item_id in self.state.get("revisions", {}) or item_id in self.blocked:
            self.require_open_job()
        if any(record["item"] in affected for record in self.active()):
            raise ValueError("Resolve active assignments for affected items first")
        for ident in affected:
            self.verified.pop(ident, None)
            self.state.get("assigned_briefs", {}).pop(ident, None)
        if revision := self.state.get("revisions", {}).pop(item_id, None):
            self.state.setdefault("revision_history", []).append({"design": item_id, **revision, "evidence": evidence})
        self.blocked.pop(item_id, None)
        self.state.get("block_checks", {}).pop(item_id, None)
        counts = self.state.setdefault("reopen_counts", {})
        counts[item_id] = counts.get(item_id, 0) + 1
        if review_finding:
            self.state["review_reopens"] = self.state.get("review_reopens", 0) + 1
        self.state.setdefault("reopened", {})[item_id] = evidence
        self.save()
        return {"reopened": sorted(affected), "evidence": evidence}

    def lint(self, *, allow_empty=False):
        team_worktree.check_slots(self)
        _, tasks, _ = self.plan_checklist(allow_empty=allow_empty)
        if len(set(self.terminals.values())) != len(self.terminals):
            raise ValueError("A terminal is bound to more than one slot")
        for worker in self.terminals:
            self.spec.slots[worker]
        for ident, saved in self.state.get("assigned_briefs", {}).items():
            if ident in self.spec.outcomes and self.approval_snapshot(ident)["approved_brief"] != saved:
                raise ValueError(f"Reopen {ident} with evidence before changing the assigned brief")
        for record in self.active():
            message = parse_message(record["text"])
            item = self.spec.items[record["item"]]
            expected_worker = self.spec.owner(record["item"])
            if ((expected_worker and expected_worker != record["worker"])
                    or record["item_fingerprint"] != fingerprint(item)
                    or self.approval_changed(record)
                    or record["slot_fingerprint"] != fingerprint(self.spec.slots[record["worker"]])
                    or message.recipient != self.endpoint(record["worker"])
                    or message.sender != self.endpoint(self.spec.orchestrator)):
                raise ValueError(f"Manifest changed the scope of active assignment {message.message_id}")
        for ident, verified in self.verified.items():
            if ident in self.spec.withdrawn_items:
                continue
            record = self.assignments[verified["assignment"]]
            if self.approval_changed(record):
                raise ValueError(f"Reopen verified item {ident} before changing the approved brief")
            if record["item_fingerprint"] != fingerprint(self.spec.items[ident]):
                raise ValueError(f"Reopen verified item {ident} before changing its definition")
        for outcome in self.spec.outcomes.values():
            review = outcome.stages["review"]
            if review in self.verified:
                self.verified_artifact(review, self.verified[review].get("artifact"))
        return {"checklist": {"checked": sum(checked for _, _, checked in tasks), "total": len(tasks)},
                "items": len(self.spec.items)}

    def scaffold(self, *, dry_run=False):
        self.require_orchestrator_guides()
        if not self.spec.outcomes:
            raise ValueError("Declare at least one outcome before scaffolding")
        lines, _, links = self.plan_checklist(allow_empty=True)
        missing = [ident for ident in self.spec.items if ident not in links]
        if missing:
            text = "".join(lines)
            newline = "\r\n" if "\r\n" in text else "\n"
            rows = [f"- [ ] {ident} <!-- hc:item {ident} -->" for ident in missing]
            updated = text + newline + newline.join(rows) + newline
            if len(list(checklist_entries(updated))) != len(list(checklist_entries(text))) + len(rows):
                raise ValueError("Close any Markdown fence before adding checklist entries")
            if not dry_run:
                atomic_text(self.spec.plan, updated, mode=stat.S_IMODE(self.spec.plan.stat().st_mode))
        return {"added": missing}

    def plan_checklist(self, *, allow_empty=False):
        text = self.spec.plan.read_bytes().decode("utf-8")
        lines = text.splitlines(keepends=True)
        tasks = list(checklist_entries(text))
        if not tasks and not allow_empty:
            raise ValueError("Add a Markdown checklist to the job plan")
        links = {}
        for index, column, checked in tasks:
            if match := CHECKLIST_LINK.search(lines[index]):
                item = match[1]
                if (item not in self.spec.items and item not in self.spec.withdrawn_items) or item in links:
                    raise ValueError(f"Unknown or repeated checklist link {item}")
                links[item] = (index, column, checked)
        return lines, tasks, links

    def sync_checklist(self):
        lines, _, links = self.plan_checklist()
        changed = []
        for item, (index, column, checked) in links.items():
            if item in self.spec.withdrawn_items:
                # Preserve the original row as a note, outside the live checklist.
                lines[index] = "Withdrawn — " + lines[index]
                changed.append(item)
                continue
            verified = item in self.verified
            if verified != checked:
                line = lines[index]
                lines[index] = line[:column] + ("x" if verified else " ") + line[column + 1:]
                changed.append(item)
        if changed:
            atomic_text(self.spec.plan, "".join(lines), mode=stat.S_IMODE(self.spec.plan.stat().st_mode))
        return {"updated": changed}

    def status(self):
        summary = self.lint()
        observations = self.runtime.members()
        ready, waiting, local = {}, {}, []
        active = self.active()
        for ident, item in self.spec.items.items():
            if reason := self.suspended(ident):
                waiting[ident] = {"revision": reason}
                continue
            if ident in self.verified or ident in self.blocked:
                continue
            if reason := team_queue.deferred_reason(self, ident):
                waiting[ident] = {"deferred": reason}
                continue
            if self.spec.local(item):
                if reason := self.local_wait(item):
                    waiting[ident] = {"local": reason}
                else:
                    local.append(ident)
                continue
            candidates = [worker for worker, slot in self.spec.slots.items() if slot.role == item.role]
            for worker in candidates:
                reason = self.eligibility(ident, worker, active=active)
                observation = observations.get(self.terminals.get(worker))
                if not reason and (not observation or observation.status not in QUIET_STATES):
                    reason = "worker must be idle or done"
                if reason:
                    waiting.setdefault(ident, {})[worker] = reason
                else:
                    ready.setdefault(ident, []).append(worker)
            if not candidates:
                waiting[ident] = {"staffing": f"No {item.role} slot"}
        stalled = {}
        for record in self.assignments.values():
            if resolution := record.get("resolution"):
                ident = record["item"]
                stalled[ident] = 0 if resolution["progress"] else stalled.get(ident, 0) + 1
        return {**summary, "queue": team_queue.queue_summary(self, self.queue(observations)),
                "deferred": self.state.get("deferred", {}),
                "revisions": self.state.get("revisions", {}), "ready": ready, "local": local,
                "waiting": waiting, "verified": self.verified, "blocked": self.blocked,
                "workers": {name: {"terminal": terminal, "context": self.contexts.get(name),
                                   "status": observations[terminal].status if terminal in observations else "untracked"}
                            for name, terminal in self.terminals.items()},
                "unbound_slots": sorted(self.spec.slots.keys() - self.terminals.keys()
                                        - self.state.get("retired", {}).keys()),
                "draining": self.state.get("draining", {}), "retired": list(self.state.get("retired", {})),
                "unrecorded_members": sorted(observations.keys() - set(self.terminals.values())),
                "active": self.active_status(),
                "stalled": {ident: count for ident, count in stalled.items() if count >= 2 and ident not in self.verified},
                "server": self.runtime.server_status(), "decision": read_decision(self.spec.config)}

    def active_status(self):
        return {ident: {"worker": record["worker"], "item": record["item"], "delivery": record["delivery"],
                        "started": record.get("started"), "report": record.get("report", {}).get("delivery")}
                for ident, record in self.assignments.items() if "resolution" not in record}

    def progress(self, status):
        active = {row["item"]: row for row in status["active"].values()}
        stages = {}
        for name, outcome in self.spec.outcomes.items():
            for stage, ident in outcome.stages.items():
                if self.suspended(ident):
                    stages[name] = [stage, "suspended"]
                    break
                if ident in self.verified:
                    continue
                if team_queue.deferred_reason(self, ident):
                    state = "deferred"
                elif ident in self.blocked:
                    state = "blocked"
                elif ident in active:
                    row = active[ident]
                    state = "reported" if row["report"] else "active"
                    if not row["report"] and row["started"] is False:
                        state = "awaiting_ack"
                elif ident in status["ready"] or ident in status["local"]:
                    state = "ready"
                else:
                    state = "waiting"
                stages[name] = [stage, state]
                break
        counts = status["queue"]
        return f"{counts['finished']}/{counts['total']}", stages

    def compact(self, status):
        progress, stages = self.progress(status)
        active = {row["item"]: row for row in status["active"].values()}
        busy = {row["worker"] for row in active.values()}
        switches = {}
        for ident, reasons in status["waiting"].items():
            if ident in active or ident in status["ready"]:
                continue
            for worker, reason in reasons.items():
                if (reason == "worker context needs verification" and worker not in busy
                        and status["workers"][worker]["status"] in QUIET_STATES):
                    switches[ident] = worker
                    break
        return {"progress": progress, "queue": status["queue"], **({"outcomes": stages} if stages else {}),
                **({"deferred": status["deferred"]} if status.get("deferred") else {}),
                **({"revisions": status["revisions"]} if status.get("revisions") else {}),
                **({"draining": status["draining"]} if status.get("draining") else {}),
                **({"check_context": switches} if switches else {}),
                "ready": status["ready"], "local": status["local"], "active": status["active"],
                "blocked": list(self.blocked), "stalled": status["stalled"],
                "server": status["server"]["ready"], "decision": status["decision"]}

    def next_actions(self, status):
        """Return current decisions without replaying the backlog or advancing a cursor."""
        compact = self.compact(status)
        queue = status["queue"]
        result = {"progress": compact["progress"], "running": queue["running"], "server": compact["server"]}
        if compact["decision"]:
            result["decision"] = compact["decision"]
        for ident, row in status["active"].items():
            if row["report"] or row["delivery"] in {"uncertain", "rejected"}:
                result.setdefault("reconcile", {})[ident] = row
        for key in ("revisions", "draining", "stalled"):
            if compact.get(key):
                result[key] = list(compact[key])
        if status["blocked"]:
            result["blocked"] = len(status["blocked"])
        if status["deferred"]:
            result["deferred"] = len(status["deferred"])
        if queue["running"] and not compact["decision"]:
            if stage := team_queue.next_local(self, status["local"], status["active"]):
                result["local"] = stage
            # One priority-ordered option per free slot. Dispatch rechecks concurrency and ownership.
            choices = {}
            for item, workers in status["ready"].items():
                for worker in workers:
                    choices.setdefault(worker, item)
            if choices:
                result["eligible"] = choices
            for item, worker in compact.get("check_context", {}).items():
                if worker not in choices:
                    result.setdefault("check_context", {}).setdefault(worker, item)
        if status["active"]:
            result["active"] = len(status["active"])
        if queue["remaining"] and not any(k in result for k in ("local", "eligible", "reconcile", "check_context")):
            result["inspect"] = queue["first_unfinished"]
        return result

    def item_detail(self, ident):
        item = self.spec.items[ident]
        self.lint()
        name, outcome = self.outcome_for(ident)
        result = {"item": ident, "action": item.action, "context": item.context, "done_when": item.done_when,
                  "dependencies": {dep: self.verified.get(dep) for dep in item.depends_on},
                  "verified": self.verified.get(ident), "blocked": self.blocked.get(ident)}
        if ident in self.blocked:
            result["block_check"] = self.state.get("block_checks", {}).get(ident)
        if ident in self.spec.contracts and ident in self.verified:
            result["contract"] = team_queue.saved_assignment(self, ident)["contract"]
        if item.role == "designer" and (briefs := self.design_briefs(ident)):
            result["briefs"] = briefs
        if outcome:
            result.update(brief=self.brief(name), stages=outcome.stages)
            if outcome.design in self.verified:
                result["blueprints"] = self.blueprints(ident)
        return result

    def dependency_roots(self):
        """Unfinished stages that need no other scheduled work, regardless of staffing."""
        return [ident for ident, item in self.spec.items.items()
                if ident not in self.verified and not team_queue.deferred_reason(self, ident)
                and all(dep in self.verified for dep in item.depends_on)]

    def record_block(self, ident, evidence, prerequisites):
        self.blocked[ident] = evidence
        self.state.setdefault("block_checks", {})[ident] = prerequisites

    def block_stage(self, ident, evidence, prerequisites):
        self.require_orchestrator_guides()
        self.require_open_job()
        if any(record["item"] == ident for record in self.active()):
            raise ValueError("Reconcile the active assignment with job resolve first")
        if ident not in self.dependency_roots() or self.suspended(ident):
            raise ValueError(f"Only an unfinished, dependency-ready stage can be blocked: {ident}")
        self.record_block(ident, nonempty(evidence, "external input"),
                          nonempty(prerequisites, "prerequisite investigation"))
        self.save()
        return {"item": ident, "blocked": evidence}

    def block_review(self, prerequisites, alternatives):
        self.require_orchestrator_guides()
        self.lint()
        if self.active():
            raise ValueError("Reconcile active assignments and reports before blocking the job")
        if self.state.get("revisions"):
            raise ValueError("Resolve pending design revisions before blocking the job")
        roots = self.dependency_roots()
        if not roots:
            raise ValueError("No external blocker established. Stop the queue if work was deferred")
        if independent := [ident for ident in roots if ident not in self.blocked]:
            raise ValueError("Investigate prerequisites or advance independent stages before blocking: "
                             + ", ".join(independent))
        return {"prerequisites": nonempty(prerequisites, "prerequisite investigation"),
                "alternatives": nonempty(alternatives, "authorized alternatives"),
                "stages": {ident: self.blocked[ident] for ident in roots}}

    def decide(self, outcome, evidence, *, prerequisites=None, alternatives=None):
        require_terminal(self.spec.config.orchestrator)
        previous = read_decision(self.spec.config)
        if previous and previous != outcome:
            raise ValueError(f"Job already {previous}. Clear a human blocker before proceeding")
        if outcome == "complete":
            self.require_orchestrator_guides()
            self.lint()
            if self.spec.version >= OUTCOME_VERSION and not self.spec.outcomes:
                raise ValueError("Verify at least one implementation outcome")
            if self.state.get("revisions"):
                raise ValueError("Resolve pending design revisions before completion")
            team_queue.require_finished(self)
            if (not self.spec.items or self.active() or self.blocked
                    or self.spec.items.keys() - self.verified.keys()):
                raise ValueError("Verify all job items and resolve active assignments before completion")
            team_worktree.require_clean(self)
        review = self.block_review(prerequisites, alternatives) if outcome == "blocked" else None
        write_decision(self.spec.config, outcome, evidence, review=review)
        if outcome == "complete" and not previous:
            self.state["completed_at"] = time.time_ns() // 1_000_000
            self.save()
        self.set_queue_running(False)
        return {"decision": outcome}


def stop_from_dashboard(path, expected_run):
    """Serialize human intervention with dispatch and only stop the run shown."""
    with instance_lock(state_path(path), owner="job command"):
        job = Job(path)
        if not expected_run or job.state.get("queue_run") != expected_run:
            raise ValueError("Queue changed. Check the current run before stopping")
        job.stop_queue()


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pretty", action="store_true", help="Indent JSON for human inspection")
    cli.add_argument("--job-file", required=True, type=Path)
    commands = cli.add_subparsers(dest="command", required=True)

    import team_workers
    team_queue.register(commands)
    team_workers.register(commands)
    design = commands.add_parser("design").add_subparsers(dest="action", required=True)
    inspect = design.add_parser("inspect", help="Read a proposed shared contract and its revision")
    inspect.add_argument("contract")
    approve = design.add_parser("approve", help="Record independent design assessment and lead approval")
    approve.add_argument("contract")
    approve.add_argument("--assessment", type=Path, required=True)
    approve.add_argument("--evidence", required=True)
    preview = design.add_parser("preview", help="Validate a draft and inspect one outcome's brief and blueprint")
    preview.add_argument("outcome")
    preview.add_argument("--artifact", required=True)
    revise = design.add_parser("revise")
    revise.add_argument("design")
    revise.add_argument("--reason", required=True)
    mode = revise.add_mutually_exclusive_group()
    mode.add_argument("--interrupt", action="store_true", help="Interrupt affected workers (default)")
    mode.add_argument("--drain", action="store_true", help="Let workers finish without accepting obsolete work")

    setup = commands.add_parser("init", help="Create a job manifest and Team Server config")
    setup.add_argument("--id", required=True)
    setup.add_argument("--project", type=Path, default=Path.cwd())
    setup.add_argument("--plan", required=True, type=Path)
    setup.add_argument("--orchestrator", required=True)
    setup.add_argument("--terminal", required=True)
    setup.add_argument("--server-config", "--watchdog-config", dest="watchdog_config", type=Path,
                       help="Adopt an existing Team Server config")
    commands.add_parser("lint", help="Validate the manifest, checklist, and active routes")
    status = commands.add_parser("status", help="Show progress, eligible stages and handoffs")
    view = status.add_mutually_exclusive_group()
    view.add_argument("--next", action="store_true", help="Show actionable handoffs and the next eligible stages")
    view.add_argument("--full", action="store_true", help="Include history, workers and eligibility reasons")
    commands.add_parser("item", help="Inspect a stage, its brief and verified inputs").add_argument("item")
    commands.add_parser("scaffold", help="Append missing stage checklist links to the plan")
    commands.add_parser("sync-checklist", help="Update checklist rows linked to manifest items")

    server = commands.add_parser("server", aliases=["watchdog"], help="Manage the Team Server")
    server.add_argument("action", choices=["start", "status", "stop", "shutdown", "attach", "clear-block"],
                        help="stop pauses supervision, shutdown exits the server")
    trees = commands.add_parser("worktree", help="Manage a temporary Git worktree for a job slot")
    actions = trees.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create")
    create.add_argument("worker")
    create.add_argument("--base", default="HEAD")
    create.add_argument("--branch", help="Create and retain a new local branch")
    remove = actions.add_parser("remove")
    remove.add_argument("worker")
    remove.set_defaults(base="HEAD", branch=None)
    bind = commands.add_parser("bind", help="Bind an approved existing terminal")
    bind.add_argument("worker")
    bind.add_argument("terminal")
    worker_commands = {"launch": "Launch an approved worker slot", "release": "Release a reconciled worker slot",
                       "reset": "Send an approved context reset", "context": "Record verified worker context"}
    for action, help_text in worker_commands.items():
        sub = commands.add_parser(action, help=help_text)
        sub.add_argument("worker")
        if action in {"reset", "context"}:
            sub.add_argument("--evidence", required=True)
        if action == "context":
            group = sub.add_mutually_exclusive_group(required=True)
            group.add_argument("--fresh", action="store_true")
            group.add_argument("--item")

    send = commands.add_parser("dispatch", help="Record, render, and send an eligible assignment")
    send.add_argument("item")
    send.add_argument("--to", required=True)
    ack = commands.add_parser("ack", help="Acknowledge the delivered assignment without reloading context")
    ack.add_argument("--assignment", required=True)
    start = commands.add_parser("start", help="Load orchestrator guides or recover a saved assignment")
    opening = start.add_mutually_exclusive_group()
    opening.add_argument("--retained", action="store_true", help="Skip unchanged guides in a retained leader session")
    opening.add_argument("--assignment", help="Recover the full worker brief and readings if context was lost")
    report = commands.add_parser("report", help="Record and send an assignment outcome")
    report.add_argument("--assignment", required=True)
    report.add_argument("--outcome-file", required=True, type=Path)
    message = commands.add_parser("message", help="Show the original text for a message ID")
    message.add_argument("message_id")
    message.add_argument("--brief", action="store_true", help="Show only the saved full brief (orchestrator)")
    delivery = commands.add_parser("delivery", help="Recover an ambiguous or rejected delivery")
    delivery.add_argument("message_id")
    delivery.add_argument("disposition", choices=["observed", "retry"])
    delivery.add_argument("--evidence", required=True)
    review = commands.add_parser("review", help="Route a READY assignment to its designated reviewer")
    review.add_argument("assignment")
    resolve = commands.add_parser("resolve", help="Record a verified resolution or checkpoint")
    resolve.add_argument("assignment")
    resolve.add_argument("decision", choices=["verified", "retry", "blocked"])
    resolve.add_argument("--evidence", required=True)
    resolve.add_argument("--artifact")
    resolve.add_argument("--reason", choices=RETRY_REASONS, help="Required for retry")
    resolve.add_argument("--diagnosis", help="Cause and correction for repeated handoffs")
    commands.add_parser("efficiency", help="Show job efficiency and measurement coverage")
    usage = commands.add_parser("usage", help="Record cumulative job tokens for a slot")
    usage.add_argument("worker")
    usage.add_argument("--tokens", type=int, required=True)
    usage.add_argument("--source", required=True)
    resolve.add_argument("--prerequisites", help="Required for blocked. Explain why the team cannot supply the input")
    resolve.add_argument("--recovered", action="store_true", help="Use a verified checkpoint instead of a delivered report")
    resolve.add_argument("--progress", action="store_true", help="Record verified progress on an unresolved item")
    for action in ("record-blueprint", "record-review"):
        local = commands.add_parser(action, help="Record a verified stage owned by the orchestrator")
        local.add_argument("item")
        local.add_argument("--artifact", required=True)
        local.add_argument("--evidence", required=True)
    reopen = commands.add_parser("reopen", help="Reopen an item and invalidate dependent evidence")
    reopen.add_argument("item")
    reopen.add_argument("--review-finding", action="store_true")
    reopen.add_argument("--evidence", required=True)
    stage = commands.add_parser("stage-block", help="Record an external input needed by one unassigned stage")
    stage.add_argument("item")
    stage.add_argument("--evidence", required=True)
    stage.add_argument("--prerequisites", required=True, help="Explain why the team cannot supply the input")
    commands.add_parser("complete").add_argument("--evidence", required=True)
    block = commands.add_parser("block", help="Document why every remaining branch needs external input")
    block.add_argument("--evidence", required=True, help="Specific external input or human decision needed")
    block.add_argument("--prerequisites", required=True, help="Missing capabilities investigated and findings")
    block.add_argument("--alternatives", required=True, help="Why no authorized approach can advance the job")
    return cli


def execute(job, args):
    match args.command:
        case "queue":
            return team_queue.execute(job, args)
        case "templates" | "worker" | "roster":
            import team_workers
            return team_workers.execute(job, args)
        case "design":
            if args.action == "inspect":
                return job.inspect_contract(args.contract)
            if args.action == "approve":
                return job.approve_contract(args.contract, args.assessment, args.evidence)
            if args.action == "preview":
                return job.preview_design(args.outcome, args.artifact)
            return job.revise_design(args.design, args.reason, drain=args.drain)
        case "lint":
            return job.lint()
        case "status":
            status = job.status()
            if getattr(args, "next", False):
                return job.next_actions(status)
            compact = job.compact(status)
            return {**compact, **status} if args.full else compact
        case "item":
            return job.item_detail(args.item)
        case "scaffold":
            return job.scaffold()
        case "sync-checklist":
            return job.sync_checklist()
        case "worktree":
            require_terminal(job.spec.config.orchestrator)
            return team_worktree.manage(job, args.action, args.worker, args.base, args.branch)
        case "server" | "watchdog":
            if args.action not in {"status", "attach"}:
                require_terminal(job.spec.config.orchestrator)
            if args.action == "clear-block":
                clear_block(job.spec.config)
                return {"decision": "cleared"}
            if args.action in {"stop", "shutdown"}:
                job.set_queue_running(False)
            operation = {"start": job.start_server, "status": job.runtime.server_status,
                         "attach": job.runtime.server_status, "stop": job.runtime.pause_server,
                         "shutdown": job.runtime.shutdown_server}[args.action]
            result = operation()
            if args.action == "status":
                result["steering"] = read_decision(job.spec.config) or result.get("steering") or (
                    "enabled" if result["ready"] else result["state"])
            return result
        case "bind":
            return job.bind(args.worker, args.terminal)
        case "launch":
            return job.launch(args.worker)
        case "release":
            return job.release(args.worker)
        case "context":
            return job.mark_context(args.worker, args.item, args.evidence)
        case "reset":
            return job.reset(args.worker, args.evidence)
        case "dispatch":
            return job.dispatch(args.item, args.to)
        case "ack":
            return job.ack(args.assignment)
        case "start":
            return job.start(args.assignment, retained=args.retained)
        case "efficiency":
            return team_efficiency.efficiency(job)
        case "usage":
            return team_efficiency.record_usage(job, args.worker, args.tokens, args.source)
        case "report":
            return job.report(args.assignment, args.outcome_file.read_text())
        case "message":
            record, _ = job.message_record(args.message_id)
            if getattr(args, "brief", False):
                require_terminal(job.spec.config.orchestrator)
                if "brief" not in record:
                    raise ValueError("This message has no saved assignment brief")
                return {"brief": record["brief"]}
            return {"text": record["text"]}
        case "delivery":
            return job.recover_delivery(args.message_id, args.disposition, args.evidence)
        case "review":
            return job.review_ready(args.assignment)
        case "resolve":
            return job.resolve(args.assignment, args.decision, args.evidence, args.artifact, args.recovered, args.progress,
                               prerequisites=args.prerequisites, retry_reason=args.reason, diagnosis=args.diagnosis)
        case "record-review":
            return job.record_local(args.item, args.artifact, args.evidence, "reviewer")
        case "record-blueprint":
            return job.record_blueprint(args.item, args.artifact, args.evidence)
        case "reopen":
            return job.reopen(args.item, args.evidence, review_finding=args.review_finding)
        case "stage-block":
            return job.block_stage(args.item, args.evidence, args.prerequisites)
        case "block":
            return job.decide("blocked", args.evidence, prerequisites=args.prerequisites,
                              alternatives=args.alternatives)
        case "complete":
            return job.decide("complete", args.evidence)


def main():
    args = parser().parse_args()
    path = args.job_file.resolve()
    try:
        with instance_lock(state_path(path), owner="job command", wait=args.command in {"ack", "report"}):
            result = init(args, path) if args.command == "init" else execute(Job(path), args)
        if args.command in {"server", "watchdog"} and args.action == "attach":
            if result["state"] in {"missing", "finished"}:
                raise ValueError("Start the Team Server before attaching")
            return subprocess.call(["hc", "attach", result["terminal"]])
        print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None,
                         separators=None if args.pretty else (",", ":")))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"hc job: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
