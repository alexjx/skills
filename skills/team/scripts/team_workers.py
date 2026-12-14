"""Template-based staffing operations under the job command lock."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re

import team_worktree
from team_job_spec import token
from team_server import read_decision


def register(commands):
    commands.add_parser("templates", help="List available Herdr templates and authorized roles")
    roster = commands.add_parser("worker", aliases=["roster"], help="Manage the live worker pool")
    actions = roster.add_subparsers(dest="action", required=True)
    for action in ("show", "add", "drain", "resume", "replace", "remove", "apply"):
        sub = actions.add_parser(action)
        sub.add_argument("worker")
        if action in {"add", "replace"}:
            sub.add_argument("--template", required=True)
        if action == "add":
            sub.add_argument("--role", choices=("designer", "coder", "reviewer"), default="coder")
            sub.add_argument("--workspace", type=Path, help="Existing workspace instead of a new managed worktree")
            sub.add_argument("--write-scope", default="")
        if action in {"replace", "remove"}:
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--interrupt", action="store_true", help="Interrupt this turn, then reconcile before apply")
            mode.add_argument("--drain", action="store_true", help="Finish the current assignment before apply")


def require_template(job, role, template):
    if template not in job.spec.templates.get(role, ()):
        raise ValueError(f"Template {template} is not authorized for {role}")
    if template not in job.runtime.templates():
        raise ValueError(f"Herdr template {template} is unavailable. Check job templates")


def launch_template(job, name, template):
    slot = job.slot(name)
    require_template(job, slot.role, template)
    # A retried launch must recover its existing terminal, even after an interrupted CLI call.
    # A later launch after release must have a distinct name.
    events = job.state.get("worker_history", {}).get(name, [])
    generation = sum(event["action"] == "released" for event in events)
    suffix = hashlib.sha256(f"{job.spec.config.run_id}/{name}/{generation}".encode()).hexdigest()[:8]
    stem = re.sub(r"[^a-z0-9_-]", "-", name.lower())[:22]
    return job.runtime.launch_worker(job.spec.config.orchestrator, f"{stem}-{suffix}", slot.workspace,
                                     [template], slot.role, template=template)


def interrupt(job, name):
    """Keep the active assignment until the orchestrator checks the checkpoint."""
    workspace = job.slot(name).workspace
    terminal = job.terminals[name]
    job.worker_event(name, "interrupt requested", terminal)
    outcome = job.runtime.interrupt_worker(job.spec.config.orchestrator, terminal, workspace)
    job.worker_event(name, "interrupt", terminal, evidence=outcome)
    return outcome


def add(job, args):
    name = token(args.worker, "worker")
    if name in job.spec.slots:
        raise ValueError(f"Slot {name} exists. Use replace or resume")
    require_template(job, args.role, args.template)
    if args.workspace:
        workspace = args.workspace.resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError("Worker workspace must be a directory")
    else:
        workspace = job.spec.project / ".agents" / "tasks" / job.spec.job_id / "worktrees" / name
        if workspace.exists():
            raise ValueError(f"Managed worktree path already exists: {workspace}")

    def edit(raw):
        raw["slots"][name] = {"role": args.role, "workspace": str(workspace),
                              "template": args.template, "write_scope": args.write_scope}
        if args.role in {"designer", "reviewer"}:
            raw.setdefault(args.role, name)

    job.update_manifest(edit)
    if not args.workspace:
        team_worktree.manage(job, "create", name)
    return job.launch(name)


def apply_pending(job, name):
    slot = job.free_slot(name)
    pending = job.state.get("draining", {}).get(name)
    if not pending or pending["action"] == "drain":
        raise ValueError(f"No pending replacement or removal for {name}")
    template = pending.get("template")
    if template:
        require_template(job, slot.role, template)
    old = pending["terminal"]
    if old and job.terminals.get(name) == old:
        job.runtime.retire_worker(job.spec.config.orchestrator, old, slot.workspace)
        job.release(name)
    if template:
        if name not in job.terminals:
            def edit(raw):
                worker = raw["slots"][name]
                worker.pop("launch", None)
                worker.pop("reset", None)
                worker["template"] = template
            job.update_manifest(edit)
            job.launch(name)
        elif job.slot(name).template != template:
            raise ValueError(f"{name} was rebound while replacing. Inspect the worker before proceeding")
        result = {"worker": name, "terminal": job.terminals[name], "template": template}
    else:
        if name in job.terminals:
            raise ValueError(f"{name} was rebound while removing. Inspect the worker before proceeding")
        # Retain the slot for history and for eventual managed worktree cleanup.
        job.state.setdefault("retired", {})[name] = True
        result = {"retired": name}
    del job.state["draining"][name]
    job.worker_event(name, "replaced" if template else "retired", old, evidence=template or "")
    return result


def execute(job, args):
    if args.command == "templates":
        return {"templates": [{"name": name, "description": description,
                               "roles": [role for role, allowed in job.spec.templates.items() if name in allowed]}
                              for name, description in job.runtime.templates().items()]}
    if args.action == "show":
        slot = job.slot(args.worker)
        return {**job.worker_history(args.worker), "template": slot.template, "role": slot.role,
                "workspace": str(slot.workspace), "pending": job.state.get("draining", {}).get(args.worker),
                "retired": args.worker in job.state.get("retired", {})}
    if os.environ.get("HC_TERMINAL_ID") != job.spec.config.orchestrator:
        raise ValueError("Run roster changes in the orchestrator terminal")
    if read_decision(job.spec.config):
        raise ValueError("Cannot change a completed or blocked job")
    if args.action == "add":
        return add(job, args)

    name = args.worker
    slot = job.slot(name)
    terminal = job.terminals.get(name)
    draining = job.state.setdefault("draining", {})
    retired = job.state.get("retired", {})
    if args.action == "resume":
        if name not in draining and name not in retired:
            raise ValueError(f"{name} is already enabled")
        draining.pop(name, None)
        retired.pop(name, None)
        job.worker_event(name, "enabled", terminal)
        return {"enabled": name, "terminal": terminal}
    if name in retired:
        raise ValueError(f"{name} is retired. Resume it first")
    if args.action == "apply":
        return apply_pending(job, name)
    if args.action == "replace":
        require_template(job, slot.role, args.template)
    if args.action == "remove" and name in {job.spec.designer, job.spec.reviewer}:
        raise ValueError(f"{name} is a designated role. Use replace to keep its responsibilities")
    pending = {"action": args.action, "terminal": terminal}
    if args.action == "replace":
        pending["template"] = args.template
    current = draining.get(name)
    if current and current["action"] != "drain" and current != pending:
        raise ValueError(f"Apply or cancel the pending change for {name} with resume first")
    active = [ident for ident, record in job.assignments.items()
              if record["worker"] == name and "resolution" not in record]
    if args.action != "drain" and active and not (args.interrupt or args.drain):
        raise ValueError(f"Use --drain or --interrupt for the active assignment on {name}")
    draining[name] = pending
    job.worker_event(name, "draining", terminal, evidence=pending.get("template", args.action))
    if args.action == "drain":
        return {"draining": name, "active": active}
    if active:
        result = {"worker": name, "pending": pending, "reconcile": active, "next": f"worker apply {name}"}
        if args.interrupt:
            result["interrupt"] = interrupt(job, name)
        return result
    return apply_pending(job, name)
