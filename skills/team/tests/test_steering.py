"""Exercise the job ledger, queue and monitoring gates together."""
import os
from unittest.mock import Mock, patch

from test_job import AgentObservation, Job, JobFixture
from team_job import execute, parser
from team_server import Engine, queue_hint, work_blocked


class SteeringTests(JobFixture):
    def setUp(self):
        super().setUp()
        self.manifest["outcomes"]["implement"].pop("worker")
        self.manifest["outcomes"]["implement"]["write_scope"] = ["src/cache", "tests/cache"]
        self.job = self.load()
        self.verify(self.job, "design", "designer", str(self.blueprint))
        self.job.record_local("implement.approve", "approved", "Reviewed", "reviewer")

    def command(self, *argv):
        args = parser().parse_args(["--job-file", str(self.path), *argv])
        return execute(self.job, args)

    def test_design_change_persists_before_interrupt_and_requires_reconciliation(self):
        ident = self.job.dispatch("implement", "coder")["message_id"]
        self.assertIn("Write scope: src/cache, tests/cache", self.job.assignments[ident]["brief"])

        def interrupt(*args):
            self.assertTrue(Job(self.path).suspended("implement"))
            raise RuntimeError("Worker unavailable")
        self.runtime.interrupt_worker.side_effect = interrupt
        result = self.command("design", "revise", "design", "--reason", "New contract")
        self.assertIn("unconfirmed", result["pending"][ident]["status"])
        self.job = Job(self.path, runtime=self.runtime)
        self.assertEqual(self.job.queue({})[0]["state"], "suspended")
        self.assertEqual(self.job.compact(self.job.status())["outcomes"]["implement"][1], "suspended")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "suspended"):
            self.job.start(ident)
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.job.resolve(ident, "verified", "Stale work", "abc", True, False)
        with self.assertRaisesRegex(ValueError, "active assignments"):
            self.job.reopen("design", "New contract")
        self.job.resolve(ident, "retry", "Saved checkpoint", None, True, False)
        self.job.reopen("design", "Rebuild")
        self.assertFalse(self.job.suspended("implement"))
        self.assertNotIn("implement.approve", self.job.verified)
        self.assertIn("blueprint", self.job.queue({})[0]["reason"])
        self.assertEqual(self.job.state["revision_history"][0]["reason"], "New contract")

    def test_revision_drain_preserves_report_but_prevents_stale_acceptance(self):
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
        self.command("design", "revise", "design", "--reason", "Changed", "--drain")
        self.runtime.interrupt_worker.assert_not_called()
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.report(ident, "Checkpoint abc")
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.job.resolve(ident, "verified", "Reviewed", "abc", False, False)
        self.job.resolve(ident, "retry", "Kept checkpoint abc", None, False, False)
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.job.dispatch("implement", "coder")
        with self.assertRaisesRegex(ValueError, "revision"):
            self.job.decide("complete", "Not done")

    def test_all_branches_blocked_silences_every_channel_until_reopened(self):
        ident = self.job.dispatch("implement", "coder")["message_id"]
        self.job.resolve(ident, "blocked", "Missing requirement", None, True, False)
        self.assertTrue(work_blocked(self.job))
        self.assertEqual(queue_hint(self.path, {}), ("", False, True))
        engine = Engine(self.job.spec.config, "t9")
        send = Mock(return_value={"turn": 1})
        for now in range(0, 900, 10):
            engine.step({"t1": "working" if now < 700 else "idle", "t2": "error"}, now, send, blocked=True)
        send.assert_not_called()
        self.assertEqual(engine.state["steering"], "blocked")
        self.manifest["outcomes"]["independent"] = dict(self.manifest["outcomes"]["implement"])
        self.assertFalse(work_blocked(self.load()))
        self.job.reopen("implement", "User supplied input")
        self.assertFalse(work_blocked(self.job))
        engine.step({"t1": "idle", "t2": "error"}, 910, send)
        self.assertEqual(engine.state["steering"], "enabled")
        send.assert_called_once()

    def test_a_busy_worker_does_not_hide_available_capacity(self):
        snapshot = {"t1": AgentObservation("idle"), "t2": AgentObservation("working"),
                    "t3": AgentObservation("idle")}
        hint, actionable, blocked = queue_hint(self.path, snapshot)
        self.assertFalse(blocked)
        self.assertTrue(actionable)
        engine = Engine(self.job.spec.config, "t9")
        send = Mock(return_value={"turn": 1})
        for now in range(0, 80, 10):
            engine.step({k: v.status for k, v in snapshot.items()}, now, send, hint=hint, actionable=True)
        send.assert_called_once()
        self.assertIn("Dispatch implement", send.call_args.args[0])
        self.assertIn("coder", send.call_args.args[0])

    def test_job_block_persists_and_cannot_be_overwritten_by_completion(self):
        self.job.decide("blocked", "Waiting for user")
        self.runtime.server_status.return_value = {"ready": False, "state": "blocked"}
        self.assertEqual(self.command("server", "status")["steering"], "blocked")
        with self.assertRaisesRegex(ValueError, "already blocked"):
            self.job.decide("complete", "Wrong")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "terminal"):
            self.command("server", "clear-block")
        engine = Engine(self.job.spec.config, "t9")
        send = Mock()
        self.assertEqual(engine.step({"t1": "working", "t2": "error"}, 0, send), "blocked")
        send.assert_not_called()
