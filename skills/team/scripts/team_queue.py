"""Project the implementation queue from the job and edit it under the job command lock."""
import json
from pathlib import Path

from team_job_spec import OUTCOME_VERSION, nonempty, read_list, token, unique_object
from team_protocol import parse_message, report_status, scoped_blueprint, validate_blueprint
from team_server import QUIET_STATES


ORDER = ("reported", "working", "ready", "blocked", "suspended", "waiting", "verified", "deferred", "integrated")


def deferred_reason(job, item_id):
    """Hold the outcome's stages and shared integration, leaving its design available."""
    for name, reason in job.state.get("deferred", {}).items():
        outcome = job.spec.outcomes.get(name)
        if outcome and item_id != outcome.design and item_id in outcome.stages.values():
            return f"Deferred {name}: {reason}"
    return None


def saved_assignment(job, item):
    return job.assignments.get(job.verified.get(item, {}).get("assignment"), {})


def assignment_state(record):
    report = record.get("report")
    delivery = (report or record)["delivery"]
    if delivery not in {"sent", "observed"}:
        if report:
            return "reported", f"Reconcile report delivery: {delivery}"
        return "working", f"Reconcile assignment delivery: {delivery}"
    if report:
        message = parse_message(report["text"])
        status = report_status(message.body)
        if status == "DESIGN QUESTION":
            return "reported", "Resume legacy assignment with authority to choose in-scope defaults"
        if status == "BLOCKED":
            return "reported", "Investigate missing prerequisites and alternatives"
        if message.sender.role == "coder" and message.body.startswith("READY\n"):
            return "reported", "Route completed candidate to independent review"
        return "reported", "Awaiting verification"
    if record.get("started"):
        return "working", "In progress"
    return "working", "Awaiting acknowledgement" if record.get("ack_required") else "Awaiting start"


def waiting_for(job, name, outcome):
    for dep in job.spec.items[outcome.design].depends_on:
        if dep in job.spec.contracts and dep not in job.verified:
            return f"Awaiting independent contract approval {dep}"
    if "blueprint" not in saved_assignment(job, outcome.design):
        return f"Awaiting verified blueprint {outcome.design}"
    if (approval := outcome.stages.get("brief_approval")) and approval not in job.verified:
        return f"Awaiting brief approval {approval}"
    item = job.spec.items[name]
    if missing := [dep for dep in item.depends_on if dep not in job.verified]:
        return "Awaiting " + ", ".join(missing)
    inputs = [str(path) for path in item.inputs if not path.exists()]
    inputs.extend(str(path) for path in item.skills if not path.is_file())
    if inputs:
        return "Missing inputs: " + ", ".join(inputs)
    return None


def next_local(job, ready, active):
    """During execution, surface review and integration before preparing another batch."""
    preparation = None
    for ident in ready:
        if not job.spec.contracts or (ident not in job.spec.contracts and job.spec.items[ident].role != "designer"):
            return ident
        if not active and preparation is None:
            preparation = ident
    return preparation


def stage_action(job, snapshot):
    """Find one actionable non-coding stage without polling Herdr."""
    active = job.active()
    assigned = {record["item"] for record in active}
    local = []
    for ident, item in job.spec.items.items():
        if (item.role == "coder" or ident in assigned or ident in job.verified or ident in job.blocked
                or job.suspended(ident) or deferred_reason(job, ident)):
            continue
        if job.spec.local(item):
            if not job.local_wait(item):
                if not job.spec.contracts:
                    return f"Complete local stage {ident}."
                local.append(ident)
            continue
        for worker, slot in job.spec.slots.items():
            observation = snapshot.get(job.terminals.get(worker))
            if (slot.role == item.role and observation and observation.status in QUIET_STATES
                    and not job.eligibility(ident, worker, active=active)):
                return f"Dispatch {ident} to {worker}."
    if stage := next_local(job, local, active):
        return f"Complete local stage {stage}."
    return ""


def queue_summary(job, rows):
    """Compute completion over the full manifest, before search or display filters."""
    unit = "integrated" if job.spec.version >= OUTCOME_VERSION else "verified"
    remaining = [row["item"] for row in rows if row["state"] != unit]
    return {"state": "unfinished" if remaining else "finished" if rows else "empty",
            "running": bool(job.state.get("queue_run")), "unit": unit, "total": len(rows), "finished": len(rows) - len(remaining),
            "remaining": len(remaining), "first_unfinished": next(iter(remaining), None)}


