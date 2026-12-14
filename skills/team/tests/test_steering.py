"""Exercise the job ledger, queue and monitoring gates together."""
import json
import os
from unittest.mock import Mock, patch

from test_job import AgentObservation, Job, JobFixture
from team_job import execute, parser
from team_server import DeliveryNotAttempted, Engine, Steering, queue_hint, work_blocked


class SteeringTests(JobFixture):
    def setUp(self):
        super().setUp()
        self.manifest["outcomes"]["implement"].pop("worker")
        self.manifest["outcomes"]["implement"]["write_scope"] = ["src/cache", "tests/cache"]
        self.job = self.load()
        self.verify(self.job, "design", "designer", str(self.blueprint))
        self.job.record_local("implement.approve", "approved", "Reviewed", "reviewer")
        self.command("queue", "stop")

    def command(self, *argv):
        args = parser().parse_args(["--job-file", str(self.path), *argv])
        return execute(self.job, args)

    def test_empty_and_populated_queue_stay_quiet_until_execution_starts(self):
        manifest = self.path.read_bytes()
        self.path.write_text(json.dumps(dict(self.manifest, outcomes={}, items={})))
        engine = Engine(self.job.spec.config, "t9")
        send = Mock(return_value={"turn": 1})
        with patch.object(engine.client, "has_recent_hc_message", return_value=False) as history:
            for now in range(0, 900, 10):
                snapshot = {"t1": "working" if now < 700 else "idle"}
                if now >= 800:
                    snapshot["t2"] = "error"
                steering = queue_hint(self.path, {k: AgentObservation(v) for k, v in snapshot.items()})
                self.assertEqual(steering.mode, "standby")
                engine.step(snapshot, now, send, steering=steering)
            history.assert_not_called()
        send.assert_not_called()
        self.assertEqual(engine.state["idle_attempts"], 0)
        self.path.write_bytes(manifest)
        for status in ("working", "idle", "done"):
            snapshot = {"t1": AgentObservation(status), "t2": AgentObservation("error")}
            self.assertEqual(queue_hint(self.path, snapshot), Steering("standby"))
        self.assertFalse(self.command("queue", "list")["running"])
        self.command("queue", "start")
        steering = queue_hint(self.path, {"t1": AgentObservation("idle")})
        self.assertEqual(steering.mode, "enabled")
        for now in range(900, 960, 10):
            engine.step({"t1": "idle"}, now, send, steering=steering)
        send.assert_not_called()
        engine.step({"t1": "idle"}, 960, send, steering=steering)
        send.assert_called_once()

    def test_dispatch_and_assignment_retry_require_run_but_reports_can_drain(self):
        self.runtime.send.reset_mock()
        with self.assertRaisesRegex(ValueError, "job queue start"):
            self.job.dispatch("implement", "coder")
        self.runtime.send.assert_not_called()
        self.assertFalse(self.job.active())
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "terminal"):
            self.command("queue", "start")
        self.command("queue", "start")
        self.runtime.send.side_effect = DeliveryNotAttempted("Unavailable")
        with self.assertRaises(DeliveryNotAttempted):
            self.job.dispatch("implement", "coder")
        ident = next(reversed(self.job.assignments))
        self.runtime.send.side_effect = None
        self.command("queue", "stop")
        with self.assertRaisesRegex(ValueError, "job queue start"):
            self.job.recover_delivery(ident, "retry", "Absent")
        self.assertEqual(self.runtime.send.call_count, 1)
        self.command("queue", "start")
        self.job.recover_delivery(ident, "retry", "Absent")
        self.command("queue", "stop")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
            self.job.report(ident, "Saved checkpoint")
        self.assertEqual(queue_hint(self.path, {}), Steering("standby"))

    def test_stop_preserves_backlog_and_cancels_in_flight_observation(self):
        self.command("queue", "start")
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        steering = queue_hint(self.path, {})
        self.command("queue", "start")
        self.assertEqual(steering, queue_hint(self.path, {}))
        for now in range(0, 60, 10):
            engine.step({"t1": "idle"}, now, send, steering=steering)
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "terminal"):
            self.command("queue", "stop")
        self.command("queue", "stop")
        self.assertEqual(queue_hint(self.path, {}), Steering("standby"))
        self.assertEqual(self.command("queue", "list")["remaining"], 1)
        self.command("queue", "start")
        with patch.object(engine.client, "delivery_route", return_value=["t1"]), \
                patch.object(engine.client, "call") as call, self.assertRaises(DeliveryNotAttempted):
            engine.step({"t1": "idle"}, 60, engine.client.send, steering=steering)
        call.assert_not_called()
        self.assertEqual(engine.state["idle_attempts"], 0)
        new_run = queue_hint(self.path, {})
        self.assertNotEqual(new_run.run, steering.run)
        engine.step({"t1": "idle"}, 70, send, steering=new_run)
        self.command("queue", "stop")
        for now in range(80, 900, 10):
            engine.step({"t1": "idle", "t2": "error"}, now, send, steering=queue_hint(self.path, {}))
        send.assert_not_called()

    def test_stop_during_route_check_prevents_worker_error_delivery(self):
        self.command("queue", "start")
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)

        def route(statuses):
            self.command("queue", "stop")
            return ["t1"]

        with patch.object(engine.client, "delivery_route", side_effect=route), \
                patch.object(engine.client, "call") as call, self.assertRaises(DeliveryNotAttempted):
            engine.step({"t1": "idle", "t2": "error"}, 0, engine.client.send,
                        steering=queue_hint(self.path, {}))
        call.assert_not_called()
        self.assertEqual(engine.state["worker_error_reminders"], 0)

    def test_active_design_and_revision_keep_steering_without_queue_rows(self):
        self.command("queue", "remove", "implement", "--reason", "User withdrew task")
        job = self.job
        self.assertEqual(queue_hint(self.path, {}).mode, "standby")
        with self.assertRaisesRegex(ValueError, "No unfinished"):
            self.command("queue", "start")
        job.revise_design("design", "New contract")
        self.assertEqual(queue_hint(self.path, {}).mode, "standby")
        self.command("queue", "start")
        self.assertEqual(queue_hint(self.path, {}).mode, "enabled")
        job.reopen("design", "New contract")
        job.dispatch("design", "designer")
        self.assertEqual(queue_hint(self.path, {}).mode, "enabled")

    def test_design_change_persists_before_interrupt_and_requires_reconciliation(self):
        self.command("queue", "start")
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
        self.command("queue", "start")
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
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with self.assertRaisesRegex(ValueError, "prerequisite investigation"):
            self.command("resolve", ident, "blocked", "--evidence", "Missing backend", "--recovered")
        self.assertFalse(self.job.blocked)
        self.assertEqual(len(self.job.active()), 1)
        self.command("resolve", ident, "blocked", "--evidence", "Missing requirement", "--recovered",
                     "--prerequisites", "Customer must choose the retention period")
        self.assertIn("retention period", self.command("item", "implement")["block_check"])
        self.assertTrue(work_blocked(self.job))
        self.assertEqual(queue_hint(self.path, {}), Steering("blocked"))
        engine = Engine(self.job.spec.config, "t9")
        send = Mock(return_value={"turn": 1})
        for now in range(0, 900, 10):
            engine.step({"t1": "working" if now < 700 else "idle", "t2": "error"}, now, send, steering=Steering("blocked"))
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
        self.command("queue", "start")
        snapshot = {"t1": AgentObservation("idle"), "t2": AgentObservation("working"),
                    "t3": AgentObservation("idle")}
        steering = queue_hint(self.path, snapshot)
        self.assertEqual(steering.mode, "enabled")
        self.assertTrue(steering.actionable)
        engine = Engine(self.job.spec.config, "t9")
        send = Mock(return_value={"turn": 1})
        for now in range(0, 80, 10):
            engine.step({k: v.status for k, v in snapshot.items()}, now, send, steering=steering)
        send.assert_called_once()
        self.assertIn("Dispatch implement", send.call_args.args[0])
        self.assertIn("coder", send.call_args.args[0])

    def test_deferred_only_is_not_a_job_block_and_review_can_need_external_input(self):
        self.command("queue", "defer", "implement", "--reason", "User postponed rollout")
        with self.assertRaisesRegex(ValueError, "deferred"):
            self.job.decide("blocked", "Deferred")
        self.command("queue", "resume", "implement")
        self.command("queue", "start")
        self.verify(self.job, "implement", "coder", "abc")
        self.command("stage-block", "implement.review", "--evidence", "Need access to customer sandbox",
                     "--prerequisites", "Customer owns the test environment")
        self.assertEqual(self.job.queue({})[0]["state"], "blocked")
        self.assertTrue(work_blocked(self.job))
        self.job.reopen("implement.review", "Access restored")
        self.assertIn("implement.review", self.job.status()["local"])

    def test_job_block_requires_investigation_and_exhausting_independent_stages(self):
        self.command("queue", "start")
        self.command("stage-block", "implement", "--evidence", "Customer schema required",
                     "--prerequisites", "No contract in the supplied files")
        with self.assertRaisesRegex(ValueError, "prerequisite investigation"):
            self.job.decide("blocked", "Need schema")
        with self.assertRaisesRegex(ValueError, "authorized alternatives"):
            self.job.decide("blocked", "Need schema", prerequisites="Checked inputs", alternatives=" ")
        self.manifest["outcomes"]["other"] = dict(self.manifest["outcomes"]["implement"])
        self.job = self.load()
        with self.assertRaisesRegex(ValueError, "dependency-ready"):
            self.command("stage-block", "other", "--evidence", "Approval pending",
                     "--prerequisites", "Brief in review")
        with self.assertRaisesRegex(ValueError, "other.approve"):
            self.job.decide("blocked", "Need schema", prerequisites="Checked inputs", alternatives="None")
        self.job.record_local("other.approve", "brief", "Reviewed", "reviewer")
        self.runtime.members.return_value = {}
        with self.assertRaisesRegex(ValueError, "independent stages.*other"):
            self.job.decide("blocked", "Need schema", prerequisites="Checked inputs", alternatives="None")
        self.assertFalse(self.job.spec.config.completion.exists())
        self.assertTrue(self.job.state["queue_run"])

    def test_worker_blocked_report_leads_to_prerequisites_and_parallel_dispatch(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
            self.job.report(ident, "BLOCKED: Missing checkout backend")
        self.assertFalse(self.job.blocked)
        self.assertEqual(self.job.queue({})[0]["state"], "reported")
        self.assertIn("Investigate", self.job.queue({})[0]["reason"])
        with self.assertRaisesRegex(ValueError, "active assignments"):
            self.job.decide("blocked", "Backend required")
        self.job.resolve(ident, "retry", "In scope. Schedule backend first", None, False, True)
        self.job.reopen("implement.approve", "Add backend dependency")
        brief = self.project / "brief.json"
        for item, dependencies in (("checkout", []), ("network", []), ("lifecycle", ["network"]),
                                   ("interactive", ["network", "lifecycle"]), ("implement", ["checkout"])):
            brief.write_text(json.dumps(dict(self.manifest["outcomes"]["implement"], id=item,
                                             action=f"Build {item}", depends_on=dependencies)))
            action = ("update", item) if item == "implement" else ("add",)
            self.command("queue", *action, "--file", str(brief))
            self.job.record_local(item + ".approve", "brief", "Reviewed", "reviewer")
        rows = {r["item"]: r for r in self.job.queue({})}
        self.assertEqual({key for key in rows if rows[key]["state"] == "ready"}, {"checkout", "network"})
        self.assertIn("checkout.integrate", rows["implement"]["reason"])
        self.assertEqual(rows["interactive"]["state"], "waiting")
        # Exercise the actual dispatch guard with two independent writer workspaces.
        def staff(raw):
            for name in ("coder", "second"):
                workspace = self.project / name
                workspace.mkdir()
                raw["slots"][name] = {"role": "coder", "workspace": str(workspace)}
        self.job.update_manifest(staff)
        with patch.object(self.job, "verify_workspace", return_value={"status": "idle"}):
            self.job.bind("second", "t4")
            self.job.mark_context("second", None, "Fresh")
            self.job.mark_context("coder", None, "Fresh")
            self.job.dispatch("checkout", "coder")
            self.job.dispatch("network", "second")
        self.assertEqual({a["item"] for a in self.job.active()}, {"checkout", "network"})

    def test_job_block_persists_and_cannot_be_overwritten_by_completion(self):
        self.command("queue", "start")
        self.command("stage-block", "implement", "--evidence", "Missing license",
                     "--prerequisites", "SDK installed but requires license")
        self.command("block", "--evidence", "Supply license", "--prerequisites", "Verified SDK installed",
                     "--alternatives", "Only the owner can license this SDK")
        decision = json.loads(self.job.spec.config.completion.read_text())
        self.assertEqual(decision["review"]["stages"], {"implement": "Missing license"})
        self.assertEqual(decision["review"]["prerequisites"], "Verified SDK installed")
        self.assertFalse(self.job.state.get("queue_run"))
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
