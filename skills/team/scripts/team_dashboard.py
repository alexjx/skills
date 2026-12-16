"""Read-only two-view Team Server console. No Herdr calls or writes to the job."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import select
import sys
import termios
import threading
import time
import tty
import unicodedata

from team_efficiency import efficiency
from team_queue import queue_summary
from team_protocol import blueprint_lines, parse_message


def wrap(text, width, *, words=False):
    """Bound every terminal line and strip controls from reports and notices."""
    for source in text.splitlines() or [""]:
        line, used, split = [], 0, 0
        for char in source:
            if not char.isprintable():
                char = " "
            size = 2 if unicodedata.east_asian_width(char) in "WF" else 1
            if used + size > width:
                if words and char == " " and any(c != " " for c in line):
                    yield "".join(line).rstrip()
                    line, used, split = [], 0, 0
                    continue
                if words and split:
                    yield "".join(line[:split]).rstrip()
                    line = line[split:]
                    used = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
                    split = 0
                if used + size > width:
                    yield "".join(line)
                    line, used, split = [], 0, 0
            if words and char == " " and line and line[-1] != " ":
                split = len(line) + 1
            line.append(char)
            used += size
        yield "".join(line)


def state_times(since_ms, now_ms):
    if type(since_ms) is not int or not 0 < since_ms <= now_ms:
        return "-", "-"
    since = time.strftime("%H:%M:%S", time.localtime(since_ms / 1000))
    return since, duration(now_ms - since_ms)


def duration(ms):
    if ms is None:
        return "-"
    hours, rest = divmod(ms // 1000, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours < 100 else f"{hours // 24}d {hours % 24:02}h"


def column(text, width):
    """Fit an ASCII identifier without shifting the columns to its right."""
    if len(text) > width:
        return text[:width - 1] + "…"
    return text.ljust(width)


def clip(text, width):
    """Indicate truncation in the fixed-height overview. Details retain the full text."""
    line = next(wrap(text, width))
    if len(line) < len(text):
        return next(wrap(line, width - 1)) + "…"
    return line


STATE_COLORS = {
    "working": 36, "active": 36, "monitoring": 36, "starting": 36,
    "ready": 32, "done": 32, "verified": 32, "integrated": 32, "complete": 32,
    "waiting": 33, "pending": 33, "draining": 33, "replacing": 33, "removing": 33,
    "reported": 35, "changed": 35, "suspended": 35,
    "blocked": 31, "steering blocked": 31, "error": 31, "missing": 31, "expired": 31,
    "idle": 90, "deferred": 90, "finished": 90, "unbound": 90, "unknown": 90,
    "standby": 90, "stopped": 90, "waiting for job data": 33, "orchestrator_finished": 31,
}


@dataclass(frozen=True)
class StateLabel:
    text: str
    state: str
    offset: int = 0

    def row(self, prefix, base):
        return prefix + self.text, (base, len(prefix) + self.offset, self.state)


def paint(text, style):
    """Apply trusted terminal styles only after sanitizing and clipping the row."""
    if isinstance(style, tuple):
        style, start, state = style
        color = STATE_COLORS.get(state)
        if color and text.startswith(state, start):
            end = start + len(state)
            restore = "0" if style == "0" else f"0;{style}"
            text = (f"{text[:start]}\x1b[1;{color}m{text[start:end]}"
                    f"\x1b[{restore}m{text[end:]}")
    return f"\x1b[{style}m{text}\x1b[0m"


def agent_columns(width, template, terminal, state, since, elapsed, work):
    if width < 30:
        return StateLabel(state, state)
    identity = column(template, min(22, width // 4)) + "  " if width >= 55 else ""
    term = column(terminal, 6) + "  " if width >= 96 else ""
    timing = f"{since:<8}  " if width >= 74 else ""
    text = f"{identity}{term}{column(state, 10)}  {timing}{elapsed:<8}  {work}".rstrip()
    return StateLabel(text, state, len(identity + term))


def workers(job, snapshot, width):
    tasks = {}
    for row in job.active_status().values():
        phase = "reported " if row["report"] else "awaiting ack " if row["started"] is False else ""
        tasks[row["worker"]] = phase + row["item"]
    now_ms = time.time_ns() // 1_000_000
    for name, slot in job.spec.slots.items():
        if name in job.state.get("retired", {}):
            continue
        terminal = job.terminals.get(name)
        change = job.state.get("draining", {}).get(name)
        if not terminal and not change and name not in tasks:
            continue
        state = "unbound" if not terminal else "unknown"
        observation = snapshot.get(terminal)
        if observation:
            state = observation.quiet_status or observation.status or "unknown"
        if change:
            state = {"replace": "replacing", "remove": "removing"}.get(change["action"], "draining")
        since, elapsed = state_times(observation.since_ms if observation and not change else None, now_ms)
        yield name, agent_columns(width, slot.template or slot.role, terminal or "-", state,
                                  since, elapsed, tasks.get(name, "-"))


def matches(item, name, query):
    return any(query in text.casefold() for text in (name, item.context, item.action, item.done_when))


def interval(start, end):
    if type(start) is int and type(end) is int and 0 < start <= end:
        return end - start
    return None


def task_times(assignments, now_ms):
    """Sum worker intervals by stage. Never present partial history as a total."""
    totals = {}
    for record in assignments.values():
        if record.get("started") is False:
            continue
        item = record["item"]
        end = record.get("reported_at")
        if "report" not in record and "resolution" not in record:
            end = now_ms
        spent = interval(record.get("started_at"), end)
        previous = totals.get(item, 0)
        totals[item] = previous + spent if previous is not None and spent is not None else None
    return totals


def assignment_timing(record):
    dispatched, started = record.get("dispatched_at"), record.get("started_at")
    reported, resolved = record.get("reported_at"), record.get("resolved_at")
    return (f"Dispatch delay {duration(interval(dispatched, started))}  "
            f"Worker time {duration(interval(started, reported))}\n"
            f"Resolution delay {duration(interval(reported, resolved))}  "
            f"Total {duration(interval(dispatched, resolved))}")


def queue_columns(space, worker_width, state, worker, elapsed, reason):
    if space < 20:
        return state
    owner = column(worker or "-", worker_width) + "  " if space >= 22 + worker_width else ""
    detail = reason if space >= 28 + worker_width else ""
    return f"{state:<10}  {owner}{elapsed:<8}  {detail or ''}".rstrip()


def message_body(text):
    try:
        return parse_message(text).body
    except ValueError:
        return text


def embedded_briefs(key, value):
    try:
        briefs = json.loads(value)
    except (ValueError, RecursionError):
        return
    if key == "Implementation brief":
        briefs = {key: briefs}
    if not isinstance(briefs, dict) or not all(isinstance(v, dict) and v for v in briefs.values()):
        return
    for name, fields in briefs.items():
        lines = []
        for field, content in fields.items():
            if isinstance(content, list):
                content = ", ".join(map(str, content))
            if content:
                lines.append(f"{field.replace('_', ' ').capitalize()}: {content}")
        yield f"Outcome  /  {name}" if key == "Outcome briefs" else key, "\n".join(lines)


def brief_sections(text):
    """Only elide setup and reply instructions for the known assignment layout."""
    body = message_body(text)
    setup, start, rest = body.partition("\n\nContext: ")
    task, end, _ = rest.rpartition("\n\nRequired final action: ")
    if not (setup.startswith("Herdr core: ") and start and end):
        yield "Brief", body
        return
    _, _, prerequisites = setup.partition("\n\nVerified prerequisites:\n")
    title, lines = "Context", []
    embedded = []
    for line in task.splitlines():
        key, sep, value = line.partition(": ")
        if sep and key in ("Outcome briefs", "Implementation brief"):
            briefs = list(embedded_briefs(key, value))
            if briefs:
                embedded.extend(briefs)
                continue
        if sep and key in ("Action", "Done when", "Write scope", "Previous decision", "Reopened"):
            if any(lines):
                yield title, "\n".join(lines)
            title, lines = key, [value]
        else:
            lines.append(line)
    if any(lines):
        yield title, "\n".join(lines)
    yield from embedded
    if prerequisites:
        yield "Verified prerequisites", prerequisites


def efficiency_sections(report):
    def number(value):
        return "-" if value is None else f"{value:,.2f}" if isinstance(value, float) else f"{value:,}"

    def counts(values):
        return ", ".join(f"{key} {value}" for key, value in values.items()) or "none"

    tokens, guides, wait = report["tokens"], report["guides"], report["redispatch"]
    yield None, "Delivery"
    yield "", f"Integrated {report['accepted_outcomes']}    Wall time {duration(report['wall_clock_ms'])}"
    yield "", (f"Handoffs {report['handoffs']}    Per outcome {number(report['handoffs_per_accepted_outcome'])}\n"
               f"Redispatch wait {duration(wait['wait_ms'])} across {wait['intervals']} retries "
               f"({wait['unmeasured_intervals']} unmeasured)")
    yield "", f"Retries by reason    {counts(report['retry_reasons'])}"
    yield "", f"Review returns {report['review_findings']}    Reopens    {counts(report['reopened_outcomes'])}"
    yield None, "Worker readings"
    yield "", (f"Characters {guides['characters']:,}    Repeated {guides['repeated_characters']:,}    "
               f"Unmeasured assignments {guides['unmeasured_assignments']}")
    yield None, "Tokens"
    yield "", (f"Leader {number(tokens['leader'])}    Workers {number(tokens['workers'])}\n"
               f"Total {number(tokens['total'])}    Per outcome {number(tokens['per_accepted_outcome'])}")
    for label, key in (("Missing", "missing_slots"), ("Stale", "stale_slots")):
        if tokens[key]:
            yield "", label + "    " + ", ".join(tokens[key])


def sections(job, section, name, raw):
    if section == "Efficiency":
        report = efficiency(job)
        if raw:
            yield "", json.dumps(report, indent=2, ensure_ascii=False)
        else:
            yield from efficiency_sections(report)
        return
    items = set()
    if section == "Agents":
        slot = job.spec.slots[name]
        yield "", f"Role       {slot.role}    Terminal  {job.terminals.get(name, '-')}"
        if slot.template:
            yield "", f"Template   {slot.template}"
        if replacement := job.state.get("draining", {}).get(name, {}).get("template"):
            yield "", f"Replacing with  {replacement}"
        yield "", f"Workspace  {slot.workspace}"
        if slot.write_scope:
            yield "", f"Scope      {slot.write_scope}"
    else:
        item = job.spec.items[name]
        outcome = job.spec.outcomes.get(name)
        items = set(outcome.stages.values()) if outcome else {name}
        if outcome:
            yield "", f"Design  {outcome.design}"
            if outcome.write_scope:
                yield "", f"Scope   {outcome.write_scope}"
            if outcome.sections:
                yield "", "Sections  " + ", ".join(outcome.sections)
        if item.depends_on:
            yield "Depends on", "\n".join(
                f"{dep}  {'verified' if dep in job.verified else 'pending'}" for dep in item.depends_on)
        for ident in sorted(items & job.state.get("reopened", {}).keys()):
            if ident not in job.verified:
                yield f"Reopened  {ident}", job.state["reopened"][ident]
        for ident in sorted(items & job.blocked.keys()):
            yield f"Blocked  {ident}", job.blocked[ident]
        if item.context:
            yield "Context", item.context
        yield "Action", item.action
        yield "Acceptance", item.done_when
    for ident, record in reversed(job.assignments.items()):
        if section == "Agents":
            if record["worker"] != name or "resolution" in record:
                continue
        elif record["item"] not in items:
            continue
        yield None, f"{ident}  /  {record['worker']}"
        if not raw and "dispatched_at" in record:
            yield "Timing", assignment_timing(record)
        if resolution := record.get("resolution"):
            verdict = resolution["decision"]
            if verdict == "verified" and job.verified.get(record["item"], {}).get("assignment") != ident:
                verdict = "previously verified"
            if reason := resolution.get("retry_reason"):
                verdict += "  /  " + reason
            if diagnosis := resolution.get("diagnosis"):
                yield "Diagnosis", diagnosis
            yield f"Decision  /  {verdict}  {resolution.get('artifact') or ''}".rstrip(), resolution["evidence"]
        else:
            yield "", f"Assignment  {record['delivery']}"
        if report := record.get("report"):
            yield f"Report  /  {report['delivery']}", report["text"] if raw else message_body(report["text"])
        brief = record.get("brief") or (record.get("text") if "delivery" in record else None)
        if brief:
            if raw:
                yield "Brief", brief
            else:
                yield from brief_sections(brief)
        if blueprint := record.get("blueprint"):
            yield "Blueprint", blueprint["text"]


def details(job, section, name, width=80, raw=False):
    """Keep trusted styles and section offsets separate from ledger text."""
    rows, anchors = [], []
    width = min(width, 88) if not raw else width
    indent = "  " if width >= 12 else ""
    for title, text in sections(job, section, name, raw):
        if title is None:
            rows.append(("", "0"))
            anchors.append(len(rows))
            for line in wrap("─ " + text, width):
                rows.append((line, "1;36"))
            continue
        if title:
            for line in wrap(title, width, words=True):
                rows.append((line, "1"))
        for source, level, heading in blueprint_lines(text):
            if level and heading and not raw:
                source = heading
            for line in wrap(source.expandtabs(4), width - len(indent), words=not raw):
                rows.append((indent + line if line else "", "1" if level and not raw else "0"))
    return rows, anchors


HOME = {b"\x1b[H", b"\x1bOH", b"\x1b[1~", b"\x1b[7~"}
END = {b"\x1b[F", b"\x1bOF", b"\x1b[4~", b"\x1b[8~"}


def move(index, key, page, last):
    if key in HOME:
        return 0
    if key in END:
        return last
    step = {b"j": 1, b"k": -1, b"\x1b[B": 1, b"\x1b[A": -1,
            b"\x1b[6~": page, b"\x1b[5~": -page}.get(key, 0)
    return max(0, min(index + step, last))


@dataclass
class Cursor:
    """Track a row by identity across updates and scroll only at viewport edges."""
    name: str | None = None
    index: int = 0
    start: int = 0

    def update(self, names, key, page):
        if self.name in names:
            self.index = names.index(self.name)
        self.index = move(self.index, key, page, max(0, len(names) - 1))
        self.name = names[self.index] if names else None
        self.start = max(0, self.index - page + 1, min(self.start, self.index, len(names) - page))


class View:
    def __init__(self):
        self.roster = Cursor()
        self.queue = Cursor()
        self.on_queue = False
        self.show_finished = False
        self.searching = False
        self.query = ""
        self.inspect = False
        self.show_efficiency = False
        self.offset = 0
        self.page = None
        self.lines = []
        self.anchors = []
        self.raw = False
        self.styles = []

    def search(self, key):
        if self.searching:
            if key == b"\x1b":
                self.searching, self.query = False, ""
            elif key in (b"\r", b"\n"):
                self.searching = False
            elif key in (b"\x7f", b"\x08"):
                self.query = self.query[:-1]
            elif key and (value := key.decode(errors="ignore")).isprintable():
                self.query += value
            return b""
        if key == b"/":
            self.searching, self.on_queue = True, True
        elif key == b"\x1b":
            self.query = ""
        elif key == b"f":
            self.show_finished = not self.show_finished
        elif key == b"\t":
            self.on_queue = not self.on_queue
        return key

    def render(self, job, snapshot, status, notice, size, key=b""):
        width, height = max(2, size[0] - 1), max(1, size[1])
        agents = dict(workers(job, snapshot, width))
        tasks = job.queue(snapshot)
        if self.inspect:
            # Keep an open task readable when it finishes, but close a withdrawn row.
            cursor = self.queue if self.on_queue else self.roster
            exists = any(row["item"] == cursor.name for row in tasks) if self.on_queue else cursor.name in agents
            if key in (b"\x1b", b"q") or not (exists or self.show_efficiency):
                self.show_efficiency = False
                self.inspect, self.offset, self.page = False, 0, None
                key = b""
        title = StateLabel(status, status).row(f"Team Server   {job.spec.job_id}   /   ", "1;36")
        available = max(1, height - 2 - bool(notice))
        if not self.inspect:
            key = self.search(key)
            body, footer = self.overview(job, agents, tasks, width, available, key)
            if key == b"e":
                self.inspect = self.show_efficiency = True
                self.raw = False
            if key in (b"\r", b"\n") and (self.queue if self.on_queue else self.roster).name:
                self.inspect = True
        if self.inspect:
            body, footer = self.reader(job, agents, tasks, width, available, key)
        rows = [title, *body[:available]]
        rows.extend([("", "0")] * (available - len(body)))
        if notice:
            rows.append((notice, "1;33"))
        rows.append((footer, "0"))
        self.styles = [style for _, style in rows]
        return [clip(text, width) for text, _ in rows[:height]]

    def overview(self, job, agents, tasks, width, available, key):
        counts = queue_summary(job, tasks)
        unit, finished = counts["unit"], counts["finished"]
        summary = f"Queue   {finished}/{len(tasks)} {unit}"
        if self.query:
            summary += f"   {counts['remaining']} unfinished overall"
        if not self.show_finished and finished:
            tasks = [row for row in tasks if row["state"] != unit]
            if not self.query:
                summary += f"   {finished} hidden"
        if self.query:
            query = self.query.casefold()
            tasks = [row for row in tasks if matches(job.spec.items[row["item"]], row["item"], query)]
        # Reserve a row for the queue even on a short console. Only scroll the
        # roster if the terminal cannot physically fit all of the workers.
        headers = available >= 5
        slots = available - 1 - 2 * headers
        roster_height = min(len(agents), max(1, slots - 1))
        page = max(1, slots - roster_height)
        self.roster.update(list(agents), b"" if self.on_queue else key, roster_height)
        self.queue.update([row["item"] for row in tasks], key if self.on_queue else b"", page)
        agent_width = min(max(8, max(map(len, agents), default=0)), max(6, min(18, width // 6)))
        header = agent_columns(width, "TEMPLATE", "TERM", "STATE", "SINCE", "ELAPSED", "TASK")
        rows = [(f"  {'AGENTS':<{agent_width}}  {header.text}", "1")] if headers else []
        for name in list(agents)[self.roster.start:self.roster.start + roster_height]:
            selected = not self.on_queue and self.roster.name == name
            prefix = f"{'> ' if selected else '  '}{column(name, agent_width)}  "
            rows.append(agents[name].row(prefix, "0"))

        start = self.queue.start
        visible = tasks[start:start + page]
        if len(tasks) > page or self.query:
            span = f"{start + 1}–{start + len(visible)} of {len(tasks)}" if visible else "0 matches"
            summary += " " * max(2, width - len(summary) - len(span)) + span
        rows.append((summary, "1;36"))
        # Measure across the whole filtered queue so scrolling never shifts the columns.
        longest = max((len(row["item"]) for row in tasks), default=0)
        name_width = max(5, width - 14) if width < 41 else min(max(10, longest), 42, width * 2 // 5)
        worker_width = min(16, width // 5, max(8, max(map(len, agents), default=0)))
        space = width - name_width - 4
        times = task_times(job.assignments, time.time_ns() // 1_000_000)
        labels = queue_columns(space, worker_width, "STATE", "WORKER", "ELAPSED", "DETAIL")
        if headers:
            rows.append((f"  {'TASK':<{name_width}}  {labels}", "1"))
        for row in visible:
            selected = self.on_queue and self.queue.name == row["item"]
            name = column(row["item"], name_width)
            label = queue_columns(space, worker_width, row["state"], row["worker"],
                                  duration(times.get(row["item"])), row["reason"])
            prefix = f"{'> ' if selected else '  '}{name}  "
            rows.append(StateLabel(label, row["state"]).row(prefix, "0"))
        if not tasks:
            empty = "No matching tasks" if self.query else "No unfinished tasks" if finished else "Queue empty"
            rows.append((f"  {empty}", "0"))

        toggle = "hide finished" if self.show_finished else "show finished"
        footer = f"Tab  Enter inspect  e efficiency  / search  f {toggle}"
        if width < 76:
            footer = "Tab  Enter  e stats  / find  f finished"
        if self.searching:
            footer = f"/{self.query}▏   Enter apply   Esc clear"
        elif self.query:
            footer = f"/{self.query}   Esc clear   Enter inspect   f {toggle}"
        if counts["running"] and not self.searching:
            footer = "x stop queue   " + footer
        return rows, footer

    def reader(self, job, agents, tasks, width, available, key):
        if self.show_efficiency:
            section, name = "Efficiency", "Efficiency"
            label, reason = StateLabel(job.spec.job_id, ""), ""
        elif self.on_queue:
            name = self.queue.name
            section = "Outcomes" if name in job.spec.outcomes else "Items"
            task = next(row for row in tasks if row["item"] == name)
            label = StateLabel("  ".join(filter(None, (task["state"], task["worker"]))), task["state"])
            reason = task["reason"]
        else:
            section, name = "Agents", self.roster.name
            label = agents[name]
            reason = ""
        if key == b"r":
            self.raw = not self.raw
            self.offset = 0
        page = job, section, name, width, self.raw
        if self.show_efficiency or (page, reason) != self.page:
            self.lines, self.anchors = details(*page)
            if reason:
                prefix = [(line, "1") for line in wrap(reason, width, words=True)]
                self.lines = prefix + self.lines
                self.anchors = [i + len(prefix) for i in self.anchors]
            self.page = page, reason
        count = max(1, available - 1)
        last = max(0, len(self.lines) - count)
        if key == b"]":
            self.offset = next((i for i in self.anchors if i > self.offset), last)
        elif key == b"[":
            self.offset = next((i for i in reversed(self.anchors) if i < self.offset), 0)
        self.offset = move(self.offset, key, count, last)
        start = self.offset
        mode = "reader" if self.raw else "raw"
        position = f"{start + 1}-{min(start + count, len(self.lines))}/{len(self.lines)}"
        footer = f"Esc back   r {mode}   {position}   [ ] section   Up/Down scroll   PgUp/PgDn"
        return [label.row(f"{name}  /  ", "1"), *self.lines[start:start + count]], footer


def read_key(source):
    """Read one key, including UTF-8 search text and CSI/SS3 navigation keys."""
    key = os.read(source, 1)
    if key == b"\x1b":
        if select.select([source], [], [], 0.03)[0]:
            key += os.read(source, 1)
            if key in (b"\x1b[", b"\x1bO"):
                while len(key) < 10 and select.select([source], [], [], 0.03)[0]:
                    char = os.read(source, 1)
                    key += char
                    if not char or char.isalpha() or char == b"~":
                        break
    elif key and key[0] >= 0xc2:
        for _ in range(1 + (key[0] >= 0xe0) + (key[0] >= 0xf0)):
            if select.select([source], [], [], 0.03)[0]:
                key += os.read(source, 1)
    return key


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
        from team_job import Job, state_path, stop_from_dashboard
        view = View()
        confirming = None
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
                if confirming and key:
                    if key == b"y":
                        try:
                            stop_from_dashboard(self.path, confirming)
                        except (OSError, ValueError, RuntimeError, LookupError) as exc:
                            self.notice(f"Stop failed. {exc}")
                        else:
                            self.notice("Queue stopped. Current assignments preserved.")
                            job = Job(self.path)
                    confirming, key = None, b""
                    previous = None
                elif key == b"x" and not view.inspect and not view.searching:
                    confirming = job.state.get("queue_run")
                    key = b""
                if not job.state.get("queue_run") and observation[1] in {"monitoring", "steering blocked"}:
                    observation = observation[0], "standby"
                tick = int(time.time()) if observation[0] else None
                frame = revision, size, observation, tick, confirming, self.message
                if key or frame != previous:
                    frame_lines = view.render(job, *observation, frame[-1], size, key)
                    lines = list(zip(frame_lines, view.styles))
                    if confirming:
                        prompt = "Stop queue? y confirm   any other key cancels"
                        lines[-1] = (clip(prompt, size[0] - 1), "1;33")
                    previous, valid = frame, revision
            except (OSError, ValueError, TypeError, LookupError, AttributeError):
                # An editor can temporarily leave a partial manifest. Keep the last good frame.
                lines = [("Team Server   Waiting for readable job data", "1;36"), *lines[1:]]
                previous = valid = None
            if lines != shown or size != shown_size:
                # Keep the clock ticking without clearing the whole terminal.
                full = size != shown_size
                output = ["\x1b[H\x1b[2J"] if full else []
                for i, (text, style) in enumerate(lines):
                    if not full and i < len(shown) and lines[i] == shown[i]:
                        continue
                    output.append(f"\x1b[{i + 1};1H\x1b[2K{paint(text, style)}")
                os.write(target, "".join(output).encode("utf-8", "replace"))
                shown, shown_size = lines, size
            if select.select([source], [], [], 0.3)[0]:
                key = read_key(source)
                if not key:
                    break
            else:
                key = b""
