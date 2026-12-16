"""Render and read the job handoff messages exchanged through Herdr."""
from dataclasses import dataclass
from pathlib import Path
import re
import shlex

from team_server import ROLE_NAME, TERMINAL_ID

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
MESSAGE_KIND = re.compile(r"[A-Z][A-Z0-9_]*")
REQUIRED_HEADERS = {"Type", "Subject", "Job/item", "Message ID", "From", "To"}
REPLY_HEADER = "In response to"
SKILLS_SECTION = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+|[-*][ \t]+)?\**Skills read\**[ \t]*"
    r"(?::\**[ \t]*(?P<inline>[^\n]*))?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
REFERENCES = Path(__file__).resolve().parents[1] / "references"
ROLE_GUIDES = {
    "coder": "roles/worker.md",
    "reviewer": "roles/reviewer.md",
    "designer": "roles/designer.md",
    "integrator": "roles/reviewer.md",
}
JOB_SCRIPT = Path(__file__).resolve().with_name("team_job.py")


def single_line(value, name):
    if (not isinstance(value, str) or not value.strip() or "\x00" in value
            or value.splitlines() != [value]):
        raise ValueError(f"{name} must be nonempty single-line text")
    return value.strip()


def identifier(value, name, pattern=IDENTIFIER):
    value = single_line(value, name)
    if not pattern.fullmatch(value):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


@dataclass(frozen=True)
class Endpoint:
    agent: str
    terminal: str
    role: str

    def __post_init__(self):
        for field, pattern in (("agent", IDENTIFIER), ("terminal", TERMINAL_ID), ("role", ROLE_NAME)):
            value = getattr(self, field)
            if identifier(value, field, pattern) != value:
                raise ValueError(f"Invalid {field}: {value!r}")

    @classmethod
    def parse(cls, value):
        parts = [part.strip() for part in value.split("|")]
        if len(parts) != 3:
            raise ValueError("Endpoints must use Agent ID | terminal ID | role")
        return cls(*parts)

    def __str__(self):
        return f"{self.agent} | {self.terminal} | {self.role}"


@dataclass(frozen=True)
class Message:
    kind: str
    subject: str
    job_item: str
    message_id: str
    sender: Endpoint
    recipient: Endpoint
    in_response_to: str | None
    body: str

    def render(self):
        headings = [
            f"Type: {self.kind}",
            f"Subject: {self.subject}",
            f"Job/item: {self.job_item}",
            f"Message ID: {self.message_id}",
        ]
        if self.in_response_to is not None:
            headings.append(f"{REPLY_HEADER}: {self.in_response_to}")
        headings.extend((f"From: {self.sender}", f"To: {self.recipient}", "", self.body))
        return "\n".join(headings)


def parse_message(text):
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("Expected a text message")
    header, separator, body = text.replace("\r\n", "\n").partition("\n\n")
    if not separator or not body.strip():
        raise ValueError("Message requires a header, blank line, and body")

    fields = {}
    for line in header.split("\n"):
        name, colon, value = line.partition(":")
        if not colon or name not in REQUIRED_HEADERS | {REPLY_HEADER} or name in fields:
            raise ValueError(f"Invalid or duplicate message header: {name!r}")
        fields[name] = single_line(value, name)
    if missing := REQUIRED_HEADERS - fields.keys():
        raise ValueError(f"Missing message headers: {', '.join(sorted(missing))}")

    parts = fields["Job/item"].split("/")
    if len(parts) != 2 or any(not IDENTIFIER.fullmatch(part) for part in parts):
        raise ValueError("Job/item must contain a job ID and an item ID")
    in_response_to = fields.get(REPLY_HEADER)
    return Message(
        identifier(fields["Type"], "message type", MESSAGE_KIND),
        fields["Subject"],
        fields["Job/item"],
        identifier(fields["Message ID"], "message ID"),
        Endpoint.parse(fields["From"]),
        Endpoint.parse(fields["To"]),
        identifier(in_response_to, "response ID") if in_response_to is not None else None,
        body,
    )


def absolute_path(path, name):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError(f"{name} must be an absolute path")
    single_line(str(path), name)
    return path


def body_text(value, name, *, optional=False):
    if not isinstance(value, str) or "\x00" in value or (not optional and not value.strip()):
        raise ValueError(f"{name} must contain text")
    return value.strip()


