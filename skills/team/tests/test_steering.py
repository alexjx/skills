"""Exercise the job ledger, queue and monitoring gates together."""
from dataclasses import replace
import json
import os
from unittest.mock import Mock, patch

from test_job import AgentObservation, Job, JobFixture
from team_job import execute, parser
from team_server import DeliveryNotAttempted, Engine, Steering, queue_hint, work_blocked


class SteeringTests(JobFixture):
    version = 4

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

    def test_repeat_handoffs_need_diagnosis_and_keep_full_acceptance(self):
        self.command("queue", "start")

        def handoff():
            ident = self.job.dispatch("implement", "coder")["message_id"]
            with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
                self.job.ack(ident)
                self.job.report(ident, "READY\nContext: Check rollback.\nCandidate: abc\nChecks: cache hit passed")
            return ident

        first = handoff()
        with self.assertRaisesRegex(ValueError, "--reason"):
            self.command("resolve", first, "retry", "--evidence", "Missing tests")
        self.command("resolve", first, "retry", "--reason", "checkpoint", "--evidence", "Missing rollback test")
        second = handoff()
        text = self.job.assignments[second]["text"]
        self.assertIn("Missing rollback test", text)
        self.assertIn("Done when: Tests pass", text)
        self.assertIn("continue through all acceptance checks", text)
        hint = queue_hint(self.path, self.runtime.members()).hint
        self.assertIn("Diagnose repeated handoffs", hint)
        args = ("resolve", second, "retry", "--reason", "boundary", "--progress", "--evidence", "Finish all checks")
        with self.assertRaisesRegex(ValueError, "--diagnosis"):
            self.command(*args)
        self.assertNotIn("resolution", self.load().assignments[second])
        correction = "Removed the conflicting stop after every commit"
        self.command(*args, "--diagnosis", correction)
        self.assertEqual(self.load().assignments[second]["resolution"]["diagnosis"], correction)
        third = handoff()
        self.command("resolve", third, "retry", "--reason", "decision", "--evidence", "Designer chose TTL=60")
        fourth = handoff()
        self.assertNotIn("Diagnose repeated", queue_hint(self.path, self.runtime.members()).hint)
        self.command("resolve", fourth, "retry", "--reason", "checkpoint", "--evidence", "Exercise expiry")
        self.assertEqual(self.command("efficiency")["retry_reasons"], {"checkpoint": 2, "boundary": 1, "decision": 1})

    def test_retry_cannot_silently_shrink_approved_acceptance(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        self.command("resolve", ident, "retry", "--reason", "runtime", "--recovered", "--evidence", "Recovered HEAD")
        self.manifest["outcomes"]["implement"]["done_when"] = "First test only"
        with self.assertRaisesRegex(ValueError, "Reopen verified item implement.approve"):
            self.load().dispatch("implement", "coder")
        job = self.load()
        job.reopen("implement.approve", "Acceptance changed")
        self.assertNotIn("implement.approve", job.verified)
        job.lint()

    def test_next_actions_preserve_pending_work_without_replaying_the_backlog(self):
        self.assertNotIn("eligible", self.command("status", "--next"))
        self.command("queue", "start")
        ready = self.command("status", "--next")
        self.assertEqual(ready["eligible"], {"coder": "implement"})
        self.assertNotIn("outcomes", ready)
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
            self.job.report(ident, "READY\nContext: Check cache expiry.\nCandidate: abc\nChecks: passed")
        for _ in range(2):
            self.assertEqual(self.command("status", "--next")["reconcile"][ident]["report"], "sent")
        self.job.resolve(ident, "verified", "Checked", "abc", False, False)
        review = self.command("status", "--next")
        self.assertEqual(review["local"], "implement.review")
        self.assertNotIn("reconcile", review)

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
            self.job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: tests passed — Saved checkpoint")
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

    def test_stop_during_route_check_prevents_worker_reminder(self):
        self.command("queue", "start")
        self.job.dispatch("implement", "coder")
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        hint = queue_hint(self.path, {})
        states = {"t1": "idle", "t3": "done"}

        def route(statuses, worker=None):
            self.assertEqual(worker.terminal, "t3")
            self.command("queue", "stop")
            return ["t3"]

        with patch.object(engine.client, "delivery_route", side_effect=route), patch.object(engine.client, "call") as call:
            for now in range(0, 60, 10):
                engine.step(states, now, engine.client.send, steering=hint)
            with self.assertRaises(DeliveryNotAttempted):
                engine.step(states, 60, engine.client.send, steering=hint)
        call.assert_not_called()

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
        self.job.resolve(ident, "retry", "Saved checkpoint", None, True, False, retry_reason="runtime")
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
            self.job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: tests passed — Checkpoint abc")
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.job.resolve(ident, "verified", "Reviewed", "abc", False, False)
        self.job.resolve(ident, "retry", "Kept checkpoint abc", None, False, False, retry_reason="checkpoint")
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
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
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
        send.assert_not_called()
        states = {"t1": "idle", "t2": "error", "t3": "idle"}
        hint = queue_hint(self.path, {k: AgentObservation(v) for k, v in states.items()})
        self.assertTrue(hint.actionable)
        for now in range(920, 981, 10):
            engine.step(states, now, send, steering=hint)
        send.assert_called_once()
        self.assertIn("Dispatch", send.call_args.args[0])
        self.assertNotIn("t2", send.call_args.args[0])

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

    def test_idle_coder_reconciles_once_per_idle_period_even_when_lead_busy(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})

        def poll(now, status="idle"):
            states = {"t1": "working", "t2": "working", "t3": status}
            hint = queue_hint(self.path, {k: AgentObservation(v) for k, v in states.items()})
            engine.step(states, now, send, steering=hint)

        for now in range(0, 80, 10):
            poll(now)
        send.assert_called_once()
        message = send.call_args.args[0]
        for expected in ("TEAM_SERVER_WORKER_RECONCILE", "To: coder | t3 | coder", ident,
                         "Job/item: ", "/implement", "In response to: " + ident):
            self.assertIn(expected, message)
        body = message.split("\n\n", 1)[1]
        for phrase in ("target and your to-do list from memory", "Continue all feasible work",
                       "Only when no authorized step remains", "outside prerequisite", "evidence conflicts",
                       "job report", "BLOCKED to the lead", "whether that requirement applies",
                       "Missing: dependency", "question in Prerequisite"):
            self.assertIn(phrase, body)
        self.assertNotIn("hc send", body)
        send.call_args.kwargs["before_send"]()
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        for now in range(150, 240, 10):
            poll(now)
        send.assert_called_once()
        poll(240, "working")
        for now in range(250, 320, 10):
            poll(now, "done")
        self.assertEqual(send.call_count, 2)
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: passed")
            with self.assertRaisesRegex(ValueError, "already reported"):
                self.job.start(ident)
        with self.assertRaisesRegex(DeliveryNotAttempted, "assignment changed"):
            send.call_args.kwargs["before_send"]()
        for now in range(320, 410, 10):
            poll(now)
        self.assertEqual(send.call_count, 2)

    def test_unanswered_reminders_continue_to_worker_only_with_idle_lead(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        cfg = replace(self.job.spec.config, idle_seconds=20, cooldown_seconds=40, max_reminders=1)
        engine = Engine(cfg, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        states = {"t1": "idle", "t3": "idle"}
        hint = queue_hint(self.path, {k: AgentObservation(v) for k, v in states.items()})
        self.assertFalse(hint.actionable)
        for now in range(0, 351, 10):
            engine.step(states, now, send, steering=hint)
            self.assertEqual(send.call_count, sum(now >= threshold for threshold in range(20, 351, 50)))
        self.assertGreater(send.call_count, 6)
        for call in send.call_args_list:
            self.assertIn("Type: TEAM_SERVER_WORKER_RECONCILE", call.args[0])
            self.assertIn("To: coder | t3 | coder", call.args[0])
            self.assertEqual(call.kwargs["worker"].assignment, ident)
            call.kwargs["before_send"]()

    def test_report_is_durable_before_notification_even_when_delivery_fails(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        outcome = "READY\nContext: Check rollback.\nCandidate: abc\nChecks: tests passed"

        def fail_notification(*args, **kwargs):
            current = Job(self.path, runtime=self.runtime)
            self.assertEqual(current.active_status()[ident]["report"], "uncertain")
            self.assertEqual(current.queue({})[0]["state"], "reported")
            self.assertFalse(queue_hint(self.path, {}).workers)
            raise DeliveryNotAttempted("Recipient unavailable")

        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
            self.runtime.send.side_effect = fail_notification
            with self.assertRaises(DeliveryNotAttempted):
                self.job.report(ident, outcome)
        current = Job(self.path, runtime=self.runtime)
        self.assertEqual(current.active_status()[ident]["report"], "rejected")
        self.assertEqual(current.compact(current.status())["outcomes"]["implement"], ["implementation", "reported"])
        self.assertFalse(queue_hint(self.path, {}).workers)
        self.runtime.send.side_effect = None
        current.recover_delivery(ident + ".report", "retry", "Confirmed notification was rejected")
        self.assertEqual(current.active_status()[ident]["report"], "sent")

    def test_acknowledgement_invalidates_inflight_send_and_keeps_the_same_memory_prompt(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        hint = queue_hint(self.path, {})
        self.assertFalse(hint.workers[0].started)
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        states = {"t1": "working", "t3": "idle"}
        for now in range(0, 61, 10):
            engine.step(states, now, send, steering=hint)
        send.assert_called_once()
        message = send.call_args.args[0]
        self.assertNotIn("job ack", message)
        self.assertNotIn("job start", message)
        self.assertNotIn("job message", message)
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
        with self.assertRaisesRegex(DeliveryNotAttempted, "assignment changed"):
            send.call_args.kwargs["before_send"]()
        hint = queue_hint(self.path, {})
        self.assertTrue(hint.workers[0].started)
        for now in range(70, 131, 10):
            engine.step(states, now, send, steering=hint)
        self.assertEqual(send.call_count, 2)
        self.assertNotIn("job ack", send.call_args.args[0])
        self.assertEqual(message.split("\n\n")[1], send.call_args.args[0].split("\n\n")[1])

    def test_legacy_direct_delivery_needs_no_open_phase(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        self.job.assignments[ident].update(direct=True, started=False)
        self.job.assignments[ident].pop("ack_required", None)
        self.job.save()
        self.assertTrue(queue_hint(self.path, {}).workers[0].started)
        self.job.assignments[ident].pop("direct")
        self.job.save()
        hint = queue_hint(self.path, {})
        self.assertFalse(hint.workers[0].started)
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        for now in range(0, 61, 10):
            engine.step({"t1": "working", "t3": "idle"}, now, send, steering=hint)
        self.assertIn("from memory", send.call_args.args[0])
        self.assertNotIn("--assignment", send.call_args.args[0])

    def test_restart_ignores_old_budget_and_retries_directly_after_cooldown(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        cfg = replace(self.job.spec.config, idle_seconds=20, cooldown_seconds=40, max_reminders=1)
        engine = Engine(cfg, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        hint = queue_hint(self.path, {})
        states = {"t1": "working", "t3": "done"}
        for now in range(0, 21, 10):
            engine.step(states, now, send, steering=hint)
        engine.state["assignment_recovery"][ident].update(attempts=100, uncertain=True, alert="exhausted")
        engine.save()
        engine = Engine(cfg, "t9", job_file=self.path)
        for now in range(30, 70, 10):
            engine.step(states, now, send, steering=hint)
        send.assert_called_once()
        engine.step(states, 70, send, steering=hint)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.kwargs["worker"].assignment, ident)

    def test_error_alert_identifies_open_assignment_and_keeps_recovery_direct(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        cfg = replace(self.job.spec.config, idle_seconds=20, cooldown_seconds=40, max_reminders=1)
        engine = Engine(cfg, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        hint = queue_hint(self.path, {})
        states = {"t1": "working", "t2": "error", "t3": "error"}
        for now in range(0, 121, 10):
            engine.step(states, now, send, steering=hint)
        alert, *reminders = send.call_args_list
        self.assertIn("TEAM_SERVER_WORKER_ERROR", alert.args[0])
        self.assertIn("To: t1 | t1 | orchestrator", alert.args[0])
        self.assertIn(ident, alert.args[0])
        self.assertNotIn("t2", alert.args[0])
        alert.kwargs["before_send"]()
        self.assertEqual(len(reminders), 3)
        for call in reminders:
            self.assertEqual(call.kwargs["worker"].terminal, "t3")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
            self.job.report(ident, "READY\nContext: Cache update\nCandidate: abc\nChecks: passed")
        with self.assertRaises(DeliveryNotAttempted):
            alert.kwargs["before_send"]()
        engine.step(states, 130, send, steering=queue_hint(self.path, {}))
        self.assertEqual(send.call_count, 4)

    def test_failed_and_ambiguous_reminders_retry_only_to_still_stopped_worker(self):
        self.command("queue", "start")
        self.job.dispatch("implement", "coder")
        cfg = replace(self.job.spec.config, idle_seconds=20, cooldown_seconds=40)
        engine = Engine(cfg, "t9", job_file=self.path)
        send = Mock(side_effect=[RuntimeError("timeout"), DeliveryNotAttempted("route"), {"turn": 1}])
        hint = queue_hint(self.path, {})
        states = {"t1": "idle", "t3": "done"}
        for now in range(0, 121, 10):
            if now in {20, 70}:
                with self.assertRaises(RuntimeError if now == 20 else DeliveryNotAttempted):
                    engine.step(states, now, send, steering=hint)
            else:
                engine.step(states, now, send, steering=hint)
        self.assertEqual(send.call_count, 3)
        for call in send.call_args_list:
            self.assertEqual(call.kwargs["worker"].terminal, "t3")

    def test_missing_or_exited_terminal_waits_for_return_without_waking_lead(self):
        self.command("queue", "start")
        self.job.dispatch("implement", "coder")
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        for now in range(0, 401, 10):
            status = "missing" if now < 100 else "finished" if now < 220 else "blocked" if now < 340 else "idle"
            states = {"t1": "idle", "t3": status}
            hint = queue_hint(self.path, {k: AgentObservation(v) for k, v in states.items()})
            engine.step(states, now, send, steering=hint)
            self.assertEqual(send.call_count, int(now == 400))
        self.assertEqual(send.call_args.kwargs["worker"].terminal, "t3")

    def test_designer_gets_direct_role_specific_reminders(self):
        self.job.reopen("design", "Revised plan")
        self.command("queue", "start")
        self.job.dispatch("design", "designer")
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        hint = queue_hint(self.path, {})
        for now in range(0, 71, 10):
            engine.step({"t1": "idle", "t2": "idle"}, now, send, steering=hint)
        send.assert_called_once()
        message = send.call_args.args[0]
        self.assertIn("To: designer | t2 | designer", message)
        self.assertIn("your to-do list from memory", message)
        self.assertNotIn("READY", message)
        send.call_args.kwargs["before_send"]()

    def test_local_review_wakes_idle_lead_while_another_worker_is_busy(self):
        self.command("queue", "start")
        self.verify(self.job, "implement", "coder", "abc")
        states = {"t1": "idle", "t2": "working", "t3": "idle"}
        hint = queue_hint(self.path, {k: AgentObservation(v) for k, v in states.items()})
        self.assertTrue(hint.actionable)
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        send = Mock(return_value={"turn": 1})
        for now in range(0, 70, 10):
            engine.step(states, now, send, steering=hint)
        send.assert_called_once()
        self.assertIn("Complete local stage implement.review", send.call_args.args[0])

    def test_paused_or_draining_coder_is_never_restarted(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
        engine = Engine(self.job.spec.config, "t9", job_file=self.path)
        hint = queue_hint(self.path, {})
        worker, = hint.workers
        engine.state["queue_run"] = hint.run
        self.command("queue", "stop")
        self.assertFalse(queue_hint(self.path, {}).workers)
        with self.assertRaises(DeliveryNotAttempted):
            engine.confirm_steering(worker)
        self.command("queue", "start")
        self.job.state["draining"] = {"coder": {"action": "drain"}}
        self.job.save()
        self.assertFalse(queue_hint(self.path, {}).workers)

    def test_coder_cannot_stop_for_design_questions(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
            for invalid in ("READY\nCandidate: abc\nChecks: passed",
                            "READY\nReason:  \nCandidate: abc\nChecks: passed",
                            "PAUSED\nReason: Waiting for feedback",
                            "Partial checkpoint", "BLOCKED — tests remain", "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc",
                            "READY\nContext: Review cache invalidation on rollback.\nCandidate: <reviewable revision>\nChecks: passed",
                            "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: passed\nBLOCKED",
                            "BLOCKED\nReason: More tests remain\nQuestion: Should I continue?\nEvidence: logs\nCheckpoint: abc",
                            "BLOCKED\nReason: The backend is outside my write scope.\nQuestion: Tests remain.\nPrerequisite: tests\nEvidence: logs\nCheckpoint: abc"):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    self.job.report(ident, invalid)
                self.assertNotIn("report", self.job.assignments[ident])
            with self.assertRaisesRegex(ValueError, "finish the candidate"):
                self.job.report(ident, "DESIGN QUESTION\nQuestion: Should duplicate writes fail?\nReason: Ambiguous.\n"
                                "Impact: Replay tests need a contract.\nEvidence: Interfaces omits replay.\nCheckpoint: abc")
            self.assertNotIn("report", self.load().assignments[ident])
            self.job.report(ident, "READY\nContext: Preserved replay semantics.\nCandidate: abc\nChecks: passed")
        self.assertIn("independent review", self.job.queue({})[0]["reason"])

    def test_scope_conflict_goes_to_lead_once_and_ends_worker_reminders(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        question = "Does exact reclamation satisfy cleanup when storage was already reserved?"
        report = ("BLOCKED\nReason: Reservation contradicts the required no-effect proof.\n"
                  f"Missing: dependency\nPrerequisite: {question}\nProvider: Lead\n"
                  "Prevented: Verify the no-effect path.\nEvidence: Reserve precedes issue. Reclaim passed.\n"
                  "Checkpoint: abc123")
        self.runtime.send.reset_mock()
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.ack(ident)
            with self.assertRaisesRegex(ValueError, "Continue authorized work"):
                self.job.report(ident, report.replace(question, "Should I continue?"))
            self.runtime.send.assert_not_called()
            self.job.report(ident, report)
            self.job.report(ident, report)
        self.runtime.send.assert_called_once()
        saved = self.load().assignments[ident]["report"]["text"]
        self.assertIn("To: lead | t1 | orchestrator", saved)
        self.assertIn(question, saved)
        hint = queue_hint(self.path, {"t1": AgentObservation("idle")})
        self.assertFalse(hint.workers)
        self.assertIn("Reconcile report", hint.hint)

    def test_worker_blocked_report_leads_to_prerequisites_and_parallel_dispatch(self):
        self.command("queue", "start")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
            self.runtime.send.reset_mock()
            for prerequisite in ("Continue implementation and run the agreed end-to-end verification.",
                                 "This is an unfinished in-scope implementation dependency.",
                                 "No safe external blocker exists to report."):
                with self.subTest(prerequisite=prerequisite), self.assertRaisesRegex(ValueError, "Continue"):
                    self.job.report(ident, f"BLOCKED\nReason: Tests remain.\nMissing: dependency\n"
                                    f"Prerequisite: {prerequisite}\nProvider: Storage team\n"
                                    "Prevented: Test checkout.\nEvidence: Test failed.\nCheckpoint: abc")
                self.assertNotIn("report", self.job.assignments[ident])
                self.assertNotIn("reported_at", self.job.assignments[ident])
                self.runtime.send.assert_not_called()
            self.job.report(ident, "BLOCKED\nReason: The backend is outside my write scope.\nMissing: dependency\n"
                            "Prerequisite: Checkout API.\nProvider: Storage team\n"
                            "Prevented: Run checkout against the backend.\nEvidence: No backend in tree.\nCheckpoint: abc")
        self.assertFalse(self.job.blocked)
        self.assertEqual(self.job.queue({})[0]["state"], "reported")
        self.assertIn("Investigate", self.job.queue({})[0]["reason"])
        with self.assertRaisesRegex(ValueError, "active assignments"):
            self.job.decide("blocked", "Backend required")
        self.job.resolve(ident, "retry", "In scope. Schedule backend first", None, False, True, retry_reason="dependency")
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
