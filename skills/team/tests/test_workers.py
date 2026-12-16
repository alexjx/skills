"""Exercise template-backed job changes through the actual job CLI parser."""
import json
import os
import subprocess
from unittest.mock import patch

from test_job import JobFixture
from team_job import Job, execute, parser


class RosterTests(JobFixture):
    def setUp(self):
        super().setUp()
        self.manifest["templates"] = {"coder": ["local", "hosted"], "designer": ["design-alt"]}
        self.runtime.templates.return_value = {"local": "Local coder", "hosted": "Hosted coder",
                                               "design-alt": "Design", "other": "Not approved"}
        self.runtime.launch_worker.return_value = "t4"
        self.job = self.load()

    def cli(self, *args):
        parsed = parser().parse_args(["--job-file", str(self.path), *args])
        return execute(self.job, parsed)

    def test_template_catalog_policy_and_workspace(self):
        entries = self.cli("templates")["templates"]
        self.assertEqual(entries[0], {"name": "local", "description": "Local coder", "roles": ["coder"]})
        self.assertEqual(entries[-1]["roles"], [])
        before = self.path.read_bytes()
        for bad in ("design-alt", "other", "not-installed"):
            with self.assertRaisesRegex(ValueError, "not authorized"):
                self.cli("worker", "add", "extra", "--template", bad)
        del self.runtime.templates.return_value["local"]
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.cli("worker", "add", "extra", "--template", "local")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t2"}):
            with self.assertRaisesRegex(ValueError, "orchestrator"):
                self.cli("worker", "add", "extra", "--template", "hosted")
        self.runtime.launch_worker.assert_not_called()
        self.assertEqual(before, self.path.read_bytes())
        workspace = self.project / "other"
        workspace.mkdir()
        added = self.cli("worker", "add", "extra", "--template", "hosted", "--workspace", str(workspace))
        self.assertEqual(added, {"worker": "extra", "terminal": "t4"})
        call = self.runtime.launch_worker.call_args
        self.assertEqual(call.args[2:], (workspace, ["hosted"], "coder"))
        self.assertEqual(call.kwargs, {"template": "hosted"})
        self.assertEqual(json.loads(self.path.read_text())["slots"]["extra"]["template"], "hosted")
        self.job.release("extra")
        self.assertNotIn("extra", self.job.spec.slots)
        self.assertNotIn("extra", self.job.status()["unbound_slots"])
        self.assertNotIn("worker_history", self.job.state)
        self.runtime.launch_worker.side_effect = RuntimeError("Interrupted")
        with self.assertRaisesRegex(RuntimeError, "Interrupted"):
            self.cli("worker", "add", "extra", "--template", "hosted", "--workspace", str(workspace))
        retry_name = self.runtime.launch_worker.call_args.args[1]
        self.assertNotEqual(call.args[1], retry_name)
        self.job = Job(self.path, runtime=self.runtime)
        self.runtime.verify_route.return_value[1]["foreground"]["cwd"] = str(workspace)
        with self.assertRaisesRegex(ValueError, "approved slot template"):
            self.job.bind("extra", "t4")
        self.runtime.launch_worker.side_effect = None
        self.job.launch("extra")
        self.assertEqual(self.runtime.launch_worker.call_args.args[1], retry_name)
        self.assertNotIn("extra", self.job.state["pending_launch"])

    def test_retirement_keeps_managed_slot_only_until_cleanup(self):
        for args in (["init", "-q"], ["-c", "user.name=Fixture", "-c", "user.email=test@example.com",
                                      "-c", "commit.gpgSign=false", "commit", "-qm", "Base", "--allow-empty"]):
            subprocess.run(["git", "-C", self.project, *args], check=True)
        self.cli("worker", "add", "extra", "--template", "local")
        self.assertIn("extra", self.job.state["worktrees"])
        self.assertTrue(self.job.slot("extra").workspace.is_dir())
        self.assertEqual(self.cli("worker", "remove", "extra"), {"retired": "extra"})
        self.assertIn("extra", self.job.state["worktrees"])
        self.assertNotIn("extra", self.job.terminals)
        shown = self.cli("worker", "show", "extra")
        self.assertTrue(shown["retired"])
        self.assertNotIn("events", shown)
        self.assertNotIn("assignments", shown)
        with self.assertRaisesRegex(ValueError, "retired"):
            self.job.launch("extra")
        self.cli("worktree", "remove", "extra")
        self.assertNotIn("extra", self.job.state["retired"])
        self.assertNotIn("extra", Job(self.path).spec.slots)

    def test_drain_and_resume_block_new_work(self):
        self.cli("worker", "drain", "designer")
        with self.assertRaisesRegex(ValueError, "draining"):
            self.job.dispatch("design", "designer")
        self.cli("worker", "resume", "designer")
        self.assertIsNone(self.job.eligibility("design", "designer"))
        ident = self.job.dispatch("design", "designer")["message_id"]
        with self.assertRaisesRegex(ValueError, "active assignment"):
            self.cli("worker", "replace", "designer", "--template", "design-alt")
        pending = self.cli("worker", "replace", "designer", "--template", "design-alt", "--drain")
        self.assertEqual(pending["reconcile"], [ident])
        self.runtime.interrupt_worker.assert_not_called()
        self.runtime.retire_worker.assert_not_called()

    def test_unconfirmed_interrupt_never_resolves_or_loses_assignment(self):
        ident = self.job.dispatch("design", "designer")["message_id"]
        self.runtime.interrupt_worker.return_value = "still_working"
        result = self.cli("worker", "replace", "designer", "--template", "design-alt", "--interrupt")
        self.assertEqual(result["interrupt"], "still_working")
        self.assertEqual(result["reconcile"], [ident])
        self.runtime.interrupt_worker.assert_called_once_with("t1", "t2", self.project)
        self.job = Job(self.path, runtime=self.runtime)
        with self.assertRaisesRegex(ValueError, "active assignment"):
            self.cli("worker", "apply", "designer")
        self.runtime.retire_worker.assert_not_called()
        self.assertEqual(self.job.terminals["designer"], "t2")
        self.job.resolve(ident, "retry", "Checkpoint inspected", None, True, False, retry_reason="runtime")
        self.runtime.launch_worker.side_effect = RuntimeError("Launch interrupted")
        with self.assertRaisesRegex(RuntimeError, "Launch interrupted"):
            self.cli("worker", "apply", "designer")
        self.assertNotIn("designer", self.job.terminals)
        self.runtime.launch_worker.side_effect = None
        self.job = Job(self.path, runtime=self.runtime)
        self.assertEqual(self.cli("worker", "apply", "designer"),
                         {"worker": "designer", "terminal": "t4", "template": "design-alt"})
        self.runtime.retire_worker.assert_called_once_with("t1", "t2", self.project)
        self.assertNotIn("designer", self.job.contexts)
        self.assertNotIn("designer", self.job.state["draining"])
        self.assertEqual(self.job.assignments[ident]["resolution"]["decision"], "retry")
