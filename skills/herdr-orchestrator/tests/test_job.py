"""Exercise the job ledger without a running Herdr core."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hc_job import Job, execute, init, state_path
from hc_protocol import parse_message
from hc_watchdog import AgentObservation, read_decision


class JobTests(unittest.TestCase):
    def setUp(self):
        caller = patch.dict("os.environ", {"HC_TERMINAL_ID": "t1"})
        caller.start()
        self.addCleanup(caller.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.plan = self.project / "plan.md"
        self.plan.write_text("- [ ] Design <!-- hc:item design -->\n- [ ] Implement <!-- hc:item implement -->\n")
        self.blueprint = self.project / "cache-blueprint.md"
        self.blueprint.write_text("# Cache blueprint\n\nInvalidate on update and delete.\n")
        self.path = self.project / "job.json"
        self.runtime = Mock()
        terminal = {"foreground": {"cwd": str(self.project)}, "status": {"state": "idle"}}
        self.runtime.verify_route.return_value = (terminal, terminal)
        self.runtime.watchdog_status.return_value = {"ready": True}
        self.runtime.send.return_value = {"turn": 4}
        self.runtime.members.return_value = {ident: AgentObservation("idle") for ident in ("t1", "t2", "t3")}
        args = SimpleNamespace(id="cache-job", orchestrator="lead", project=self.project,
                               plan=self.plan, terminal="t1", watchdog_config=None)
        with patch("hc_job.discover_core", return_value="test-core"), patch("hc_job.Runtime", return_value=self.runtime):
            init(args, self.path)
        self.manifest = json.loads(self.path.read_text())
        self.manifest.update(designer="designer", reviewer="lead")
        self.manifest["slots"].update({
            "designer": {"role": "designer", "workspace": str(self.project)},
            "coder": {"role": "coder", "workspace": str(self.project), "write_scope": "src and tests"},
        })
        self.manifest["items"].update({
            "design": {"role": "designer", "context": "Cache", "action": "Design the change", "done_when": "Blueprint linked"},
            "implement": {"role": "coder", "context": "Cache", "action": "Implement", "done_when": "Tests pass",
                          "depends_on": ["design"]},
        })
        job = self.load()
        job.start()
        job.bind("designer", "t2")
        job.bind("coder", "t3")
        for worker in ("designer", "coder"):
            job.mark_context(worker, None, "Fresh prompt verified")

    def load(self):
        self.path.write_text(json.dumps(self.manifest))
        return Job(self.path, runtime=self.runtime)

    def verify(self, job, item, worker, artifact):
        ident = job.dispatch(item, worker)["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": job.terminals[worker]}):
            job.start(ident)
            job.report(ident, "Completed and verified")
        job.resolve(ident, "verified", "Evidence inspected", artifact, False, False)
        return ident

    def test_dependencies_and_linked_checklist_through_completion_and_recovery(self):
        job = self.load()
        self.assertEqual(job.status()["ready"], {"design": ["designer"]})
        with self.assertRaisesRegex(ValueError, "unverified dependencies"):
            job.dispatch("implement", "coder")
        self.verify(job, "design", "designer", str(self.blueprint))
        ident = self.verify(job, "implement", "coder", "abcdef123456")
        assignment = parse_message(job.message_record(ident)[0]["brief"])
        self.assertIn(str(self.blueprint), assignment.body)
        self.assertIn("Write scope: src and tests", assignment.body)
        with self.assertRaisesRegex(ValueError, "fully checked"):
            job.decide("complete", "Final test run passed")
        self.assertCountEqual(job.sync_checklist()["updated"], ["design", "implement"])
        self.assertEqual(job.decide("complete", "Final test run passed"), {"decision": "complete"})
        self.assertEqual(read_decision(job.spec.config), "complete")
        job.reopen("design", "Blueprint requires revision")
        job.sync_checklist()
        self.assertIsNone(read_decision(job.spec.config))
        self.assertEqual(job.lint()["checklist"], {"checked": 0, "total": 2})

    def test_ambiguous_send_and_duplicate_report_are_not_replayed(self):
        job = self.load()
        self.runtime.send.side_effect = subprocess.TimeoutExpired("hc send", 10)
        with self.assertRaises(subprocess.TimeoutExpired):
            job.dispatch("design", "designer")
        job = self.load()
        ident, info = next(iter(job.status()["active"].items()))
        self.assertEqual(info["delivery"], "uncertain")
        with self.assertRaisesRegex(ValueError, "active assignment"):
            job.dispatch("design", "designer")
        self.assertEqual(self.runtime.send.call_count, 1)
        job.recover_delivery(ident, "observed", "Worker displayed the assignment")
        self.runtime.send.side_effect = None
        outcome = "Plan ready"
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            job.start(ident)
            job.report(ident, outcome)
            self.load().report(ident, outcome)
        self.assertEqual(self.runtime.send.call_count, 2)
        message = parse_message(job.message_record(f"{ident}.report")[0]["text"])
        self.assertEqual(message.in_response_to, ident)
        self.assertEqual((message.sender.terminal, message.recipient.terminal), ("t2", "t1"))

    def test_open_assignment_supplies_required_guides_and_gates_outcome(self):
        extra = self.project / "task-guide.md"
        extra.write_text("Apply the cache plan.")
        self.manifest["items"]["design"]["skills"] = [str(extra)]
        job = self.load()
        ident = job.dispatch("design", "designer")["message_id"]
        notice = self.runtime.send.call_args.args[2]
        lookup = SimpleNamespace(command="message", message_id=ident)
        self.assertIn(f"start --assignment {ident}", notice)
        self.assertNotIn("Action: Design the change", notice)
        self.assertIn("Action: Design the change", execute(job, lookup)["brief"])
        with self.assertRaisesRegex(ValueError, "assigned Herdr terminal t2"):
            job.start(ident)
        with self.assertRaisesRegex(ValueError, "must open assignment"):
            job.resolve(ident, "verified", "Checkpoint verified", "plan.md", True, False)

        extra.write_text("Later task guide revision.")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            self.assertEqual(execute(job, lookup), {"text": notice})
            with self.assertRaisesRegex(ValueError, "load the required guides"):
                job.report(ident, "Plan ready\n\nSkills read: everything")
            opened = job.start(ident)
            self.assertTrue(opened["guides"][0]["path"].endswith("roles/designer.md"))
            self.assertEqual(opened["guides"][1], {"path": str(extra), "text": "Apply the cache plan."})
            self.assertIn("Action: Design the change", opened["assignment"])
            self.assertEqual(self.load().start(ident), opened)
            self.load().report(ident, "Plan ready")
        self.assertTrue(self.load().status()["active"][ident]["started"])

    def test_orchestrator_must_load_current_guides_before_dispatch(self):
        job = self.load()
        del job.state["orchestrator_guides"]
        with self.assertRaisesRegex(ValueError, "Run job start"):
            job.dispatch("design", "designer")
        guides = job.start()["guides"]
        self.assertEqual([Path(guide["path"]).name for guide in guides],
                         ["SKILL.md", "reviewer.md"])
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            with self.assertRaisesRegex(ValueError, "assigned Herdr terminal t1"):
                job.dispatch("design", "designer")
        self.assertIn("message_id", job.dispatch("design", "designer"))

    def test_coder_opens_verified_blueprint_snapshot_from_independent_designer(self):
        job = self.load()
        with self.assertRaisesRegex(ValueError, "already assigned to a different slot"):
            job.bind("designer", "t3")
        with self.assertRaisesRegex(ValueError, "unverified dependencies: design"):
            job.dispatch("implement", "coder")
        design = job.dispatch("design", "designer")["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            job.start(design)
            job.report(design, f"Blueprint: {self.blueprint}")
        with self.assertRaisesRegex(ValueError, "must be an absolute path"):
            job.resolve(design, "verified", "Reviewed blueprint", "deadbeef", False, False)
        job.resolve(design, "verified", "Reviewed blueprint", str(self.blueprint), False, False)
        approved_text = self.blueprint.read_text()
        self.blueprint.write_text("Unverified edits")
        job = self.load()
        implementation = job.dispatch("implement", "coder")["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t3"}):
            guides = job.start(implementation)["guides"]
        self.assertEqual(guides[1], {"path": str(self.blueprint), "text": approved_text})

    def test_initialized_job_cannot_remove_the_designer_requirement(self):
        self.manifest.pop("version")
        with self.assertRaisesRegex(ValueError, "version differs"):
            self.load()

    def test_start_requires_explicit_user_role_designations(self):
        for role in ("designer", "reviewer"):
            with self.subTest(role=role):
                owner = self.manifest.pop(role)
                with self.assertRaisesRegex(ValueError, "user-designated"):
                    self.load().start()
                self.manifest[role] = owner

    def test_orchestrator_can_serve_as_designated_designer_and_reviewer(self):
        job = self.load()
        with self.assertRaisesRegex(ValueError, "designated as designer"):
            job.record_blueprint("design", str(self.blueprint), "Reviewed the blueprint")
        job.release("designer")
        self.manifest["slots"].pop("designer")
        self.manifest["designer"] = "lead"
        job = self.load()
        self.assertEqual([Path(guide["path"]).name for guide in job.start()["guides"]],
                         ["SKILL.md", "designer.md", "reviewer.md"])
        with self.assertRaisesRegex(ValueError, "unverified dependencies: design"):
            job.dispatch("implement", "coder")
        result = execute(job, SimpleNamespace(command="record-blueprint", item="design",
                                             artifact=str(self.blueprint), evidence="Verified blueprint"))
        self.assertEqual(result["decision"], "verified")
        job = self.load()
        dispatch = job.dispatch("implement", "coder")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t3"}):
            opened = job.start(dispatch["message_id"])
        self.assertEqual(opened["guides"][1], {"path": str(self.blueprint), "text": self.blueprint.read_text()})

    def test_dispatch_preserves_active_work_and_obeys_watchdog_and_concurrency(self):
        self.manifest["max_parallel"] = 1
        self.manifest["items"]["follow-up-design"] = {
            **self.manifest["items"]["design"], "action": "Design a separate change"}
        job = self.load()
        self.runtime.watchdog_status.return_value = {"ready": False}
        with self.assertRaisesRegex(ValueError, "watchdog"):
            job.dispatch("design", "designer")
        self.runtime.watchdog_status.return_value = {"ready": True}
        self.verify(job, "design", "designer", str(self.blueprint))
        job.mark_context("designer", "follow-up-design", "Separate design context verified")
        job.dispatch("follow-up-design", "designer")
        with self.assertRaisesRegex(ValueError, "concurrency"):
            job.dispatch("implement", "coder")
        with self.assertRaisesRegex(ValueError, "active assignment"):
            job.release("designer")
        self.manifest["items"]["follow-up-design"]["action"] = "Unreviewed scope change"
        with self.assertRaisesRegex(ValueError, "changed the scope"):
            self.load().lint()

    def test_pending_reset_requires_fresh_context_evidence(self):
        self.manifest["slots"]["designer"]["reset"] = "/new"
        job = self.load()
        job.reset("designer", "Idle prompt and no draft")
        self.runtime.reset_worker.assert_called_once_with("t1", "t2", "/new")
        with self.assertRaisesRegex(ValueError, "pending reset"):
            self.load().reset("designer", "Retry")
        with self.assertRaisesRegex(ValueError, "context"):
            job.dispatch("design", "designer")
        self.load().mark_context("designer", None, "New session displayed")
        self.assertEqual(self.load().status()["ready"], {"design": ["designer"]})

    def test_sync_preserves_unlinked_rows_fences_line_endings_and_permissions(self):
        self.plan.write_bytes(b"- [x] Design <!-- hc:item design -->\r\n- [x] Unlinked\r\n"
                              b"```md\r\n- [x] Sample <!-- hc:item sample -->\r\n```\r\n")
        self.plan.chmod(0o644)
        job = self.load()
        self.assertEqual(job.sync_checklist(), {"updated": ["design"]})
        self.assertIn(b"- [ ] Design <!-- hc:item design -->\r\n- [x] Unlinked\r\n", self.plan.read_bytes())
        self.assertIn(b"- [x] Sample", self.plan.read_bytes())
        self.assertEqual(self.plan.stat().st_mode & 0o777, 0o644)
        self.assertTrue(state_path(self.path).exists())
