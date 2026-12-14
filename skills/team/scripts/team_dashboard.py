"""Read-only two-view Team Server console. No Herdr calls or writes to the job."""
from __future__ import annotations

import os
from pathlib import Path
import select
import sys
import termios
import threading
import time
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


def state_times(since_ms, now_ms):
    if type(since_ms) is not int or not 0 < since_ms <= now_ms:
        return "-", "-"
    since = time.strftime("%H:%M:%S", time.localtime(since_ms / 1000))
    hours, rest = divmod((now_ms - since_ms) // 1000, 3600)
    minutes, seconds = divmod(rest, 60)
    elapsed = f"{hours:02}:{minutes:02}:{seconds:02}" if hours < 100 else f"{hours // 24}d {hours % 24:02}h"
    return since, elapsed


def agent_columns(width, role, terminal, state, since, elapsed, work):
    identity = f"{role:<13} {terminal:<6} " if width >= 72 else ""
    timing = f"{since:<8}  " if width >= 44 else ""
    return f"{identity}{state:<9} {timing}{elapsed:<8}  {work}".rstrip()


def overview(job, snapshot, *, show_finished=False, width=80):
    active = job.active_status()
    # No extra live queries for dispatch eligibility. Display just the pending stage.
    progress, stages = job.progress({"active": active, "ready": {}, "local": []})
    unit = "integrated" if job.spec.outcomes else "verified"
    summary = f"{progress} {unit}    {len(active)} active    {len(job.blocked)} blocked"
    finished = len(job.spec.outcomes) - len(stages) if job.spec.outcomes else len(job.verified)
    if finished and not show_finished:
        summary += f"    {finished} hidden"
    rows = []
    now_ms = time.time_ns() // 1_000_000
    for name, slot in job.spec.slots.items():
        terminal = job.terminals.get(name)
        state = "unbound" if not terminal else "unknown"
        observation = snapshot.get(terminal)
        if observation:
            state = observation.quiet_status or observation.status or "unknown"
        since, elapsed = state_times(observation.since_ms if observation else None, now_ms)
        work = ", ".join(r["item"] for r in active.values() if r["worker"] == name)
        label = agent_columns(width, slot.role, terminal or "-", state, since, elapsed, work)
        rows.append(("Agents", name, label))
    if job.spec.outcomes:
        for name in (job.spec.outcomes if show_finished else stages):
            stage, state = stages.get(name, ("integrated", ""))
            label = stage.replace("_", " ")
            if state and state != "pending":
                label += f"  /  {state}"
            if state == "blocked":
                label += f"  {job.blocked[job.spec.outcomes[name].stages[stage]]}"
            rows.append(("Outcomes", name, label))
    else:
        for name in job.spec.items:
            if not show_finished and name in job.verified:
                continue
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
        self.selection = None
        self.show_finished = False
        self.inspect = False
        self.offset = 0
        self.page = None
        self.lines = []

    def render(self, job, snapshot, status, notice, size, key=b""):
        width, height = max(2, size[0] - 1), max(1, size[1])
        available = max(1, height - 4)
        move = {b"j": 1, b"k": -1, b"\x1b[B": 1, b"\x1b[A": -1,
                b"\x1b[6~": available, b"\x1b[5~": -available}.get(key, 0)
        if key in (b"\r", b"\n"):
            self.inspect = True
        elif key in (b"\x1b", b"q"):
            self.inspect, self.offset = False, 0
        elif key == b"f" and not self.inspect:
            self.show_finished = not self.show_finished
        # Follow the same work across refreshes, even if it finishes while open.
        summary, rows = overview(job, snapshot, show_finished=self.show_finished or self.inspect, width=width)
        selected = next((i for i, row in enumerate(rows) if row[:2] == self.selection), None)
        if selected is not None:
            self.selected = selected
        elif self.selection is not None:
            if self.inspect:
                self.inspect, self.offset = False, 0
                summary, rows = overview(job, snapshot, show_finished=self.show_finished, width=width)
            self.selected = min(self.selected, len(rows) - 1)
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
            # IDs are ASCII. Size each section across all its filtered rows so
            # scrolling never moves the status column. Leave room for the status.
            widths = {}
            header = agent_columns(width, "ROLE", "TERM", "STATE", "SINCE", "ELAPSED", "WORK")
            reserves = {"Agents": header.index("ELAPSED") + 8, "Outcomes": min(26, width // 2), "Items": 8}
            for group, name, _ in rows:
                limit = max(6, width - 4 - reserves[group])
                widths[group] = min(limit, max(widths.get(group, 16), len(name)))
            for i, (group, name, label) in enumerate(rows):
                if group != section:
                    title = group.upper()
                    if group == "Agents":
                        title = f"{title:<{widths[group] + 4}}{header}"
                    body.append(title)
                    section = group
                if self.selected == i:
                    cursor = len(body)
                column = widths[group]
                display = name if len(name) <= column else name[:column - 1] + "…"
                body.append(f"{'>' if self.selected == i else ' '} {display:<{column}}  {label}")
            start = max(0, min(cursor - available // 2, len(body) - available))
            toggle = "hide finished" if self.show_finished else "show finished"
            footer = f"f {toggle}   Up/Down move   Tab section   Enter inspect"
        self.selection = rows[self.selected][:2]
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
        valid = previous = shown = shown_size = None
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
                tick = int(time.time()) if observation[0] else None
                frame = revision, size, observation, tick, self.message
                if key or frame != previous:
                    lines = view.render(job, *observation, frame[-1], size, key)
                    previous, valid = frame, revision
            except (OSError, ValueError, TypeError, LookupError, AttributeError):
                # An editor can temporarily leave a partial manifest. Keep the last good frame.
                lines = ["Team Server   Waiting for readable job data", *lines[1:]]
                previous = valid = None
            if lines != shown or size != shown_size:
                # Keep the clock ticking without clearing the whole terminal.
                full = size != shown_size
                output = ["\x1b[H\x1b[2J"] if full else []
                for i, text in enumerate(lines):
                    if not full and i < len(shown) and text == shown[i]:
                        continue
                    style = "1;36" if i == 0 else "0"
                    if not view.inspect and text.startswith("> "):
                        style = "7"
                    output.append(f"\x1b[{i + 1};1H\x1b[2K\x1b[{style}m{text}\x1b[0m")
                os.write(target, "".join(output).encode("utf-8", "replace"))
                shown, shown_size = lines, size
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
