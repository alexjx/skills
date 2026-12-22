"""Validate a Herdr job's approved slots and work items."""
from __future__ import annotations

from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import re

from team_server import Config


ROLES = {"orchestrator", "planner", "designer", "coder", "reviewer", "integrator"}
WRITING_ROLES = {"coder", "integrator"}
BLUEPRINT_VERSION = 2
STAFFING_VERSION = 3
OUTCOME_VERSION = 4
DIRECT_REVIEW_VERSION = 5
CONTRACT_VERSION = 6
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


def token(value, label) -> str:
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError(f"{label} must be a simple ID of up to 64 characters")
    return value


def nonempty(value, label) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a nonempty string")
    return value


def object_fields(value, label, *, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    missing = required - value.keys()
    unknown = value.keys() - required - set(optional)
    if missing:
        raise ValueError(f"{label} is missing: {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"Unknown fields in {label}: {', '.join(sorted(unknown))}")
    return value


def absolute_path(value, label):
    path = Path(nonempty(value, label))
    if not path.is_absolute():
        raise ValueError(f"{label} must be an absolute path")
    return path.resolve()


def read_list(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    return value


def read_role(value, label):
    role = nonempty(value, label)
    if role not in ROLES:
        raise ValueError(f"Unknown {label}: {role}")
    return role


@dataclass(frozen=True)
class Slot:
    role: str
    workspace: Path
    launch: list[str] | None
    reset: str | None
    write_scope: str
    template: str | None = None

    @classmethod
    def parse(cls, value, slot_id, project):
        label = f"slot {slot_id}"
        raw = object_fields(value, label, required={"role", "workspace"},
                            optional={"launch", "reset", "write_scope", "template"})
        role = read_role(raw["role"], f"{label} role")
        workspace = absolute_path(raw["workspace"], f"{label} workspace")
        if not workspace.is_relative_to(project):
            raise ValueError(f"{label} workspace is outside the project")

        launch = raw.get("launch")
        if launch is not None:
            launch = read_list(launch, f"{label} launch")
            if not launch or any(not isinstance(arg, str) or "\0" in arg for arg in launch):
                raise ValueError(f"{label} launch must contain a command and string arguments")
            nonempty(launch[0], f"{label} launch command")

        reset = raw.get("reset")
        if reset is not None and reset not in ("/new", "/clear"):
            raise ValueError(f"{label} reset must be /new or /clear")

        write_scope = raw.get("write_scope", "")
        if not isinstance(write_scope, str) or "\0" in write_scope:
            raise ValueError(f"{label} write_scope must be a string")
        template = token(raw["template"], "worker template") if "template" in raw else None
        if template and launch:
            raise ValueError(f"{label} cannot specify both template and launch")
        return cls(role, workspace, launch, reset, write_scope.strip(), template)


@dataclass(frozen=True)
class Item:
    role: str
    depends_on: tuple[str, ...]
    inputs: tuple[Path, ...]
    skills: tuple[Path, ...]
    context: str
    action: str
    done_when: str
    writes: bool

    @classmethod
    def parse(cls, value, item_id):
        label = f"item {item_id}"
        raw = object_fields(value, label, required={"role", "context", "action", "done_when"},
                            optional={"depends_on", "inputs", "skills", "writes"})
        role = read_role(raw["role"], f"{label} role")
        depends_on = tuple(token(dep, f"{label} dependency")
                           for dep in read_list(raw.get("depends_on", []), f"{label} depends_on"))
        if len(depends_on) != len(set(depends_on)):
            raise ValueError(f"{label} has duplicate dependencies")
        inputs = tuple(absolute_path(path, f"{label} input")
                       for path in read_list(raw.get("inputs", []), f"{label} inputs"))
        skills = tuple(absolute_path(path, f"{label} skill")
                       for path in read_list(raw.get("skills", []), f"{label} skills"))
        writes = raw.get("writes", role in WRITING_ROLES)
        if type(writes) is not bool:
            raise ValueError(f"{label} writes must be a boolean")
        if role == "orchestrator":
            raise ValueError(f"{label} must assign a worker role")
        return cls(role, depends_on, inputs, skills,
                   nonempty(raw["context"], f"{label} context"),
                   nonempty(raw["action"], f"{label} action"),
                   nonempty(raw["done_when"], f"{label} done_when"), writes)


def unique_object(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError(f"Duplicate manifest field: {key}")
        values[key] = value
    return values


@dataclass(frozen=True)
class Outcome:
    design: str
    worker: str | None
    write_scope: str
    sections: tuple[str, ...]
    stages: dict[str, str]
    tickets: tuple[str, ...] = ()


def expand_outcomes(raw, items, slots, version):
    """Compile the declared outcomes into the same graph used by the ledger."""
    if not isinstance(raw, dict):
        raise ValueError("outcomes must be an object keyed by ID")
    if any(item.role != "designer" for item in items.values()):
        raise ValueError("Outcome job items define designs only. Declare implementation work in outcomes")
    outcomes = {}
    groups = {}
    for name, value in raw.items():
        token(name, "outcome ID")
        label = f"outcome {name}"
        required = {"design", "context", "action", "done_when"}
        if version >= CONTRACT_VERSION:
            required.add("tickets")
        object_fields(value, label, required=required,
                      optional={"worker", "write_scope", "inputs", "skills", "sections", "depends_on", "integration_group"})
        design = token(value["design"], "design")
        worker = token(value["worker"], "worker") if "worker" in value else None
        if design not in items or items[design].role != "designer":
            raise ValueError(f"{label} needs a declared design")
        if worker and (worker not in slots or slots[worker].role != "coder"):
            raise ValueError(f"{label} needs a coding worker")
        scope = value.get("write_scope", slots[worker].write_scope if worker else "")
        if isinstance(scope, list):
            scope = ", ".join(nonempty(path, "scope path") for path in scope)
        if not worker or scope:
            scope = nonempty(scope, f"{label} write_scope").strip()
        group = token(value.get("integration_group", name), "integration group")
        sections = tuple(nonempty(section, "heading") for section in read_list(value.get("sections", []), "sections"))
        stages = {"design": design}
        if version < DIRECT_REVIEW_VERSION:
            stages["brief_approval"] = name + ".approve"
        stages.update(implementation=name, review=name + ".review", integration=group + ".integrate")
        tickets = tuple(nonempty(ref, "ticket reference") for ref in read_list(value.get("tickets", []), "tickets"))
        if version >= CONTRACT_VERSION and not tickets:
            raise ValueError(f"{label} needs at least one ticket reference")
        outcomes[name] = Outcome(design, worker, scope, sections, stages, tickets)
        groups.setdefault(stages["integration"], []).append(name)

    def add(ident, definition):
        token(ident, "generated stage ID")
        if ident in items:
            raise ValueError(f"Duplicate stage ID {ident}")
        items[ident] = Item.parse(definition, ident)

    for name, outcome in outcomes.items():
        value = raw[name]
        stages = outcome.stages
        prerequisites = []
        for dep in read_list(value.get("depends_on", []), "depends_on"):
            if token(dep, "outcome dependency") not in outcomes:
                raise ValueError(f"Unknown outcome dependency {dep}")
            prerequisites.append(outcomes[dep].stages["integration"])
        dependencies = [outcome.design]
        if approval := stages.get("brief_approval"):
            add(approval, dict(role="reviewer", depends_on=[outcome.design],
                context=f"Implementation brief for {name}", action="Check the brief against the plan and design.",
                done_when="Identify the approved brief or return actionable changes."))
            dependencies.append(approval)
        brief = {key: value[key] for key in ("context", "action", "done_when", "inputs", "skills") if key in value}
        add(name, dict(brief, role="coder", depends_on=[*dependencies, *dict.fromkeys(prerequisites)]))
        add(stages["review"], dict(role="reviewer", depends_on=[name, outcome.design],
            context=f"Candidate for {name}", action="Review the exact candidate against the plan and design.",
            done_when="Report the approved candidate revision and checks or request changes."))
    for ident, names in groups.items():
        names.sort()
        add(ident, dict(role="reviewer", writes=True,
            depends_on=[outcomes[name].stages["review"] for name in names],
            context="Approved outcomes: " + ", ".join(names),
            action="Integrate the approved revisions and run essential integration checks.",
            done_when="Record source and integrated revisions, checks and any deferred feature verification."))
    return outcomes


def expand_contracts(raw, items, project):
    """Compile independent review into the dependency graph used for dispatch and reopening."""
    if not isinstance(raw, dict):
        raise ValueError("contracts must be an object keyed by review stage ID")
    for name, item in items.items():
        if item.role == "designer" and not set(item.depends_on).intersection(raw):
            raise ValueError(f"Design {name} must depend on a contract review")
    for name, value in raw.items():
        token(name, "contract ID")
        if name in items:
            raise ValueError(f"Duplicate stage ID {name}")
        object_fields(value, f"contract {name}", required={"artifact", "baseline"}, optional={"depends_on"})
        path = absolute_path(value["artifact"], "contract artifact")
        if not path.is_relative_to(project):
            raise ValueError("Store the contract snapshot inside the project")
        baseline = nonempty(value["baseline"], "contract baseline")
        deps = read_list(value.get("depends_on", []), "contract dependencies")
        if any(token(dep, "upstream contract") not in raw for dep in deps):
            raise ValueError(f"Contract {name} must reference upstream contracts only")
        items[name] = Item.parse(dict(role="reviewer", inputs=[str(path)], depends_on=deps,
            context=baseline, action=f"Independently review shared contract {name}",
            done_when="Record a fresh assessment and lead approval for the exact contract revision."), name)


@dataclass(frozen=True)
class JobSpec:
    job_id: str
    project: Path
    plan: Path
    watchdog_config: Path
    config: Config
    orchestrator: str
    slots: dict[str, Slot]
    items: dict[str, Item]
    max_parallel: int | None = None
    version: int = 1
    designer: str | None = None
    reviewer: str | None = None
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    templates: dict[str, tuple[str, ...]] = field(default_factory=dict)
    withdrawn: dict[str, str] = field(default_factory=dict)
    withdrawn_items: frozenset[str] = frozenset()
    contracts: frozenset[str] = frozenset()

    def owner(self, ident):
        if ident in self.outcomes:
            return self.outcomes[ident].worker
        role = self.items[ident].role
        if role == "designer":
            return self.designer
        if role in {"reviewer", "integrator"}:
            return self.reviewer
        return None

    def local(self, item):
        return ((item.role == "designer" and self.designer == self.orchestrator)
                or (self.version >= OUTCOME_VERSION and item.role == "reviewer"
                    and self.reviewer == self.orchestrator))

    def designer_dependencies(self, item: Item) -> tuple[str, ...]:
        if self.version < BLUEPRINT_VERSION:
            return ()
        return tuple(dep for dep in item.depends_on if self.items[dep].role == "designer")

    def require_staffing(self):
        if self.version < STAFFING_VERSION:
            return
        if not self.designer or not self.reviewer:
            raise ValueError("Record the user-designated designer and reviewer before starting")

    @classmethod
    def load(cls, path: Path) -> JobSpec:
        return cls.parse(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object))

    @classmethod
    def parse(cls, raw) -> JobSpec:
        raw = object_fields(raw,
                            "job manifest", required={"job_id", "project", "plan",
                                                      "orchestrator", "slots", "items"},
                            optional={"server_config", "watchdog_config", "max_parallel", "version",
                                      "designer", "reviewer", "outcomes", "templates", "withdrawn", "contracts"})
        version = raw.get("version", 1)
        if type(version) is not int or version not in {1, BLUEPRINT_VERSION, STAFFING_VERSION, OUTCOME_VERSION, DIRECT_REVIEW_VERSION, CONTRACT_VERSION}:
            raise ValueError("Unknown job manifest version")
        job_id = token(raw["job_id"], "job_id")
        project = absolute_path(raw["project"], "project")
        plan = absolute_path(raw["plan"], "plan")
        if plan == project or not plan.is_relative_to(project) or not plan.is_file():
            raise ValueError("plan must be an existing file inside the project")

        if ("server_config" in raw) == ("watchdog_config" in raw):
            raise ValueError("Specify exactly one server_config or legacy watchdog_config")
        watchdog_config = absolute_path(raw.get("server_config", raw.get("watchdog_config")), "server_config")
        config = Config.load(watchdog_config)
        if config.plan != plan:
            raise ValueError("Team Server config and manifest must use the same plan")
        if config.cwd_prefix is not None and config.cwd_prefix != project:
            raise ValueError("Team Server config cwd_prefix must match the manifest project")

        orchestrator = token(raw["orchestrator"], "orchestrator")
        if not isinstance(raw["slots"], dict) or not isinstance(raw["items"], dict):
            raise ValueError("slots and items must be objects keyed by ID")
        slots = {token(ident, "slot ID"): Slot.parse(value, ident, project)
                 for ident, value in raw["slots"].items()}
        if {ident for ident, slot in slots.items() if slot.role == "orchestrator"} != {orchestrator}:
            raise ValueError("The manifest must name exactly one orchestrator slot")
        templates = {}
        for role, names in object_fields(raw.get("templates", {}), "templates", required=set(),
                                         optional={"coder", "designer", "reviewer"}).items():
            templates[role] = tuple(token(name, "template") for name in read_list(names, "template list"))
        for name, slot in slots.items():
            if slot.template and slot.template not in templates.get(slot.role, ()):
                raise ValueError(f"Template {slot.template} is not authorized for {slot.role}")
            if slot.role in templates and slot.launch:
                raise ValueError(f"Use an approved template for {name}")
        owners = {}
        for role in ("designer", "reviewer"):
            if role in raw:
                name = token(raw[role], role)
                if name != orchestrator and (name not in slots or slots[name].role != role):
                    raise ValueError(f"The designated {role} must be the orchestrator or a {role} slot")
                owners[role] = name
        if version >= CONTRACT_VERSION:
            if any(owner != orchestrator for owner in owners.values()) or any(
                    slot.role not in {"orchestrator", "coder"} for slot in slots.values()):
                raise ValueError("The lead owns design and review. Add only coder slots.")
            owners = dict(designer=orchestrator, reviewer=orchestrator)
        elif "contracts" in raw:
            raise ValueError("Contract reviews require version 6")
        items = {token(ident, "item ID"): Item.parse(value, ident) for ident, value in raw["items"].items()}

        outcomes = {}
        withdrawn = raw.get("withdrawn", {})
        if not isinstance(withdrawn, dict):
            raise ValueError("withdrawn must map outcome IDs to reasons")
        removed = set()
        if version >= OUTCOME_VERSION:
            if any(slot.role in {"planner", "integrator"} for slot in slots.values()):
                raise ValueError("Use orchestrator, designer, coder and reviewer slots")
            definitions = raw.get("outcomes")
            if not isinstance(definitions, dict):
                raise ValueError("outcomes must be an object keyed by ID")
            for name, reason in withdrawn.items():
                token(name, "withdrawn outcome")
                nonempty(reason, "withdrawal reason")
                if name not in definitions or not isinstance(definitions[name], dict):
                    raise ValueError(f"Unknown withdrawn outcome {name}")
                group = token(definitions[name].get("integration_group", name), "integration group")
                removed.update((name, name + ".review", group + ".integrate"))
                if version < DIRECT_REVIEW_VERSION:
                    removed.add(name + ".approve")
            outcomes = expand_outcomes({k: v for k, v in definitions.items() if k not in withdrawn}, items, slots, version)
            if version >= CONTRACT_VERSION:
                expand_contracts(raw.get("contracts", {}), items, project)
            # A shared integration can still be active. Other archived IDs retain their history.
            shared = {outcome.stages["integration"] for outcome in outcomes.values()}
            removed.difference_update(shared)
            if reused := removed.intersection(items):
                raise ValueError(f"Reserved withdrawn stage IDs: {sorted(reused)}")
        elif "outcomes" in raw:
            raise ValueError("Outcomes require a version 4 or later job")
        for ident, item in items.items():
            if missing := set(item.depends_on) - items.keys():
                raise ValueError(f"item {ident} has unknown dependencies: {', '.join(sorted(missing))}")
            if (version >= BLUEPRINT_VERSION and item.role == "coder"
                    and not any(items[dep].role == "designer" for dep in item.depends_on)):
                raise ValueError(f"item {ident} must depend directly on a designer item")
            if (STAFFING_VERSION <= version < DIRECT_REVIEW_VERSION and item.role == "coder"
                    and owners.get("reviewer") not in {None, orchestrator}
                    and not any(items[dep].role == "reviewer" for dep in item.depends_on)):
                raise ValueError(f"item {ident} must depend on brief approval by the designated reviewer")
        try:
            TopologicalSorter({ident: item.depends_on for ident, item in items.items()}).prepare()
        except CycleError as exc:
            raise ValueError(f"Item dependency cycle: {' -> '.join(exc.args[1])}") from exc

        max_parallel = raw.get("max_parallel")
        if max_parallel is not None and (type(max_parallel) is not int or max_parallel < 1):
            raise ValueError("max_parallel must be a positive integer")
        return cls(job_id, project, plan, watchdog_config, config, orchestrator, slots, items,
                   max_parallel, version, owners.get("designer"), owners.get("reviewer"), outcomes,
                   templates, withdrawn, frozenset(removed), frozenset(raw.get("contracts", {})))