def guide_paths(role, skills=()):
    if role in {"orchestrator", "planner"}:
        guide = REFERENCES.parent / "SKILL.md"
    elif role in ROLE_GUIDES:
        guide = REFERENCES / ROLE_GUIDES[role]
    else:
        raise ValueError(f"Unknown assignment role: {role}")
    return tuple(dict.fromkeys([
        guide,
        *(absolute_path(path, "Required reading") for path in skills),
    ]))


def read_guide(path):
    content = path.read_bytes().decode("utf-8")
    body_text(content, str(path))
    return {"path": str(path), "text": content}


def load_guides(role, skills=()):
    return [read_guide(path) for path in guide_paths(role, skills)]


def blueprint_lines(text):
    """Yield each line with its ATX heading level and name outside code fences."""
    fence = None
    for line in text.splitlines(keepends=True):
        level, name = 0, None
        if fence:
            if re.fullmatch(r" {0,3}" + fence + fence[0] + r"*\s*", line):
                fence = None
        elif marker := re.match(r" {0,3}(`{3,}|~{3,})", line):
            fence = marker[1]
        elif heading := re.match(r" {0,3}(#{1,6})(?=\s|$)(.*)", line):
            level = len(heading[1])
            name = re.sub(r"\s+#+\s*$", "", heading[2]).strip()
        yield line, level, name


def validate_blueprint(guide):
    missing = {"Architecture", "Components", "Interfaces", "Implementation", "Verification"}
    parents = {}
    for line, level, name in blueprint_lines(guide["text"]):
        if level:
            parents = {depth: title for depth, title in parents.items() if depth < level}
            parents[level] = name
        elif line.strip().casefold() not in {"", "n/a", "none", "tbd", "todo", "unchanged"}:
            missing.difference_update(parents.values())
    if missing:
        raise ValueError("Missing or empty blueprint sections: " + ", ".join(sorted(missing)))


def scoped_blueprint(guide, sections):
    """Select named Markdown subtrees from the verified snapshot in source order."""
    if not sections:
        return guide
    wanted = set(sections) | {"Shared"}
    found = set()
    selected = []
    depth = 7  # Keep the preamble until the first heading of any level.
    for line, level, name in blueprint_lines(guide["text"]):
        if level:
            if level <= depth:
                depth = 0
            if name in wanted:
                if name in found:
                    raise ValueError(f"Ambiguous blueprint heading: {name}")
                found.add(name)
                depth = depth or level
        if depth:
            selected.append(line)
    if missing := set(sections) - found:
        raise ValueError("Missing blueprint headings: " + ", ".join(sorted(missing)))
    return {"path": guide["path"], "text": "".join(selected)}


def job_command(job_file, *args):
    return shlex.join(["uv", "run", "--no-project", str(JOB_SCRIPT), "--job-file", str(job_file), *args])


CODER_VERSION = 7
CODER_FORMAT = f"Coder reply format v{CODER_VERSION}"
CODER_FIELDS = {
    "READY": {
        "Context": "what changed, where to review it and which behavior or risk to check",
        "Candidate": "reviewable revision",
        "Checks": "commands and observed results or evidence path",
    },
    "BLOCKED": {
        "Reason": "why you cannot proceed after trying authorized alternatives",
        "Missing": "resource, permission or dependency",
        "Prerequisite": "specific outside intervention or question about a conflicting requirement",
        "Provider": "other owner or service that must supply it",
        "Prevented": "specific assigned action you cannot perform without it",
        "Evidence": "attempts, observed failure and alternatives tried",
        "Checkpoint": "revision or local path",
    },
}
CODER_REPLY = CODER_FORMAT + """
Keep working while any authorized step remains. Finish implementation, write and run missing tests,
investigate failures, fix what you can and rerun affected checks. Keep checkpoints local.
Choose a defensible in-scope implementation and document assumptions for review. Never ask for a design ruling.
Finish all independent work first. Send exactly one matching reply in the order shown.
READY delivers the complete candidate for independent review.
BLOCKED requires an outside prerequisite. For a proven scope conflict use Missing: dependency,
Provider: Lead and ask in Prerequisite whether the requirement applies. Build in-scope code and tests yourself.
Replace every placeholder. After confirming delivery, end your turn and leave the session open.

""" + "\n\n".join(
    "\n".join([status, *(f"{key}: <{hint}>" for key, hint in fields.items())])
    for status, fields in CODER_FIELDS.items()
)


