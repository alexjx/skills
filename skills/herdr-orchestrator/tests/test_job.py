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
from hc_job import Job, init, state_path
from hc_protocol import parse_message
from hc_watchdog import AgentObservation, read_decision


class JobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.plan = self.project / "plan.md"
        self.plan.write_text("- [ ] Plan <!-- hc:item plan.report -->\n- [ ] Implement <!-- hc:item implement -->\n")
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
        self.manifest["slots"].update({
            "planner": {"role": "planner", "workspace": str(self.project)},
            "coder": {"role": "coder", "workspace": str(self.project), "write_scope": "src and tests"},
        })
        self.manifest["items"].update({
            "plan.report": {"role": "planner", "context": "Cache", "action": "Plan the change", "done_when": "Plan linked"},
            "implement": {"role": "coder", "context": "Cache", "action": "Implement", "done_when": "Tests pass",
                          "depends_on": ["plan.report"]},
        })
        job = self.load()
        job.bind("planner", "t2")
        job.bind("coder", "t3")
        for worker in ("planner", "coder"):
            job.mark_context(worker, None, "Fresh prompt verified")

    def load(self):
        self.path.write_text(json.dumps(self.manifest))
        return Job(self.path, runtime=self.runtime)

    def verify(self, job, item, worker, artifact):
        ident = job.dispatch(item, worker)["message_id"]
        job.report(ident, "Completed and verified\n\nSkills read: herdr-orchestrator, hc --skill")
        job.resolve(ident, "verified", "Evidence inspected", artifact, False, False)
        return ident

    def test_dependencies_and_linked_checklist_through_completion_and_recovery(self):
        job = self.load()
        self.assertEqual(job.status()["ready"], {"plan.report": ["planner"]})
        with self.assertRaisesRegex(ValueError, "unverified dependencies"):
            job.dispatch("implement", "coder")
        self.verify(job, "plan.report", "planner", "/verified/program-plan.md")
        ident = self.verify(job, "implement", "coder", "abcdef123456")
        assignment = parse_message(job.message_record(ident)[0]["text"])
        self.assertIn("/verified/program-plan.md", assignment.body)
        self.assertIn("Write scope: src and tests", assignment.body)
        with self.assertRaisesRegex(ValueError, "fully checked"):
            job.decide("complete", "Final test run passed")
        self.assertCountEqual(job.sync_checklist()["updated"], ["plan.report", "implement"])
        self.assertEqual(job.decide("complete", "Final test run passed"), {"decision": "complete"})
        self.assertEqual(read_decision(job.spec.config), "complete")
        job.reopen("plan.report", "Plan requires revision")
        job.sync_checklist()
        self.assertIsNone(read_decision(job.spec.config))
        self.assertEqual(job.lint()["checklist"], {"checked": 0, "total": 2})

    def test_ambiguous_send_and_duplicate_report_are_not_replayed(self):
        job = self.load()
        self.runtime.send.side_effect = subprocess.TimeoutExpired("hc send", 10)
        with self.assertRaises(subprocess.TimeoutExpired):
            job.dispatch("plan.report", "planner")
        job = self.load()
        ident, info = next(iter(job.status()["active"].items()))
        self.assertEqual(info["delivery"], "uncertain")
        with self.assertRaisesRegex(ValueError, "active assignment"):
            job.dispatch("plan.report", "planner")
        self.assertEqual(self.runtime.send.call_count, 1)
        job.recover_delivery(ident, "observed", "Worker displayed the assignment")
        self.runtime.send.side_effect = None
        outcome = "Plan ready\n\nSkills read: hc --skill"
        job.report(ident, outcome)
        self.load().report(ident, outcome)
        self.assertEqual(self.runtime.send.call_count, 2)
        message = parse_message(job.message_record(f"{ident}.report")[0]["text"])
        self.assertEqual(message.in_response_to, ident)
        self.assertEqual((message.sender.terminal, message.recipient.terminal), ("t2", "t1"))

    def test_dispatch_preserves_active_work_and_obeys_watchdog_and_concurrency(self):
        self.manifest["max_parallel"] = 1
        self.manifest["items"]["implement"]["depends_on"] = []
        job = self.load()
        self.runtime.watchdog_status.return_value = {"ready": False}
        with self.assertRaisesRegex(ValueError, "watchdog"):
            job.dispatch("implement", "coder")
        self.runtime.watchdog_status.return_value = {"ready": True}
        job.dispatch("plan.report", "planner")
        with self.assertRaisesRegex(ValueError, "concurrency"):
            job.dispatch("implement", "coder")
        with self.assertRaisesRegex(ValueError, "active assignment"):
            job.release("planner")
        self.manifest["items"]["plan.report"]["action"] = "Unreviewed scope change"
        with self.assertRaisesRegex(ValueError, "changed the scope"):
            self.load().lint()

    def test_pending_reset_requires_fresh_context_evidence(self):
        self.manifest["slots"]["planner"]["reset"] = "/new"
        job = self.load()
        job.reset("planner", "Idle prompt and no draft")
        self.runtime.reset_worker.assert_called_once_with("t1", "t2", "/new")
        with self.assertRaisesRegex(ValueError, "pending reset"):
            self.load().reset("planner", "Retry")
        with self.assertRaisesRegex(ValueError, "context"):
            job.dispatch("plan.report", "planner")
        self.load().mark_context("planner", None, "New session displayed")
        self.assertEqual(self.load().status()["ready"], {"plan.report": ["planner"]})

    def test_sync_preserves_unlinked_rows_fences_line_endings_and_permissions(self):
        self.plan.write_bytes(b"- [x] Plan <!-- hc:item plan.report -->\r\n- [x] Unlinked\r\n"
                              b"```md\r\n- [x] Sample <!-- hc:item sample -->\r\n```\r\n")
        self.plan.chmod(0o644)
        job = self.load()
        self.assertEqual(job.sync_checklist(), {"updated": ["plan.report"]})
        self.assertIn(b"- [ ] Plan <!-- hc:item plan.report -->\r\n- [x] Unlinked\r\n", self.plan.read_bytes())
        self.assertIn(b"- [x] Sample", self.plan.read_bytes())
        self.assertEqual(self.plan.stat().st_mode & 0o777, 0o644)
        self.assertTrue(state_path(self.path).exists())