def require_finished(job):
    rows = job.queue({})
    summary = queue_summary(job, rows)
    if not rows:
        raise ValueError("Queue is empty. Register implementation work before claiming completion")
    if summary["remaining"]:
        row = next(row for row in rows if row["state"] != summary["unit"])
        raise ValueError(f"Verify all queued jobs. {summary['remaining']} unfinished, including "
                         f"{row['item']} ({row['state']}). Run job queue list")
    return summary


def queue(job, snapshot):
    """Keep task readiness independent of worker capacity. Never poll Herdr here."""
    active = job.active()
    assignments = {record["item"]: record for record in active}
    available = [name for name, slot in job.spec.slots.items()
                 if slot.role == "coder" and (obs := snapshot.get(job.terminals.get(name)))
                 and obs.status in QUIET_STATES]
    rows = []
    if job.spec.version < OUTCOME_VERSION:
        for name in job.spec.items:
            record = assignments.get(name)
            state = "verified" if name in job.verified else "pending"
            reason = job.blocked.get(name, "")
            if name in job.blocked:
                state = "blocked"
            elif record and record.get("report"):
                state, reason = assignment_state(record)
            elif record:
                state = "active"
            rows.append({"item": name, "state": state, "worker": record["worker"] if record else None,
                         "reason": reason, "eligible": []})
        return rows
    for name, outcome in job.spec.outcomes.items():
        stages = outcome.stages
        # A shared design or integration assignment advances each linked outcome.
        record = next((assignments[stage] for stage in stages.values() if stage in assignments), None)
        worker = record["worker"] if record else None
        eligible = []
        if reason := job.suspended(name) or (record and job.suspended(record["item"])):
            state = "suspended"
        elif reason := job.state.get("deferred", {}).get(name):
            state = "deferred"
            worker = None
        elif record:
            state, reason = assignment_state(record)
            if record["item"] != name:
                reason = f"{record['item']}: {reason}"
        elif name in job.verified:
            state = "verified"
            worker = saved_assignment(job, name).get("worker")
            for stage in stages.values():
                if reason := job.suspended(stage):
                    state = "suspended"
                    break
                if reason := deferred_reason(job, stage):
                    break
                if stage in job.blocked:
                    state, reason = "blocked", f"Blocked at {stage}: {job.blocked[stage]}"
                    break
                if stage not in job.verified:
                    reason = f"Awaiting {stage}"
                    break
            else:
                state, reason = "integrated", "Integrated"
        elif blocked := next((i for i in (name, outcome.design, stages.get("brief_approval")) if i in job.blocked), None):
            state, reason = "blocked", f"{blocked}: {job.blocked[blocked]}"
        elif reason := waiting_for(job, name, outcome):
            state = "waiting"
        else:
            eligible = [slot for slot in available if not job.eligibility(name, slot, active=active)]
            state = "ready"
            reason = "Ready to dispatch" if eligible else "Awaiting an eligible worker"
        rows.append({"item": name, "state": state, "worker": worker, "reason": reason, "eligible": eligible})
    # Stable ordering preserves explicit priorities within each actionable group.
    return sorted(rows, key=lambda row: ORDER.index(row["state"]))


def register(commands):
    cli = commands.add_parser("queue", help="Inspect and maintain the implementation queue")
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("start", help="Begin or resume supervised queue execution")
    actions.add_parser("stop", help="Stop steering without changing jobs or assignments")
    actions.add_parser("list", help="List all current tasks, including verified candidates")
    actions.add_parser("check", help="Require a nonempty, fully finished queue")
    add = actions.add_parser("add", help="Append a prepared implementation brief")
    add.add_argument("--file", type=Path, required=True)
    update = actions.add_parser("update", help="Replace a brief before approval")
    update.add_argument("item")
    update.add_argument("--file", type=Path, required=True)
    move = actions.add_parser("move", help="Change priority without changing dependencies")
    move.add_argument("item")
    move.add_argument("--before", required=True)
    defer = actions.add_parser("defer", help="Postpone an outcome at the user's request")
    defer.add_argument("item")
    defer.add_argument("--reason", required=True, help="Record the user's instruction")
    resume = actions.add_parser("resume", help="Restore a user-deferred outcome to the queue")
    resume.add_argument("item")
    remove = actions.add_parser("remove", help="Withdraw a task and retain its history")
    remove.add_argument("item")
    remove.add_argument("--reason", required=True)


