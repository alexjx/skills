"""Compute job-wide costs and review signals from the saved ledger without polling clients."""
from collections import Counter
import time

from team_job_spec import nonempty


def record_usage(job, worker, tokens, source):
    """Replace a slot's cumulative job total, even after release or retirement."""
    job.require_orchestrator_guides()
    if worker not in job.spec.slots and not any(r["worker"] == worker for r in job.assignments.values()):
        raise ValueError(f"Unknown worker slot {worker}")
    if type(tokens) is not int or tokens < 0:
        raise ValueError("Supply a nonnegative cumulative token count")
    source = nonempty(source, "usage source").strip()
    usage = job.state.setdefault("token_usage", {})
    if worker in usage and tokens < usage[worker]["tokens"]:
        raise ValueError("Include earlier sessions in the cumulative job total for this slot")
    usage[worker] = {"tokens": tokens, "source": source, "recorded_at": time.time_ns() // 1_000_000}
    job.save()
    return {"worker": worker, **usage[worker]}


def token_summary(job, activity, accepted):
    lead = job.spec.orchestrator
    usage = job.state.get("token_usage", {})
    missing = activity.keys() - usage.keys()
    stale = {slot for slot, stamp in activity.items() if slot in usage and stamp > usage[slot]["recorded_at"]}
    incomplete = missing | stale
    leader = None if lead in incomplete else usage[lead]["tokens"]
    workers = None
    if (usage.keys() | activity.keys()) - {lead} and incomplete <= {lead}:
        workers = sum(entry["tokens"] for name, entry in usage.items() if name != lead)
    total = None if leader is None or workers is None else leader + workers
    return {"by_slot": usage, "missing_slots": sorted(missing), "stale_slots": sorted(stale),
            "leader": leader, "workers": workers, "total": total,
            "per_accepted_outcome": total / accepted if accepted and total is not None else None}


def efficiency(job):
    """Include overhead from design, review, failed attempts and withdrawn work exactly once."""
    state, lead = job.state, job.spec.orchestrator
    accepted = sum(outcome.stages["integration"] in job.verified for outcome in job.spec.outcomes.values())
    activity = {lead: 0}
    retries, pending = Counter(), {}
    handoffs = wait_ms = intervals = unknown_waits = 0
    characters = repeated = unknown_guides = 0
    for record in job.assignments.values():
        item, worker = record["item"], record["worker"]
        activity[lead] = max(activity[lead], record.get("resolved_at", 0))
        resolution = record.get("resolution", {})
        retry = resolution.get("decision") == "retry"
        if retry:
            retries[resolution.get("retry_reason") or "unclassified"] += 1
        if worker == lead or record.get("delivery") == "rejected":
            continue
        activity[worker] = max(activity.get(worker, 0), record.get("dispatched_at", 0),
                               record.get("started_at", 0), record.get("reported_at", 0))
        activity[lead] = max(activity[lead], activity[worker])
        if "report" in record:
            handoffs += 1
        if "guide_chars" in record and "repeated_guide_chars" in record:
            characters += record["guide_chars"]
            repeated += record["repeated_guide_chars"]
        else:
            unknown_guides += 1
        # Assignment insertion order survives ledger writes. Retries may change workers.
        if item in pending:
            start, end = pending.pop(item), record.get("dispatched_at")
            if start is None or end is None or end < start:
                unknown_waits += 1
            else:
                wait_ms += end - start
                intervals += 1
        if retry and "report" in record:
            pending[item] = record.get("reported_at")

    start = state.get("created_at")
    end = state.get("completed_at") or time.time_ns() // 1_000_000
    outcomes = job.spec.outcomes.keys() | job.spec.withdrawn.keys()
    return {
        "job_id": job.spec.job_id,
        "accepted_outcomes": accepted,
        "handoffs": handoffs,
        "handoffs_per_accepted_outcome": handoffs / accepted if accepted else None,
        "retry_reasons": dict(retries),
        "review_findings": retries["review"] + state.get("review_reopens", 0),
        "reopened_outcomes": {k: v for k, v in state.get("reopen_counts", {}).items() if k in outcomes},
        "guides": {"characters": characters, "repeated_characters": repeated,
                   "unmeasured_assignments": unknown_guides},
        "redispatch": {"wait_ms": wait_ms, "intervals": intervals, "unmeasured_intervals": unknown_waits},
        "wall_clock_ms": end - start if start is not None and end >= start else None,
        "tokens": token_summary(job, activity, accepted),
    }