def validate_blocker(values):
    # Reject clear contradictions. The lead still verifies scope and provider evidence.
    if re.fullmatch(r"(?:can|may|should) (?:i|we) (?:continue|proceed)[?？. ]*", values["Prerequisite"], re.I):
        raise ValueError("Continue authorized work without asking permission")
    if values["Provider"].casefold().strip(" .") in {
            "i", "me", "myself", "self", "worker", "the worker", "coder", "the coder", "no one", "nobody"}:
        raise ValueError("Continue work you own. BLOCKED requires an outside provider.")
    if (re.search(r"\b(?:no (?:safe |actual |genuine )?external (?:blocker|dependency)|"
                  r"unfinished in[- ]scope implementation)\b",
                  values["Reason"] + "\n" + values["Prerequisite"], re.I)
            or re.match(r"(?:continue (?:the )?implementation\b|(?:finish|complete) (?:the )?assigned work\b)",
                        values["Prerequisite"], re.I)):
        raise ValueError("Continue the assigned implementation and checks. Do not relabel unfinished work as a dependency.")


def validate_coder_reply(outcome, version=CODER_VERSION):
    status, *lines = outcome.splitlines()
    fields = CODER_FIELDS.get(status)
    if not fields:
        raise ValueError(CODER_REPLY)
    # Honor the instructions already delivered to workers on older assignments.
    if version == 6 and status == "BLOCKED":
        fields = ("Reason", "Missing", "Prerequisite", "Evidence", "Checkpoint")
    if version == 5 and status == "BLOCKED":
        fields = ("Reason", "Question", "Prerequisite", "Evidence", "Checkpoint")
    if version < 5:
        keys = ("Candidate", "Checks")
        if status != "READY":
            extra = {1: ("Why",), 2: (), 3: ("Prerequisite",)}
            keys = ("Question", *extra[min(version, 3)], "Evidence", "Checkpoint")
        fields = ("Reason", *keys) if version in (2, 4) else keys
    if len(lines) != len(fields):
        hint = (" Resume work unless an outside provider must act." if version >= 7 and status == "BLOCKED" else "")
        raise ValueError(f"Use exactly one {status} reply with fields {', '.join(fields)}.{hint}")
    values = {}
    for line, field in zip(lines, fields):
        key, _, value = line.partition(":")
        value = value.strip()
        values[field] = value
        if key != field or not value or re.fullmatch(r"<.*>", value):
            raise ValueError(f"Expected a completed {field}: line in {status}")
        if field == "Missing" and value.casefold() not in {"resource", "permission", "dependency"}:
            raise ValueError("Use Missing: resource, permission or dependency. Resolve implementation choices locally.")
        if field == "Question" and not re.fullmatch(r".*[^?？\s]\s*[?？]+", value):
            raise ValueError("Ask a specific question ending in ? or ？")
        if version < 5:
            continue
        # Catch clear non-answers. The orchestrator still verifies the evidence.
        answer = value.casefold().rstrip(".。?？").strip()
        if answer in {"none", "n/a", "todo", "tbd", "pending", "unfinished", "unknown", "-"} or not answer:
            raise ValueError(f"Supply a concrete {field} or continue working")
        if field == "Checks" and re.fullmatch(
                r"(?:(?:tests|checks) )?(?:not run(?: yet)?|not tested|skipped|failed|not started)", answer):
            raise ValueError("Run the required checks and investigate failures before reporting READY")
        if field == "Question" and re.fullmatch(r"(?:can|may|should) (?:i|we) (?:continue|proceed)", answer):
            raise ValueError("Continue authorized work without asking permission")
    if version >= 7 and status == "BLOCKED":
        validate_blocker(values)


def report_status(body):
    """Recognize questions consistently, including older free-text blocker reports."""
    for status in ("DESIGN QUESTION", "BLOCKED"):
        if re.match(rf"{status}\b", body.lstrip()):
            return status
    return None


