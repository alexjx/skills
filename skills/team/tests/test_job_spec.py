"""Validate job manifests without a Herdr server."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


with patch.object(sys, "path", [str(Path(__file__).parents[1] / "scripts"), *sys.path]):
    from team_job_spec import JobSpec, nonempty, token


class JobSpecTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.plan = self.project / "plan.md"
        self.plan.write_text("- [ ] Implement\n")
        self.config_path = self.project / "watchdog.json"
        self.manifest_path = self.project / "job.json"
        self.config = {
            "run_id": "job-watchdog",
            "core_id": "core-1",
            "orchestrator": "t1",
            "agents": ["t1"],
            "label": "watchdog-job=job-watchdog",
            "plan": str(self.plan),
            "completion": str(self.project / "complete.json"),
            "state": str(self.project / "state.json"),
            "cwd_prefix": str(self.project),
        }
        self.manifest = {
            "job_id": "job-1",
            "project": str(self.project),
            "plan": str(self.plan),
            "watchdog_config": str(self.config_path),
            "orchestrator": "lead",
            "slots": {"lead": {"role": "orchestrator", "workspace": str(self.project)}},
            "items": {},
        }

    def load(self):
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.config_path.write_text(json.dumps(self.config))
        return JobSpec.load(self.manifest_path)

    def item(self, role, **kwargs):
        return {"role": role, "context": "User's change", "action": "Do the work",
                "done_when": "Checks pass", **kwargs}

    def test_loads_empty_plan_of_items_with_legacy_config(self):
        del self.config["cwd_prefix"]
        result = self.load()
        self.assertEqual(result.job_id, "job-1")
        self.assertEqual(result.plan, self.plan)
        self.assertEqual(result.watchdog_config, self.config_path)
        self.assertEqual(result.items, {})
        self.assertEqual(result.slots[result.orchestrator].role, "orchestrator")
        self.assertIsNone(result.config.cwd_prefix)

    def test_accepts_approved_slots_and_inputs_a_job_will_create(self):
        workspace = self.project / "worktrees" / "coder"
        external_skill = self.root / "skills" / "SKILL.md"
        self.manifest["slots"]["coder-1"] = {
            "role": "coder", "workspace": str(workspace), "launch": ["codex", "--no-daemon"],
            "reset": "/new", "write_scope": " src/ ",
        }
        self.manifest["items"] = {
            "design": self.item("designer"),
            "code": self.item("coder", depends_on=["design"], inputs=[str(self.project / "design.md")],
                              skills=[str(external_skill)]),
        }
        result = self.load()
        slot = result.slots["coder-1"]
        self.assertEqual((slot.workspace, slot.launch, slot.reset, slot.write_scope),
                         (workspace, ["codex", "--no-daemon"], "/new", "src/"))
        self.assertEqual(result.items["code"].depends_on, ("design",))
        self.assertEqual(result.items["code"].inputs, (self.project / "design.md",))
        self.assertEqual(result.items["code"].skills, (external_skill,))
        self.assertTrue(result.items["code"].writes)
        self.assertFalse(result.items["design"].writes)
        self.assertFalse(workspace.exists())

    def test_rejects_scope_escape_through_sibling_and_symbolic_link(self):
        sibling = self.root / "project2"
        sibling.mkdir()
        shortcut = self.project / "shortcut"
        shortcut.symlink_to(sibling, target_is_directory=True)
        for workspace in [sibling, shortcut]:
            with self.subTest(workspace=workspace), self.assertRaisesRegex(ValueError, "outside the project"):
                self.manifest["slots"]["lead"]["workspace"] = str(workspace)
                self.load()

    def test_validates_existing_plan_and_watchdog_config_alignment(self):
        self.config["plan"] = str(self.project / "other-plan.md")
        with self.assertRaisesRegex(ValueError, "same plan"):
            self.load()
        self.config["plan"] = str(self.plan)
        self.config["cwd_prefix"] = str(self.root)
        with self.assertRaisesRegex(ValueError, "cwd_prefix"):
            self.load()
        self.config["cwd_prefix"] = str(self.project)
        self.plan.unlink()
        with self.assertRaisesRegex(ValueError, "existing file inside the project"):
            self.load()

    def test_requires_exactly_one_designated_orchestrator(self):
        self.manifest["slots"]["extra"] = copy.deepcopy(self.manifest["slots"]["lead"])
        with self.assertRaisesRegex(ValueError, "exactly one orchestrator"):
            self.load()
        self.manifest["slots"].pop("lead")
        with self.assertRaisesRegex(ValueError, "exactly one orchestrator"):
            self.load()

    def test_rejects_unknown_and_cyclic_dependencies(self):
        self.manifest["items"] = {"code": self.item("coder", depends_on=["plan"])}
        with self.assertRaisesRegex(ValueError, "unknown dependencies: plan"):
            self.load()
        self.manifest["items"]["plan"] = self.item("planner", depends_on=["code"])
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            self.load()

    def test_version_two_requires_an_independent_designer_dependency(self):
        self.manifest["version"] = 2
        self.manifest["items"] = {
            "design": self.item("planner"),
            "code": self.item("coder", depends_on=["design"]),
        }
        with self.assertRaisesRegex(ValueError, "must depend directly on a designer item"):
            self.load()
        self.manifest["items"]["design"]["role"] = "designer"
        result = self.load()
        self.assertEqual(result.designer_dependencies(result.items["code"]), ("design",))

    def test_staffing_accepts_named_owners_and_requires_separate_brief_approval(self):
        self.manifest.update(version=3, designer="lead", reviewer="review-1")
        self.manifest["slots"].update({
            "review-1": {"role": "reviewer", "workspace": str(self.project)},
            "coder-1": {"role": "coder", "workspace": str(self.project)},
        })
        self.manifest["items"] = {
            "design": self.item("designer"),
            "approval": self.item("reviewer", depends_on=["design"]),
            "code": self.item("coder", depends_on=["design"]),
        }
        with self.assertRaisesRegex(ValueError, "must depend on brief approval by the designated reviewer"):
            self.load()
        self.manifest["items"]["code"]["depends_on"].append("approval")
        self.load().require_staffing()
        self.manifest["designer"] = "coder-1"
        with self.assertRaisesRegex(ValueError, "designated designer must be the orchestrator or a designer slot"):
            self.load()

    def test_rejects_unsupported_fields_and_values(self):
        for extra, error in [({"unexpected": True}, "Unknown fields"), ({"role": "writer"}, "Unknown slot"),
                             ({"launch": "codex"}, "must be an array"),
                             ({"launch": [""]}, "launch command"), ({"reset": "rm"}, "reset must be"),
                             ({"workspace": "worktree"}, "must be an absolute path")]:
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, error):
                self.manifest["slots"]["slot"] = {"role": "coder", "workspace": str(self.project), **extra}
                self.load()
        self.manifest["slots"].pop("slot")
        self.manifest["items"]["code"] = self.item("coder", writes=1)
        with self.assertRaisesRegex(ValueError, "must be a boolean"):
            self.load()

    def test_rejects_duplicate_fields_and_unsafe_tokens(self):
        self.manifest_path.write_text('{"job_id": "first", "job_id": "overwritten"}')
        with self.assertRaisesRegex(ValueError, "Duplicate manifest field: job_id"):
            JobSpec.load(self.manifest_path)
        for invalid in ["../foo", "-foo", "a/b", "a" * 65, None]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "simple ID"):
                token(invalid, "ID")
        self.assertEqual(token("Run.2_workers-1", "ID"), "Run.2_workers-1")
        with self.assertRaisesRegex(ValueError, "nonempty string"):
            nonempty("  ", "Message")


if __name__ == "__main__":
    unittest.main()
