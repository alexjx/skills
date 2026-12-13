"""Read-only two-view Team Server console. No Herdr calls or writes to the job."""
from __future__ import annotations

import os
from pathlib import Path
import select
import sys
import termios
import threading
import tty
import unicodedata


def wrap(text, width):
    """Bound every terminal line and strip controls from reports and notices."""
    for source in text.splitlines() or [""]:
        line, used = [], 0
        for char in source:
            if not char.isprintable():
                char = " "
            size = 2 if unicodedata.east_asian_width(char) in "WF" else 1
            if used + size > width:
                yield "".join(line)
                line, used = [], 0
            line.append(char)
            used += size
        yield "".join(line)


def overview(job, snapshot):
    active = job.active_status()
    # No extra live queries for dispatch eligibility. Display just the pending stage.
    progress, stages = job.progress({"active": active, "ready": {}, "local": []})
    unit = "integrated" if job.spec.outcomes else "verified"
    summary = f"{progress} {unit}    {len(active)} active    {len(job.blocked)} blocked"
    rows = []
    for name, slot in job.spec.slots.items():
        terminal = job.terminals.get(name)
        state = "unbound" if not terminal else "unknown"
        if terminal in snapshot:
            state = snapshot[terminal].status or "unknown"
        work = ", ".join(r["item"] for r in active.values() if r["worker"] == name)
        rows.append(("Agents", name, f"{slot.role:<13} {terminal or '-':<6} {state:<10} {work}"))
    if job.spec.outcomes:
        for name in job.spec.outcomes:
            stage, state = stages.get(name, ("integrated", ""))
            label = stage.replace("_", " ")
            if state and state != "pending":
                label += f"  /  {state}"
            if state == "blocked":
                label += f"  {job.blocked[job.spec.outcomes[name].stages[stage]]}"
            rows.append(("Outcomes", name, label))
    else:
        for name in job.spec.items:
            state = "verified" if name in job.verified else "pending"
            if name in job.blocked:
                state = "blocked"
            elif any(r["item"] == name for r in active.values()):
                state = "active"
            rows.append(("Items", name, state))
    return summary, rows


def details(job, section, name):
    items = set()
    if section == "Agents":
        slot = job.spec.slots[name]
        yield f"Workspace  {slot.workspace}"
        if slot.write_scope:
            yield f"Scope  {slot.write_scope}"
        for event in job.state.get("worker_history", {}).get(name, []):
            yield f"{event['terminal']}  {event['action']}  {event.get('evidence', '')}"
    else:
        item = job.spec.items[name]
        outcome = job.spec.outcomes.get(name)
        items = set(outcome.stages.values()) if outcome else {name}
        yield item.context
        yield item.action
        yield f"Acceptance  {item.done_when}"
        if outcome:
            yield f"Worker  {outcome.worker}"
        for ident in sorted(items & job.state.get("reopened", {}).keys()):
            if ident not in job.verified:
                yield f"Reopened  {ident}  {job.state['reopened'][ident]}"
        for ident in sorted(items & job.blocked.keys()):
            yield f"Blocked  {ident}  {job.blocked[ident]}"
    for ident, record in reversed(job.assignments.items()):
        if section == "Agents":
            if record["worker"] != name:
                continue
        elif record["item"] not in items:
            continue
        yield f"\n{ident}  /  {record['worker']}"
        if resolution := record.get("resolution"):
            verdict = resolution["decision"]
            if verdict == "verified" and job.verified.get(record["item"], {}).get("assignment") != ident:
                verdict = "previously verified"
            yield f"{verdict}  {resolution.get('artifact') or ''}"
            yield resolution["evidence"]
        else:
            yield f"Assignment  {record['delivery']}"
        if report := record.get("report"):
            yield f"Report  {report['delivery']}"
            yield report["text"]
        if blueprint := record.get("blueprint"):
            yield blueprint["text"]
        if brief := record.get("brief"):
            yield brief