def render_assignment(kind, *, job_id, item_id, message_id, sender, recipient, job_file, plan,
                      core_id, project, workspace, context, action, done_when, skills, dependencies,
                      follows=None, snapshots=None, continuation=None):
    kind = identifier(kind, "assignment type", MESSAGE_KIND)
    if (kind == "WORKER_OUTCOME" or sender.role != "orchestrator" or recipient.role == "orchestrator"
            or sender.agent == recipient.agent or sender.terminal == recipient.terminal):
        raise ValueError("An assignment must go from the orchestrator to a worker")
    job_id = identifier(job_id, "job ID")
    item_id = identifier(item_id, "item ID")
    message_id = identifier(message_id, "message ID")
    if follows is not None:
        follows = identifier(follows, "prior message ID")
    core_id = single_line(core_id, "Herdr core ID")
    job_file = absolute_path(job_file, "Job file")
    plan = absolute_path(plan, "Job plan")
    workspace = absolute_path(workspace, "Workspace")
    scope = absolute_path(project, "Project prefix") if project is not None else "exact working directory match"
    context = body_text(context, "Assignment context", optional=True)
    action = body_text(action, "Assignment action")
    done_when = body_text(done_when, "Assignment acceptance criteria")
    reading = guide_paths(recipient.role, skills)
    outcome_file = job_file.parent / f"{message_id}.outcome.md"
    reply = job_command(job_file, "report", "--assignment", message_id, "--outcome-file", str(outcome_file))

    retained = snapshots is not None and continuation is not None
    if retained:
        body = [f"Continue from {identifier(continuation, 'prior assignment ID')}.", f"Workspace: {workspace}"]
    else:
        body = [
            f"Herdr core: {core_id}",
            f"Project prefix: {scope}",
            f"Workspace: {workspace}",
            f"Job plan: {plan}",
        ]
    if snapshots is None:
        body.extend(("", "Assignment readings:", *(f"- {path}" for path in reading)))
    else:
        body.extend(("", "Before work, acknowledge this assignment. Expect started=true.",
                     job_command(job_file, "ack", "--assignment", message_id)))
        for guide in snapshots:
            body.extend(("", f"Reading: {guide['path']}", guide["text"].rstrip()))
    if dependencies:
        body.extend(("", "Verified prerequisites:",
                     *(f"- {item}: {evidence}" for item, evidence in dependencies.items())))
    body.extend((
        "",
        f"Context: {context}",
        f"Action: {action}",
        f"Done when: {done_when}",
        "",
    ))
    if snapshots is None:
        body.append(f"Required final action: Write your outcome to {outcome_file}.")
    if recipient.role == "coder":
        # Inline worker guides already contain the ordered examples for both outcomes.
        body.append(CODER_REPLY if snapshots is None else CODER_FORMAT)
    elif not retained:
        body.append("Report the exact revision or artifact, results, checks and gaps. "
                    "Start blockers with BLOCKED and give the missing input, reason, attempts and checkpoint.")
    if recipient.role == "coder":
        body.append("Resolve design gaps locally even if a reading says to escalate. Build missing in-scope prerequisites.")
    body.append("Team overrides generic parent reporting instructions. Never use hc send or send progress, "
                "checkpoint or stuck messages. Continue working. Only the final job report below notifies the lead.")
    if snapshots is not None:
        body.append("Write the --outcome-file, run the command and confirm the .report ID.")
    body.extend(("", reply))
    return Message(kind, f"{kind.replace('_', ' ').capitalize()} for {item_id}", f"{job_id}/{item_id}",
                   message_id, sender, recipient, follows, "\n".join(body)).render()


def render_report(assignment, outcome, *, require_skills_read=True):
    message = parse_message(assignment)
    if (message.kind == "WORKER_OUTCOME" or message.sender.role != "orchestrator"
            or message.recipient.role == "orchestrator" or message.sender.agent == message.recipient.agent
            or message.sender.terminal == message.recipient.terminal):
        raise ValueError("A report must respond to an orchestrator assignment")
    outcome = body_text(outcome, "Outcome")
    if message.recipient.role == "coder":
        if report_status(outcome) == "DESIGN QUESTION":
            raise ValueError("Choose an in-scope default, finish the candidate and document the assumption in READY")
        instructions = message.body.splitlines()
        for version in range(CODER_VERSION, 0, -1):
            if f"Coder reply format v{version}" in instructions:
                validate_coder_reply(outcome, version)
                break
    if require_skills_read:
        skills = SKILLS_SECTION.search(outcome)
        if skills is None or not ((skills.group("inline") or "").strip() or outcome[skills.end():].strip()):
            raise ValueError("Outcome requires a Skills read section listing what was read")
    item_id = message.job_item.split("/", 1)[1]
    return Message("WORKER_OUTCOME", f"{item_id} outcome", message.job_item, f"{message.message_id}.report",
                   message.recipient, message.sender, message.message_id, outcome).render()