def read_brief(job, path, item=None):
    brief = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(brief, dict):
        raise ValueError("Expected a JSON implementation brief")
    name = token(brief.pop("id", item), "queue item ID")
    if item is not None and name != item:
        raise ValueError("A queue update cannot rename a task")
    if "worker" in brief:
        raise ValueError("Choose the worker at dispatch")
    design = token(brief.get("design"), "design")
    snapshot = saved_assignment(job, design).get("blueprint")
    if not snapshot or job.suspended(design):
        raise ValueError(f"Verify blueprint {design} before queuing {name}")
    group = token(brief.get("integration_group", name), "integration group")
    if reason := job.suspended(group + ".integrate"):
        raise ValueError(reason)
    for dep in read_list(brief.get("depends_on", []), "depends_on"):
        dependency = job.spec.outcomes.get(token(dep, "dependency"))
        if dependency and (reason := job.suspended(dependency.stages["integration"])):
            raise ValueError(reason)
    sections = [nonempty(s, "heading") for s in read_list(brief.get("sections", []), "sections")]
    validate_blueprint(scoped_blueprint(snapshot, sections))
    return name, brief


def check_change(job, name, action):
    if name not in job.spec.outcomes:
        raise ValueError(f"Unknown queue item {name}")
    stages = job.spec.outcomes[name].stages
    if reason := job.suspended(stages["integration"]):
        raise ValueError(reason)
    affected = set(stages.values()) - {stages["design"]}
    if any(record["item"] in affected for record in job.active()):
        raise ValueError(f"Reconcile active assignments for {name} first")
    if action in {"defer", "resume"}:
        if stages["integration"] in job.verified:
            raise ValueError(f"Already integrated: {name}")
        return
    if blocked := sorted(affected & job.blocked.keys()):
        raise ValueError("Reopen blocked stages first: " + ", ".join(blocked))
    if action == "remove":
        affected.discard(stages.get("brief_approval"))
    if resolved := sorted(affected & job.verified.keys()):
        raise ValueError("Reopen verified stages first: " + ", ".join(resolved))


def execute(job, args):
    if args.action in {"start", "stop"}:
        return job.set_queue_running(args.action == "start")
    if args.action == "check":
        job.lint(allow_empty=True)
        return require_finished(job)
    if args.action == "list":
        rows = job.queue(job.runtime.members())
        return {**queue_summary(job, rows), "verified": sum(r["item"] in job.verified for r in rows),
                "queue": rows, "withdrawn": job.spec.withdrawn}
    if job.spec.version < OUTCOME_VERSION:
        raise ValueError("Editing the implementation queue requires a manifest with outcomes")
    job.require_orchestrator_guides()
    if args.action in {"add", "update"}:
        name, brief = read_brief(job, args.file, getattr(args, "item", None))
    else:
        name = args.item
    if reason := job.suspended(name):
        raise ValueError(reason)
    if args.action == "add":
        if name in job.spec.outcomes or name in job.spec.withdrawn:
            raise ValueError(f"Duplicate queue item {name}")
    elif args.action == "move":
        if name not in job.spec.outcomes or args.before not in job.spec.outcomes or name == args.before:
            raise ValueError("Specify two distinct current queue items")
    else:
        check_change(job, name, args.action)

    if args.action in {"defer", "resume"}:
        job.require_open_job()
        if args.action == "defer":
            reason = nonempty(args.reason, "User deferral reason")
            job.state.setdefault("deferred", {})[name] = reason
        elif not job.state.get("deferred", {}).pop(name, None):
            raise ValueError(f"{name} is not deferred")
        job.save()
        return {"action": args.action, "item": name}

    def edit(raw):
        outcomes = raw["outcomes"]
        if args.action == "remove":
            dependents = [key for key in job.spec.outcomes if name in outcomes[key].get("depends_on", [])]
            if dependents:
                raise ValueError("Resolve dependent tasks first: " + ", ".join(dependents))
            raw.setdefault("withdrawn", {})[name] = nonempty(args.reason, "withdrawal reason")
        elif args.action == "move":
            moved = outcomes.pop(name)
            ordered = {}
            for key, value in outcomes.items():
                if key == args.before:
                    ordered[name] = moved
                ordered[key] = value
            raw["outcomes"] = ordered
        else:
            group = brief.get("integration_group", name)
            if args.action == "update" and group != outcomes[name].get("integration_group", name):
                raise ValueError("An update must preserve the integration group")
            outcomes[name] = brief

    job.update_manifest(edit)
    if args.action == "remove" and job.state.get("deferred", {}).pop(name, None):
        job.save()
    if args.action == "add":
        job.scaffold()
    if args.action != "move":
        job.sync_checklist()
    return {"action": args.action, "item": name, "total": len(job.spec.outcomes)}