class View:
    def __init__(self):
        self.selected = 0
        self.inspect = False
        self.offset = 0
        self.page = None
        self.lines = []

    def render(self, job, snapshot, status, notice, size, key=b""):
        width, height = max(2, size[0] - 1), max(1, size[1])
        available = max(1, height - 4)
        summary, rows = overview(job, snapshot)
        self.selected = min(self.selected, len(rows) - 1)
        move = {b"j": 1, b"k": -1, b"\x1b[B": 1, b"\x1b[A": -1,
                b"\x1b[6~": available, b"\x1b[5~": -available}.get(key, 0)
        if key in (b"\r", b"\n"):
            self.inspect = True
        elif key in (b"\x1b", b"q"):
            self.inspect, self.offset = False, 0
        if self.inspect:
            section, name, label = rows[self.selected]
            summary = f"{name}  /  {label}"
            page = job, section, name, width
            if page != self.page:
                self.lines = [line for text in details(job, section, name) for line in wrap(text, width)]
                self.page = page
            body = self.lines
            self.offset = max(0, min(self.offset + move, len(body) - available))
            start = self.offset
            footer = f"{start + 1}-{min(start + available, len(body))}/{len(body)}   Up/Down scroll   Esc back"
        else:
            self.page, self.lines = None, []
            if key == b"\t":
                current = rows[self.selected][0]
                self.selected = next((i for i, row in enumerate(rows) if row[0] != current), 0)
            self.selected = max(0, min(self.selected + move, len(rows) - 1))
            body = []
            section = None
            for i, (group, name, label) in enumerate(rows):
                if group != section:
                    body.append(group.upper())
                    section = group
                if self.selected == i:
                    cursor = len(body)
                body.append(f"{'>' if self.selected == i else ' '} {name:<16}  {label}")
            start = max(0, min(cursor - available // 2, len(body) - available))
            footer = "Up/Down move   Tab section   Enter inspect   Ctrl+\\ detach"
        lines = [f"Team Server   {job.spec.job_id}   /   {status}", summary,
                 *body[start:start + available]]
        lines.extend([""] * (height - len(lines) - 2))
        lines.extend([notice, footer])
        return [next(wrap(text, width)) for text in lines[:height]]


class Dashboard:
    """Render off the monitoring path. Detached or unsupported consoles can use plain logs."""

    def __init__(self, job_file):
        self.path = Path(job_file) if job_file else None
        self.observation = ({}, "starting")
        self.message = ""
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="team-console", daemon=True)

    @property
    def active(self):
        return self.thread.is_alive()

    def update(self, snapshot, status):
        self.observation = snapshot, status

    def notice(self, text):
        self.message = text

    def __enter__(self):
        if self.path and sys.stdin.isatty() and sys.stdout.isatty():
            self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        if self.active:
            self.thread.join(timeout=1)

    def _run(self):
        try:
            source, target = sys.stdin.fileno(), sys.stdout.fileno()
            saved = termios.tcgetattr(source)
            try:
                # Keystrokes, including Ctrl-C, must not signal the supervisor.
                tty.setraw(source)
                os.write(target, b"\x1b[?1049h\x1b[?25l")
                self._loop(source, target)
            finally:
                termios.tcsetattr(source, termios.TCSANOW, saved)
                os.write(target, b"\x1b[?25h\x1b[?1049l")
        except Exception as exc:
            print(f"Team Server dashboard unavailable ({type(exc).__name__})", file=sys.stderr)

    def _loop(self, source, target):
        from team_job import Job, state_path
        view = View()
        paths = self.path, state_path(self.path)
        valid = previous = shown = None
        lines = []
        key = b""
        while not self.stop.is_set():
            cols, rows = os.get_terminal_size(target)
            size = (cols or 80, rows or 24)
            observation = self.observation
            try:
                revision = tuple((stat.st_ino, stat.st_mtime_ns) for stat in (p.stat() for p in paths))
                if revision != valid:
                    job = Job(self.path)
                frame = revision, size, observation, self.message
                if key or frame != previous:
                    lines = view.render(job, *observation, frame[-1], size, key)
                    previous, valid = frame, revision
            except (OSError, ValueError, TypeError, LookupError, AttributeError):
                # An editor can temporarily leave a partial manifest. Keep the last good frame.
                lines = ["Team Server   Waiting for readable job data", *lines[1:]]
                previous = valid = None
            if lines != shown:
                output = ["\x1b[H\x1b[2J"]
                for i, text in enumerate(lines):
                    if not text:
                        continue
                    style = "1;36" if i == 0 else "0"
                    if not view.inspect and text.startswith("> "):
                        style = "7"
                    output.append(f"\x1b[{i + 1};1H\x1b[{style}m{text}\x1b[0m")
                os.write(target, "".join(output).encode("utf-8", "replace"))
                shown = lines
            if select.select([source], [], [], 0.3)[0]:
                key = os.read(source, 1)
                if not key:
                    break
                if key == b"\x1b" and select.select([source], [], [], 0.03)[0]:
                    key += os.read(source, 2)
                    if key in (b"\x1b[5", b"\x1b[6") and select.select([source], [], [], 0.03)[0]:
                        key += os.read(source, 1)
            else:
                key = b""
