"""Manage only Git worktrees created by this job."""
from pathlib import Path
import subprocess
import uuid

from team_server import read_decision


def prepare_task_dir(project, ident):
    root = project / ".agents" / "tasks" / ident
    for name in ("artifacts", "tmp", "worktrees"):
        directory = root / name
        if directory.resolve() != directory:
            raise ValueError(f"Refusing redirected task directory {directory}")
        directory.mkdir(parents=True, exist_ok=True)
    return root


def git(directory, *args):
    result = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"Git {args[0]} failed in {directory}")
    return result.stdout.rstrip("\n")


def writer_conflict(workspace, active):
    """Git worktrees share objects, but each checkout has its own index and HEAD."""
    if workspace == active:
        return True
    overlap = workspace.is_relative_to(active) or active.is_relative_to(workspace)
    try:
        target = git(workspace, "rev-parse", "--absolute-git-dir")
        other = git(active, "rev-parse", "--absolute-git-dir")
    except (OSError, ValueError):
        # Non-Git workspaces still use the ordinary path ownership rule.
        return overlap
    return target == other


def admin_dir(project, path):
    # A replacement worktree can reuse both a slot's path and Git's directory name.
    # Keep a unique ownership token outside its checkout, in its private Git directory.
    common = Path(git(project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    if (admin.parent != common / "worktrees" or admin.resolve() != admin
            or (admin / "gitdir").read_text().rstrip("\n") != str(path / ".git")):
        raise ValueError(f"Cannot verify Git worktree ownership at {path}")
    return admin


def require_clean(job):
    if outstanding := job.state.get("worktrees"):
        raise ValueError("Remove job worktrees with job worktree remove <slot> before completion: "
                         + ", ".join(sorted(outstanding)))


def check_slots(job):
    for worker, record in job.state.get("worktrees", {}).items():
        path = job.spec.project / ".agents" / "tasks" / job.spec.job_id / "worktrees" / worker
        slot = job.spec.slots.get(worker)
        if not slot or slot.workspace != path or str(path) != record["path"] or path.resolve() != path:
            raise ValueError(f"Restore {worker}'s managed workspace at {record['path']} before continuing")


def check_removal(job, worker, path):
    if job.blocked:
        raise ValueError("Preserve worktrees while items are blocked")
    for name in job.terminals:
        if job.spec.slots[name].workspace.is_relative_to(path):
            raise ValueError(f"Release {name} before removing its worktree")
    for record in job.assignments.values():
        if record["worker"] != worker:
            continue
        item = record["item"]
        if item in job.spec.withdrawn_items:
            continue
        if item not in job.verified or any(
                item in outcome.stages.values() and outcome.stages["integration"] not in job.verified
                for outcome in job.spec.outcomes.values()):
            raise ValueError(f"Keep {worker}'s worktree through verification and integration of {item}")
    if git(path, "status", "--porcelain", "--untracked-files=normal", "--ignored", "--ignore-submodules=none"):
        raise ValueError(f"Worktree {path} has changes, untracked or ignored files")
    if not git(path, "for-each-ref", "--contains=HEAD", "--count=1", "refs/heads", "refs/tags"):
        raise ValueError(f"Preserve HEAD on a local branch or tag before removing {path}")


def manage(job, action, worker, base="HEAD", branch=None):
    check_slots(job)
    slot = job.free_slot(worker)
    project = job.spec.project
    path = prepare_task_dir(project, job.spec.job_id) / "worktrees" / worker
    if path.resolve() != path or slot.workspace != path:
        raise ValueError(f"Managed workspace for {worker} must be {path}")
    if read_decision(job.spec.config):
        raise ValueError("Cannot change worktrees for a completed or blocked job")
    managed = job.state.setdefault("worktrees", {})
    record = managed.get(worker)
    result = {"worker": worker, "workspace": str(path)}
    if action == "create":
        if record or path.exists() or worker in job.terminals:
            raise ValueError(f"Use an unbound slot and a new worktree path: {path}")
        commit = git(project, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
        # Persist intent before creating the checkout. An interrupted add must
        # still block completion even if ownership needs manual reconciliation.
        managed[worker] = {"token": uuid.uuid4().hex, "path": str(path)}
        job.save()
        mode = ["-b", branch] if branch is not None else ["--detach"]
        try:
            git(project, "worktree", "add", *mode, "--", str(path), commit)
        except (OSError, ValueError):
            if not path.exists():
                del managed[worker]
                job.save()
            raise
        admin = admin_dir(project, path)
        with (admin / "team-owner").open("x") as marker:
            marker.write(managed[worker]["token"])
        managed[worker]["admin"] = str(admin)
        job.save()
        return {**result, "created": True, "base": commit, "branch": branch}

    if action != "remove" or branch is not None or base != "HEAD":
        raise ValueError("Use job worktree remove <slot> without creation options")
    if not record:
        if path.exists():
            raise ValueError(f"Worktree {path} is not owned by this job")
        return {**result, "removed": False}
    if path.exists():
        admin = admin_dir(project, path)
        marker = admin / "team-owner"
        if not marker.is_file() or marker.is_symlink() or marker.read_text() != record["token"]:
            raise ValueError(f"Cannot verify Git worktree ownership at {path}")
        check_removal(job, worker, path)
        git(project, "worktree", "remove", "--", str(path))
    elif record.get("admin") and Path(record["admin"]).exists():
        raise ValueError(f"Worktree {path} is missing or moved. Reconcile its Git registration first")
    del managed[worker]
    job.save()
    job.prune_slot(worker)
    return {**result, "removed": True}
