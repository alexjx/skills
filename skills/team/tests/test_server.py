"""Isolated tests. No hc process or network required."""
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "team_server", Path(__file__).parents[1] / "scripts/team_server.py")
w = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = w
if SPEC.origin and Path(SPEC.origin).exists():
    SPEC.loader.exec_module(w)


def terminal(address, cwd, status="idle"):
    return {"address": address, "state": "live", "status": {"state": status},
            "foreground": {"cwd": None if cwd is None else str(cwd)}}


class LogTests(unittest.TestCase):
    def agent_log(self, snapshot, previous=None, *, width=64):
        output = io.StringIO()
        with patch.object(w.shutil, "get_terminal_size", return_value=os.terminal_size((width, 24))), \
                patch("sys.stdout", output):
            w.log_agents(snapshot, previous, "t1")
        return output.getvalue()

    def test_initial_snapshot_groups_and_wraps_many_workers(self):
        workers = {f"t{number}": w.AgentObservation("idle") for number in range(10, 49)}
        snapshot = {"t1": w.AgentObservation("idle", "orchestrator"),
                    "t2": w.AgentObservation("done", "reviewer"),
                    "t3": w.AgentObservation("finished", "reviewer"), **workers}
        for terminal_width, expected_width in [(64, 64), (120, 96)]:
            with self.subTest(terminal_width=terminal_width):
                output = self.agent_log(snapshot, width=terminal_width)
                lines = output.splitlines()
                self.assertIn("Agents", lines[0])
                self.assertIn("t1 (orchestrator) idle", output)
                self.assertRegex(output, r"reviewer\s+2\s*/\s*2\s*\|\s*workers\s+39\s*/\s*39")
                if terminal_width == 120:
                    self.assertIn("t1 (orchestrator) idle | reviewer 2 / 2 | workers 39 / 39", lines[0])
                self.assertRegex(output, r"reviewer\s+done[^\n]*\bt2\b")
                self.assertRegex(output, r"reviewer\s+finished[^\n]*\bt3\b")
                self.assertTrue(all(len(line) <= expected_width for line in lines), output)
                self.assertCountEqual(re.findall(r"\bt\d{2}\b", output), workers)
                group_rows = [match.start() for line in lines if (match := re.search(r"\bt\d{2}\b", line))]
                self.assertGreater(len(group_rows), 1, output)
                self.assertEqual(len(set(group_rows)), 1, output)

    def test_followup_lists_only_changed_added_and_removed_workers(self):
        workers = {f"t{number}": w.AgentObservation("working") for number in range(10, 46)}
        previous = {"t1": w.AgentObservation("working", "orchestrator"), **workers}
        snapshot = {**previous, "t10": w.AgentObservation("finished"),
                    "t12": w.AgentObservation("working", "planner"),
                    "t99": w.AgentObservation("idle", "reviewer")}
        del snapshot["t11"]
        output = self.agent_log(snapshot, previous, width=120)
        self.assertIn("Changes", output.splitlines()[0])
        self.assertIn("t1 (orchestrator) working", output)
        self.assertRegex(output, r"planner 0 / 1\s*\|\s*reviewer 1 / 1\s*\|\s*workers\s+1\s*/\s*34")
        self.assertRegex(output, r"worker\s+finished[^\n]*\bt10\b")
        self.assertRegex(output, r"reviewer\s+idle[^\n]*\bt99\b")
        self.assertRegex(output, r"worker\s+removed[^\n]*\bt11\b")
        self.assertRegex(output, r"planner\s+working[^\n]*\bt12\b")
        self.assertCountEqual(re.findall(r"\bt\d{2}\b", output), ["t10", "t11", "t12", "t99"])


class GateTests(unittest.TestCase):
    def setUp(self):
        self.gate = w.StatusGate(60, 10, w.QUIET_STATES)
        self.idle = {"t1": "idle", "t2": "idle"}

    def test_consecutive_observations(self):
        for now in range(0, 60, 10):
            self.assertFalse(self.gate.observe(self.idle, now))
        self.assertTrue(self.gate.observe(self.idle, 60))

    def test_activity_or_unknown_resets(self):
        for status in ["working", "blocked", "error", "missing", None]:
            gate = w.StatusGate(20, 10, w.QUIET_STATES)
            gate.observe(self.idle, 0)
            self.assertFalse(gate.observe({"t1": "idle", "t2": status}, 10))
            self.assertFalse(gate.observe(self.idle, 20))
            self.assertTrue(gate.observe(self.idle, 40))

    def test_membership_changes_reset(self):
        self.gate.observe(self.idle, 0)
        self.assertFalse(self.gate.observe({**self.idle, "t3": "idle"}, 60))

    def test_sampling_gap_and_empty_set_reset(self):
        self.gate.observe(self.idle, 0)
        self.assertFalse(self.gate.observe(self.idle, 300))
        self.assertFalse(self.gate.observe({}, 310))


class RecentMessageTests(unittest.TestCase):
    def test_detects_tagged_messages_among_the_last_three_prompts(self):
        report = '<hc from="t2 worker">Review complete</hc>'
        client = w.HC(SimpleNamespace(orchestrator="t1"))
        for text, expected in [
            (f"  {report}\nWorking", True),
            (f"  ❯ {report}\n› Check the plan\n› Review the diff\n❯  \n", True),
            (f"› {report}\n❯ Check the plan\n› Review the diff\n› Run the tests", False),
            (f"› Explain this tag: {report}\n• Still working", False),
        ]:
            with self.subTest(text=text), patch.object(client, "call", return_value={
                    "text": text, "complete": False, "how": "screen", "why": "working"}) as call:
                self.assertEqual(client.has_recent_hc_message(), expected)
                call.assert_called_once_with(["read", "--json", "--lines", "100", "t1"])

    def test_unrecognized_read_response_raises(self):
        client = w.HC(SimpleNamespace(orchestrator="t1"))
        with patch.object(client, "call", return_value={"text": None}):
            with self.assertRaisesRegex(ValueError, "Unsupported hc terminal read"):
                client.has_recent_hc_message()


class FileTests(unittest.TestCase):
    def setUp(self):
        recent_message = patch.object(w.HC, "has_recent_hc_message", return_value=False)
        self.recent_hc_message = recent_message.start()
        self.addCleanup(recent_message.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.plan = self.root / "plan.md"
        self.plan.write_text("# Job\n- [x] Implement\n- [x] Verify\n")
        self.config_path = self.root / "config.json"
        self.raw = dict(run_id="run-1", core_id="test-core", orchestrator="t1", agents=["t1", "t2"],
                        label="watchdog-job=run-1", plan=str(self.plan),
                        completion=str(self.root / "complete.json"),
                        state=str(self.root / "state.json"))
        self.config_path.write_text(json.dumps(self.raw))
        self.config = w.Config.load(self.config_path)

    def test_complete_round_trip_and_plan_changes(self):
        w.write_decision(self.config, "complete", "Unit and integration checks passed")
        self.assertEqual(w.read_decision(self.config), "complete")
        self.plan.write_text(self.plan.read_text() + "- [ ] Follow-up\n")
        self.assertIsNone(w.read_decision(self.config))

    def test_standalone_decisions_cannot_complete_managed_jobs(self):
        manifest = self.root / "job.json"
        manifest.write_text("{}")
        for name in ("job.server.json", "job.watchdog.json", "custom.json"):
            target = self.root / name
            target.write_text(self.config_path.read_text())
            args = ["team_server.py", "complete", "--config", str(target), "--evidence", "Bypass"]
            if name == "custom.json":
                args += ["--job-file", str(manifest)]
            with self.subTest(config=name), patch.object(sys, "argv", args):
                self.assertEqual(w.main(), 2)
                self.assertFalse(self.config.completion.exists())

    def test_missing_stale_partial_and_invalid_signals(self):
        self.assertIsNone(w.read_decision(self.config))
        for data in ["{", "[]", "null", '{}', '{"run_id":"old"}']:
            self.config.completion.write_text(data)
            self.assertIsNone(w.read_decision(self.config))

    def test_empty_evidence_not_success(self):
        with self.assertRaises(ValueError):
            w.write_decision(self.config, "complete", " ")

    def test_no_tasks_pending_tasks_and_fenced_fake_tasks(self):
        for content in ["# No checklist", "- [ ] Pending", "```md\n- [x] Example\n```"]:
            self.plan.write_text(content)
            with self.assertRaises(ValueError):
                w.write_decision(self.config, "complete", "done")

    def test_new_run_rejects_old_signal(self):
        w.write_decision(self.config, "complete", "checks passed")
        self.raw["run_id"] = "run-2"
        self.config_path.write_text(json.dumps(self.raw))
        self.assertIsNone(w.read_decision(w.Config.load(self.config_path)))

    def test_config_rejects_unsafe_or_inconsistent_inputs(self):
        for changes in [dict(poll_seconds=0), dict(idle_seconds=1),
                        dict(orchestrator="--force"), dict(agents=[]),
                        dict(orchestrator="t9"), dict(label="bad"),
                        dict(run_id=""), dict(max_reminders=True),
                        dict(orchestrator_working_seconds=0), dict(orchestrator_working_seconds=True),
                        dict(poll_seconds=float("nan")), dict(unexpected=1),
                        dict(completion=str(self.plan)), dict(cwd_prefix="relative"),
                        dict(cwd_prefix=1)]:
            with self.subTest(changes=changes):
                self.config_path.write_text(json.dumps({**self.raw, **changes}))
                with self.assertRaises(ValueError):
                    w.Config.load(self.config_path)

    def test_atomic_json_and_single_instance_lock(self):
        w.atomic_json(self.config.state, {"a": 1})
        self.assertEqual(json.loads(self.config.state.read_text()), {"a": 1})
        with w.instance_lock(self.config.state):
            with self.assertRaises(RuntimeError):
                with w.instance_lock(self.config.state):
                    pass
        with w.instance_lock(self.config.state):
            pass

    def test_state_recovery_is_bound_to_config(self):
        state = w.load_state(self.config)
        state["pending"] = True
        w.atomic_json(self.config.state, state)
        self.assertTrue(w.load_state(self.config)["pending"])
        self.raw["orchestrator"] = "t2"
        self.config_path.write_text(json.dumps(self.raw))
        with self.assertRaises(ValueError):
            w.load_state(w.Config.load(self.config_path))

    def test_previous_state_resumes_with_default_working_threshold(self):
        old_config = w.dataclasses.asdict(self.config)
        del old_config["orchestrator_working_seconds"]
        del old_config["cwd_prefix"]
        fingerprint = hashlib.sha256(json.dumps(old_config, default=str, sort_keys=True).encode()).hexdigest()
        w.atomic_json(self.config.state, {"version": 1, "config": fingerprint, "binding": w.binding(),
                                         "pending": True, "reminders": 1, "last_sent_wall": 0})
        engine = w.Engine(self.config)
        self.assertTrue(engine.state["pending"])
        self.assertEqual(engine.state["reminders"], 1)
        self.assertEqual(engine.state["idle_attempts"], 0)
        self.assertEqual(engine.state["working_reminders"], 0)
        self.assertEqual(engine.working_gate.duration, 600)

        explicit = w.dataclasses.replace(self.config, orchestrator_working_seconds=1800)
        self.assertEqual(w.Engine(explicit).working_gate.duration, 1800)

    def test_reminder_is_one_message_and_conditional_send(self):
        client = w.HC(self.config)
        sender = {**terminal("t9", self.root), "cwd": "/launch/one"}
        target = {**terminal("t1", self.root), "cwd": "/launch/two"}
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                patch.object(client, "call", side_effect=[
                    {"core": {"id": "test-core"}}, sender, target, {"turn": 1}]) as call:
            client.send("reconcile")
        self.assertEqual([c.args[0] for c in call.call_args_list], [
            ["server", "status", "--json"], ["get", "--json", "t9"],
            ["get", "--json", "t1"], ["send", "--json", "--if", "idle", "t1", "reconcile"],
        ])

    def test_worker_reminder_checks_live_labels_workspace_and_status(self):
        client = w.HC(self.config)
        worker = w.OpenAssignment("id", "item", "coder", "t3", self.root, "coder", True)
        key, value = self.config.label.split("=", 1)
        target = dict(terminal("t3", self.root), labels={key: value, w.ROLE_LABEL: "coder"})
        for change in ({}, {"labels": {}}, {"status": "working"}, {"foreground": {"cwd": "/"}}):
            with self.subTest(change=change), patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), patch.object(
                    client, "call", side_effect=[{"core": {"id": "test-core"}}, terminal("t9", self.root),
                                                 target | change, {"turn": 1}]) as call:
                if change:
                    with self.assertRaises(w.DeliveryNotAttempted):
                        client.send("resume", worker=worker)
                    self.assertEqual(call.call_count, 3)
                else:
                    client.send("resume", worker=worker)
                    self.assertEqual(call.call_args.args[0], ["send", "--json", "--if", "idle", "t3", "resume"])

    def test_reminder_refuses_unknown_or_different_current_directory(self):
        client = w.HC(self.config)
        for sender_cwd, target_cwd in [(self.root, self.root / "nested"),
                                       (self.root, None), (None, self.root)]:
            with self.subTest(sender_cwd=sender_cwd, target_cwd=target_cwd):
                sender = {**terminal("t9", sender_cwd), "cwd": str(self.root)}
                target = {**terminal("t1", target_cwd), "cwd": str(self.root)}
                with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                        patch.object(client, "call", side_effect=[
                            {"core": {"id": "test-core"}}, sender, target]) as call:
                    with self.assertRaisesRegex(RuntimeError, "directory"):
                        client.send("reconcile")
                self.assertNotIn("send", [c.args[0][0] for c in call.call_args_list])

    def test_working_reminder_requires_live_working_status_and_local_directory(self):
        client = w.HC(self.config)
        preflight = [{"core": {"id": "test-core"}}, terminal("t9", self.root)]
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}):
            with patch.object(client, "call", side_effect=[
                    *preflight, terminal("t1", self.root, "working"), {"turn": 1}]) as call:
                client.send("steer", statuses=w.WORKING_STATES)
                self.assertEqual(call.call_args.args[0], ["send", "--json", "--if", "working", "t1", "steer"])
            for target in [terminal("t1", self.root, "done"), terminal("t1", self.root, "blocked"),
                           terminal("t1", self.root / "other", "working")]:
                with patch.object(client, "call", side_effect=[*preflight, target]) as call:
                    with self.assertRaises(RuntimeError):
                        client.send("steer", statuses=w.WORKING_STATES)
                    self.assertEqual(call.call_count, 3)

    def test_working_reminder_after_ten_minutes_even_with_busy_worker(self):
        engine = w.Engine(self.config)
        active = {"t1": "working", "t2": "working"}
        for now in range(0, 600, 10):
            engine.step(active, now, lambda *_args, **_kwargs: self.fail("sent before threshold"))
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            engine.step(active, 600, send)
            engine.step(active, 610, send)
        send.assert_called_once()
        message = send.call_args.args[0]
        self.assertIn("WATCHDOG_ORCHESTRATOR_WORKING", message)
        self.assertIn("delegate ready work", message)
        self.assertIn("finish independent local tasks", message)
        self.assertIn("incoming messages without polling", message)
        self.assertIn("Yield only when all remaining work depends on reports", message)
        self.assertNotIn("SKILL.md", message)
        self.assertEqual(send.call_args.kwargs, {"statuses": w.WORKING_STATES})
        self.assertEqual(engine.state["working_reminders"], 1)
        self.assertEqual(engine.state["reminders"], 0)

    def test_working_reminder_waits_until_the_recent_hc_message_leaves_the_window(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20)
        engine = w.Engine(cfg)
        active = {"t1": "working", "t2": "working"}
        self.recent_hc_message.side_effect = [True, False]
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            engine.step(active, 0, send)
            engine.step(active, 10, send)
            self.recent_hc_message.assert_not_called()
            self.assertEqual(engine.step(active, 20, send), "monitoring")
            send.assert_not_called()
            self.assertFalse(engine.state["working_reminder_attempted"])
            self.assertEqual(engine.state["working_reminders"], 0)
            self.assertEqual(engine.step(active, 30, send), "sent")
            engine.step(active, 40, send)
        send.assert_called_once()
        self.assertEqual(self.recent_hc_message.call_count, 2)

    def test_working_reminder_is_independent_of_idle_limit_and_rearms_after_quiet(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20, idle_seconds=20, max_reminders=1)
        engine = w.Engine(cfg)
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            for now in range(0, 111, 10):
                status = "working" if 30 <= now <= 60 or now >= 90 else "idle"
                engine.step({"t1": status, "t2": "idle"}, now, send)
        self.assertEqual(engine.state["reminders"], 1)
        self.assertEqual(engine.state["working_reminders"], 2)
        self.assertEqual([c.kwargs for c in send.call_args_list],
                         [{}, {"statuses": w.WORKING_STATES}, {"statuses": w.WORKING_STATES}])

    def test_sampling_gap_and_nonworking_status_restart_working_interval(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20)
        engine = w.Engine(cfg)
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            for now, status in [(0, "working"), (10, "working"), (40, "working"), (50, "working"),
                                (60, "blocked"), (70, "working"), (80, "working")]:
                engine.step({"t1": status, "t2": "working"}, now, send)
            send.assert_not_called()
            engine.step({"t1": "working", "t2": "working"}, 90, send)
            send.assert_called_once()

    def test_uncertain_working_delivery_is_not_duplicated_after_restart(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20)
        engine = w.Engine(cfg)
        active = {"t1": "working", "t2": "idle"}
        with patch.object(w.HC, "send", side_effect=TimeoutError("uncertain delivery")) as send:
            engine.step(active, 0, send)
            engine.step(active, 10, send)
            with self.assertRaises(TimeoutError):
                engine.step(active, 20, send)
        restarted = w.Engine(cfg)
        with patch.object(w.HC, "send") as send:
            for now in [30, 40, 50, 60]:
                restarted.step(active, now, send)
            restarted.step({"t1": "missing", "t2": "idle"}, 70, send)
            for now in [80, 90, 100]:
                restarted.step(active, now, send)
            send.assert_not_called()

    def test_working_steer_then_idle_reconciliation(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20)
        engine = w.Engine(cfg)
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            for now in [0, 10, 20]:
                engine.step({"t1": "working", "t2": "finished"}, now, send)
            for now in range(30, 90, 10):
                self.assertEqual(engine.step({"t1": "done", "t2": "finished"}, now, send), "monitoring")
            send.assert_called_once()
            self.assertEqual(engine.step({"t1": "done", "t2": "finished"}, 90, send), "sent")
        working, reconcile = (call.args[0] for call in send.call_args_list)
        self.assertIn("WATCHDOG_ORCHESTRATOR_WORKING", working)
        self.assertIn("WATCHDOG_RECONCILE", reconcile)
        self.assertIn("Exited workers: t2", reconcile)
        self.assertEqual(engine.state["outcome"], "monitoring")

    def test_working_steer_retries_a_definite_rejection(self):
        cfg = w.dataclasses.replace(self.config, orchestrator_working_seconds=20)
        engine = w.Engine(cfg)
        active = {"t1": "working", "t2": "working"}
        with patch.object(w.HC, "send", side_effect=[w.DeliveryNotAttempted("status changed"), {"turn": 1}]) as send:
            engine.step(active, 0, send)
            engine.step(active, 10, send)
            with self.assertRaises(w.DeliveryNotAttempted):
                engine.step(active, 20, send)
            engine.step(active, 30, send)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])

    def test_reminder_prefix_uses_directory_components_for_both_endpoints(self):
        prefix = self.root / "project"
        sibling = self.root / "project-other"
        self.config_path.write_text(json.dumps({**self.raw, "cwd_prefix": str(prefix)}))
        client = w.HC(w.Config.load(self.config_path))
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                patch.object(client, "call", side_effect=[
                    {"core": {"id": "test-core"}}, terminal("t9", prefix),
                    terminal("t1", prefix / "nested"), {"turn": 1}]):
            self.assertEqual(client.send("reconcile"), {"turn": 1})
        for sender_cwd, target_cwd in [(prefix, sibling), (sibling, prefix)]:
            with self.subTest(sender_cwd=sender_cwd, target_cwd=target_cwd), \
                    patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                    patch.object(client, "call", side_effect=[
                        {"core": {"id": "test-core"}}, terminal("t9", sender_cwd),
                        terminal("t1", target_cwd)]) as call:
                with self.assertRaisesRegex(RuntimeError, "directory scope"):
                    client.send("reconcile")
                self.assertEqual(call.call_count, 3)

    def test_failed_or_ambiguous_delivery_remains_pending_across_restart(self):
        engine = w.Engine(self.config)
        snapshot = {"t1": "idle", "t2": "idle"}
        engine.step(snapshot, 0, lambda _: None)
        for now in range(10, 60, 10):
            engine.step(snapshot, now, lambda _: None)
        def uncertain(_):
            raise TimeoutError("uncertain delivery")
        with self.assertRaises(TimeoutError):
            engine.step(snapshot, 60, uncertain)
        restarted = w.Engine(self.config)
        self.assertTrue(restarted.state["pending"])
        for now in range(100, 300, 10):
            restarted.step(snapshot, now, lambda _: self.fail("duplicate send"))

    def test_new_idle_episode_rearms_spent_reminder_budget(self):
        self.raw.update(idle_seconds=20, cooldown_seconds=20, max_reminders=1)
        self.config_path.write_text(json.dumps(self.raw))
        engine = w.Engine(w.Config.load(self.config_path))
        sends = []
        idle = {"t1": "idle", "t2": "idle"}
        def send(message):
            sends.append(message)
            return {"turn": len(sends)}
        for now in [0, 10, 20, 30, 40]:
            engine.step(idle, now, send)
        self.assertEqual(len(sends), 1)
        engine.step({"t1": "working", "t2": "idle"}, 50, send)
        engine.step({"t1": "changed", "t2": "idle"}, 60, send)
        for now in range(70, 971, 10):
            engine.step(idle, now, send)
        self.assertEqual(len(sends), 2)
        self.assertIn("Message ID: run-1.watchdog.2", sends[1])

    def test_idle_reminder_retries_after_definite_preflight_rejection(self):
        cfg = w.dataclasses.replace(self.config, idle_seconds=20, cooldown_seconds=600, max_reminders=1)
        engine = w.Engine(cfg)
        idle = {"t1": "idle", "t2": "idle"}
        with patch.object(w.HC, "send", side_effect=[w.DeliveryNotAttempted("status changed"), {"turn": 1}]) as send:
            engine.step(idle, 0, send)
            engine.step(idle, 10, send)
            with self.assertRaises(w.DeliveryNotAttempted):
                engine.step(idle, 20, send)
            state = w.load_state(cfg)
            self.assertFalse(state["pending"])
            self.assertEqual((state["last_sent_wall"], state["idle_attempts"], state["reminders"]), (0, 0, 0))
            for now in [30, 40, 50]:
                engine.step(idle, now, send)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(engine.state["idle_attempts"], 1)

    def test_completed_run_releases_only_its_own_orchestrator(self):
        for decision, owner, release in [("complete", "t1", True), ("complete", "t3", False),
                                         ("blocked", "t1", False)]:
            w.write_decision(self.config, decision, "recorded evidence")
            with self.subTest(decision=decision, owner=owner), \
                    patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                    patch.object(w.signal, "signal"), \
                    patch.object(w.HC, "verify_core"), \
                    patch.object(w.HC, "list_terminals", return_value=[
                        {"address": owner, "state": "live"}]) as members, \
                    patch.object(w.HC, "call") as call:
                self.assertEqual(w.run(self.config), 0 if decision == "complete" else 2)
                if decision == "complete":
                    members.assert_called_once_with(labels={"watchdog-job": "run-1"})
                if release:
                    call.assert_called_once_with(["label", "--json", "t1", "watchdog-job="])
                else:
                    call.assert_not_called()

    def test_completion_decision_stops_watchdog_while_orchestrator_is_working(self):
        engine = w.Engine(self.config)
        w.write_decision(self.config, "complete", "checks passed")
        self.assertEqual(engine.step({"t1": "working"}, 0, lambda _: self.fail()), "complete")

    def test_snapshot_excludes_watchdog_tracks_label_members_and_required_agents(self):
        client = w.HC(self.config)
        entries = [{"address": "t1", "state": "live", "status": {"state": "idle"}},
                   {"address": "t3", "state": "live", "status": {"state": "working"}},
                   {"address": "t9", "state": "live", "status": {"state": "working"}}]
        with patch.object(client, "call", side_effect=[{"core": {"id": "test-core"}}, {"terminals": entries}]):
            self.assertEqual(client.snapshot("t9"), {"t1": w.AgentObservation("idle", "orchestrator"),
                                                     "t2": w.AgentObservation("missing"),
                                                     "t3": w.AgentObservation("working")})

    def test_snapshot_reads_roles_for_finished_and_missing_required_agents(self):
        client = w.HC(self.config)
        orch = {**terminal("t1", self.root), "labels": {"watchdog-role": "reviewer"}}
        reviewer = {**terminal("t2", self.root), "labels": {"watchdog-role": "reviewer"}}
        finished = {**reviewer, "state": "finished", "status": None}
        core = {"core": {"id": "test-core"}}
        polls = [core, {"terminals": [orch, reviewer]}, core, {"terminals": [orch, finished]},
                 core, {"terminals": [orch]}, core, {"terminals": [orch]}]
        with patch.object(client, "call", side_effect=polls):
            for status in ["idle", "finished", "missing", "missing"]:
                with self.subTest(status=status):
                    self.assertEqual(client.snapshot("t9"), {"t1": w.AgentObservation("idle", "orchestrator"),
                                                             "t2": w.AgentObservation(status, "reviewer")})

    def test_membership_change_even_when_new_member_is_idle(self):
        gate = w.StatusGate(20, 10, w.QUIET_STATES)
        gate.observe({"t1": "idle"}, 0)
        gate.observe({"t1": "idle"}, 10)
        self.assertFalse(gate.observe({"t1": "idle", "t3": "idle"}, 20))

    def test_core_identity_mismatch_is_not_idle(self):
        client = w.HC(self.config)
        with patch.object(client, "call", return_value={"core": {"id": "other"}}):
            with self.assertRaises(RuntimeError):
                client.snapshot("t9")

    def test_turn_change_detects_work_between_idle_observations(self):
        client = w.HC(self.config)
        first = {"address": "t1", "state": "live", "status": {"state": "idle"}, "turn": 1}
        later = {**first, "turn": 2}
        with patch.object(client, "call", side_effect=[
            {"core": {"id": "test-core"}}, {"terminals": [first]},
            {"core": {"id": "test-core"}}, {"terminals": [later]}]):
            self.assertEqual(client.snapshot("t9")["t1"], w.AgentObservation("idle", "orchestrator"))
            self.assertEqual(client.snapshot("t9")["t1"], w.AgentObservation("changed", "orchestrator"))

    def test_snapshot_keeps_herdr_status_time_and_actual_quiet_state(self):
        client = w.HC(self.config)
        working = {**terminal("t1", self.root, "working"), "status_ms": 12000}
        idle = {**terminal("t1", self.root), "status_ms": 16000}
        finished = {**idle, "state": "finished", "finished_ms": 22000}
        with patch.object(client, "verify_core"), patch.object(
                client, "list_terminals", side_effect=[[working], [idle], [idle], [finished]]):
            self.assertEqual(client.snapshot("t9")["t1"].since_ms, 12000)
            observed = client.snapshot("t9")["t1"]
            self.assertEqual((observed.status, observed.quiet_status, observed.since_ms), ("changed", "idle", 16000))
            self.assertEqual(client.snapshot("t9")["t1"].since_ms, 16000)
            self.assertEqual(client.snapshot("t9")["t1"].since_ms, 22000)

    def test_unreadable_or_malformed_plan_not_complete(self):
        w.write_decision(self.config, "complete", "checks passed")
        self.plan.write_bytes(b"\xff")
        self.assertIsNone(w.read_decision(self.config))
        self.plan.unlink()
        self.assertIsNone(w.read_decision(self.config))

    def test_delivery_pending_not_rearmed_by_worker_activity(self):
        engine = w.Engine(self.config)
        engine.state["pending"] = True
        engine.step({"t1": "idle", "t2": "working"}, 0, lambda _: self.fail())
        self.assertTrue(engine.state["pending"])

    def test_pending_delivery_rearms_on_orchestrator_activity_between_polls(self):
        engine = w.Engine(self.config)
        engine.state["pending"] = True
        engine.step({"t1": "changed", "t2": "idle"}, 0, lambda _: self.fail())
        self.assertFalse(engine.state["pending"])

    def test_returned_idle_reminders_keep_watching_up_to_attempt_limit(self):
        cfg = w.dataclasses.replace(self.config, idle_seconds=20, cooldown_seconds=30, max_reminders=2)
        engine = w.Engine(cfg)
        idle = {"t1": "idle", "t2": "finished"}
        with patch.object(w.HC, "send", return_value={"turn": 1, "started": False}) as send:
            for now in range(0, 111, 10):
                engine.step(idle, now, send)
            self.assertEqual(send.call_count, 2)
        self.assertFalse(engine.state["pending"])
        self.assertEqual(engine.state["outcome"], "monitoring")

    def test_corrupt_state_is_fatal_not_a_fresh_start(self):
        self.config.state.write_text("{")
        with self.assertRaises(ValueError):
            w.load_state(self.config)

    def test_hc_session_change_rejects_state(self):
        w.atomic_json(self.config.state, w.load_state(self.config))
        with patch.dict(w.os.environ, {"HC_SESSION": "different-session"}):
            with self.assertRaises(ValueError):
                w.load_state(self.config)

    def test_hc_call_timeout_bad_json_and_nonzero_are_not_success(self):
        client = w.HC(self.config)
        for stdout, code in [("not json", 0), ("{}", 9)]:
            result = w.subprocess.CompletedProcess([], code, stdout, "failed")
            with patch.object(w.subprocess, "run", return_value=result):
                with self.assertRaises((ValueError, RuntimeError)):
                    client.call(["ls"])
        with patch.object(w.subprocess, "run", side_effect=w.subprocess.TimeoutExpired("hc", 1)):
            with self.assertRaises(w.subprocess.TimeoutExpired):
                client.call(["send"])

    def test_completion_accepts_done_like_idle(self):
        w.write_decision(self.config, "complete", "checks passed")
        engine = w.Engine(self.config)
        self.assertEqual(engine.step({"t1": "done", "t2": "idle"}, 0, lambda _: self.fail()), "complete")


    def test_blank_pending_task_prevents_success(self):
        self.plan.write_text("- [x] Verified\n- [ ]\n")
        with self.assertRaises(ValueError):
            w.write_decision(self.config, "complete", "checks passed")

    def test_restart_resets_stale_complete_outcome(self):
        state = w.load_state(self.config)
        state["outcome"] = "complete"
        w.atomic_json(self.config.state, state)
        self.assertEqual(w.Engine(self.config).state["outcome"], "monitoring")

    def test_runtime_expiration_does_not_complete_job(self):
        cfg = w.dataclasses.replace(self.config, max_runtime_seconds=1)
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t1b"}), \
                patch.object(w.signal, "signal"), \
                patch.object(w.time, "monotonic", side_effect=[0, 2]):
            self.assertEqual(w.run(cfg), 2)
        self.assertEqual(json.loads(cfg.state.read_text())["outcome"], "expired")

    def test_standby_does_not_consume_monitoring_runtime(self):
        stop = w.threading.Event()
        cfg = w.dataclasses.replace(self.config, max_runtime_seconds=30)
        clock = iter([0, 1000, 1010])
        now = 0
        modes = iter(["standby", "enabled", "enabled"])

        def advance(_):
            nonlocal now
            mode = next(modes)
            self.assertEqual(w.load_state(cfg)["steering"], mode)
            self.assertTrue(w.load_state(cfg)["ready"])
            now = next(clock, None)
            if now is None:
                stop.set()

        now = next(clock)
        with patch.object(w.time, "monotonic", side_effect=lambda: now), \
                patch.object(w.HC, "snapshot", return_value={"t1": w.AgentObservation("idle")}), \
                patch.object(w, "queue_hint", side_effect=[w.Steering("standby"), w.Steering(), w.Steering()]), \
                patch.object(stop, "wait", side_effect=advance), patch.object(w.HC, "send") as send:
            w.serve(cfg, "t9", stop, persistent=True)
        send.assert_not_called()

    def test_server_pauses_resumes_and_retains_dashboard_after_completion(self):
        cfg = self.config
        stop = w.threading.Event()
        snapshot = {"t1": w.AgentObservation("working", "orchestrator"), "t2": w.AgentObservation("idle")}

        def transitions():
            yield "monitoring", 1
            w.request_monitoring(cfg, "t9", False)
            yield "stopped", 1
            w.request_monitoring(cfg, "t8", True)
            yield "stopped", 1
            w.request_monitoring(cfg, "t9", True)
            yield "monitoring", 2
            w.write_decision(cfg, "blocked", "Need input")
            yield "blocked", 2
            w.request_monitoring(cfg, "t9", True)
            yield "blocked", 2
            w.clear_block(cfg)
            yield "stopped", 2
            w.request_monitoring(cfg, "t9", True)
            yield "monitoring", 3
            w.write_decision(cfg, "complete", "Verified")
            yield "complete", 3
            w.request_monitoring(cfg, "t9", True)
            yield "complete", 3

        steps = transitions()
        current = next(steps)
        def inspect(_):
            nonlocal current
            expected, polls = current
            state = w.load_state(cfg)
            self.assertEqual(state["terminal"], "t9")
            self.assertEqual(state["outcome"], expected)
            self.assertEqual(state["ready"], expected == "monitoring")
            self.assertEqual(observe.call_count, polls)
            dashboard.update.assert_called_with(snapshot if state["ready"] else {}, expected)
            current = next(steps, None)
            if not current:
                stop.set()

        with w.instance_lock(cfg.state), patch.object(stop, "wait", side_effect=inspect), \
                patch.object(w, "_dashboard") as dashboard, \
                patch.object(w.HC, "snapshot", return_value=snapshot) as observe, \
                patch.object(w.HC, "release_orchestrator") as release:
            w.serve(cfg, "t9", stop, persistent=True)
        release.assert_called_once()
        self.assertEqual(w.load_state(cfg)["outcome"], "complete")

    def test_reopening_completed_dashboard_never_polls_agents(self):
        w.write_decision(self.config, "complete", "Independent verification")
        stop = w.threading.Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()), \
                patch.object(w.HC, "snapshot") as observe, \
                patch.object(w.HC, "release_orchestrator", side_effect=RuntimeError("Core unavailable")):
            w.serve(self.config, "t9", stop, persistent=True)
        observe.assert_not_called()
        self.assertEqual(w.load_state(self.config)["outcome"], "complete")
        stop.clear()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()), \
                patch.object(w.HC, "call") as request, patch.object(w, "_dashboard") as dashboard:
            w.serve(self.config, "t10", stop, persistent=True)
            dashboard.update.assert_called_once_with({}, "complete")
        request.assert_not_called()

    def test_broken_console_cannot_stop_monitoring(self):
        stop = w.threading.Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()), \
                patch.object(w.HC, "snapshot", return_value={"t1": w.AgentObservation("idle")}) as snapshot, \
                patch.object(w, "_dashboard") as dashboard:
            dashboard.update.side_effect = RuntimeError("Detached console")
            w.serve(self.config, "t9", stop, persistent=True)
        snapshot.assert_called_once()
        self.assertEqual(w.load_state(self.config)["outcome"], "stopped")

    def test_persistent_server_sends_team_server_notice(self):
        engine = w.Engine(self.config)
        engine.state.update(terminal="t9", ready=True)
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            engine.step({"t1": "idle", "t2": "error"}, 0, send)
            message = send.call_args.args[0]
            self.assertIn("Type: TEAM_SERVER_WORKER_ERROR", message)
            self.assertIn("The Team Server observed", message)

    def test_shutdown_marks_stopped_not_complete(self):
        stop = w.threading.Event()
        def stopping_wait(_):
            stop.set()
        snapshot = {"t1": w.AgentObservation("working", "orchestrator"), "t2": w.AgentObservation("idle")}
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                patch.object(w.signal, "signal"), \
                patch.object(w.threading, "Event", return_value=stop), \
                patch.object(stop, "wait", side_effect=stopping_wait), \
                patch.object(w.HC, "snapshot", return_value=snapshot):
            self.assertEqual(w.run(self.config), 130)
        self.assertEqual(json.loads(self.config.state.read_text())["outcome"], "stopped")

    def test_cooldown_and_rearming_allow_second_reminder(self):
        cfg = w.dataclasses.replace(self.config, idle_seconds=20, cooldown_seconds=100)
        engine = w.Engine(cfg)
        idle = {"t1": "idle", "t2": "idle"}
        sent = []
        def send(message):
            sent.append(message)
            return {"turn": len(sent)}
        for now in [0, 10, 20]:
            engine.step(idle, now, send)
        engine.step({"t1": "working", "t2": "idle"}, 30, send)
        for now in range(40, 120, 10):
            engine.step(idle, now, send)
        self.assertEqual(len(sent), 1)
        engine.step(idle, 120, send)
        self.assertEqual(len(sent), 2)

    def test_duplicate_terminal_records_rejected(self):
        row = {"address": "t1", "state": "live", "status": "idle"}
        client = w.HC(self.config)
        with patch.object(client, "call", side_effect=[
                {"core": {"id": "test-core"}}, {"terminals": [row, row]}]):
            with self.assertRaises(ValueError):
                client.snapshot("t9")


    def test_mixed_done_idle_reminder_lists_all_observed_workers(self):
        engine = w.Engine(self.config)
        sent = []
        def send(message):
            sent.append(message)
            return {"turn": 1}
        snapshot = {"t1": "done", "t3": "done", "t2": "idle"}
        steering = w.Steering(hint="Complete local stage cache.review.", actionable=True)
        for now in range(0, 61, 10):
            engine.step(snapshot, now, send, steering=steering)
        self.assertEqual(len(sent), 1)
        body = sent[0].split("\n\n", 1)[1]
        self.assertTrue(body.startswith(steering.hint))
        self.assertIn("Workers: t2, t3.", body)
        self.assertIn("Reconcile reports and checkpoints", body)
        self.assertIn("Verify the result before recording completion", body)
        self.assertNotIn(str(self.config.plan), body)

    def test_done_send_rechecks_target_without_force(self):
        client = w.HC(self.config)
        preflight = [{"core": {"id": "test-core"}}, terminal("t9", self.root)]
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}):
            with patch.object(client, "call", side_effect=[
                    *preflight, terminal("t1", self.root, "done"), {"turn": 1}]) as call:
                client.send("reconcile")
                self.assertEqual(call.call_args.args[0], ["send", "--json", "t1", "reconcile"])
            for state in ["working", "blocked", "error", None]:
                with patch.object(client, "call", side_effect=[
                        *preflight, terminal("t1", self.root, state)]) as call:
                    with self.assertRaisesRegex(w.DeliveryNotAttempted, "does not allow this reminder"):
                        client.send("reconcile")
                    self.assertEqual(call.call_count, 3)

    def test_orchestrator_status_alone_does_not_decide_a_job(self):
        engine = w.Engine(self.config)
        for now in range(0, 81, 10):
            self.assertEqual(engine.step({"t1": "blocked", "t2": "done"}, now,
                                         lambda _: self.fail("must not send")), "monitoring")
        self.assertEqual(engine.state["outcome"], "monitoring")

    def test_run_exits_incomplete_if_orchestrator_terminal_finished(self):
        snapshot = {"t1": w.AgentObservation("finished", "orchestrator"), "t2": w.AgentObservation("finished")}
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                patch.object(w.signal, "signal"), \
                patch.object(w.HC, "snapshot", return_value=snapshot), \
                patch.object(w.HC, "send") as send, \
                patch.object(w.threading.Event, "wait", side_effect=AssertionError("must exit")) as wait:
            self.assertEqual(w.run(self.config), 2)
        send.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(w.load_state(self.config)["outcome"], "orchestrator_finished")
        self.assertIsNone(w.read_decision(self.config))

    def test_explicit_block_decision_accepts_unchecked_plan(self):
        self.plan.write_text("- [ ] Pending human decision\n")
        engine = w.Engine(self.config)
        w.write_decision(self.config, "blocked", "User must choose a migration strategy")
        self.assertEqual(engine.step({"t1": "working", "t2": "done"}, 0,
                                     lambda _: self.fail("must not send")), "blocked")
        self.assertEqual(json.loads(self.config.state.read_text())["outcome"], "blocked")

    def test_run_exits_on_block_decision_without_polling_agents(self):
        w.write_decision(self.config, "blocked", "User must approve access")
        with patch.dict(w.os.environ, {"HC_TERMINAL_ID": "t9"}), \
                patch.object(w.signal, "signal"), \
                patch.object(w.HC, "snapshot") as snapshot, \
                patch.object(w.HC, "send") as send, \
                patch.object(w.threading.Event, "wait") as wait:
            self.assertEqual(w.run(self.config), 2)
        snapshot.assert_not_called()
        send.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(json.loads(self.config.state.read_text())["outcome"], "blocked")


    def test_blocked_worker_keeps_monitoring_and_resets_idle_timer(self):
        engine = w.Engine(self.config)
        idle = {"t1": "done", "t2": "idle"}
        for now in [0, 10, 20]:
            engine.step(idle, now, lambda _: self.fail())
        for now in [30, 40, 50, 60, 70]:
            self.assertEqual(engine.step({"t1": "done", "t2": "blocked"}, now,
                                         lambda _: self.fail()), "monitoring")
        self.assertFalse(engine.state["pending"])
        self.assertEqual(engine.state["outcome"], "monitoring")
        self.assertEqual(engine.step(idle, 80, lambda _: self.fail()), "monitoring")

    def test_worker_error_notifies_done_orchestrator_immediately(self):
        engine = w.Engine(self.config)
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            engine.step({"t1": "done", "t2": "working"}, 0, send)
            send.assert_not_called()
            engine.step({"t1": "done", "t2": "error"}, 10, send)
            send.assert_called_once()
        message = send.call_args.args[0]
        self.assertIn("WATCHDOG_WORKER_ERROR", message)
        self.assertIn("hc read --lines 100 t2", message)

    def test_worker_errors_notify_working_orchestrator_and_rearm_after_recovery(self):
        engine = w.Engine(self.config)
        errors = {"t1": "working", "t2": "error", "t3": "error"}
        with patch.object(w.HC, "send", return_value={"turn": 1}) as send:
            engine.step(errors, 0, send)
            w.Engine(self.config).step(errors, 10, send)
            send.assert_called_once()
            self.assertEqual(send.call_args.kwargs, {"statuses": w.NOTIFIABLE_STATES})
            self.assertIn("hc read --lines 100 t3", send.call_args.args[0])
            engine.step({**errors, "t2": "working"}, 20, send)
            engine.step(errors, 30, send)
            self.assertEqual(send.call_count, 2)
            self.assertIn("hc read --lines 100 t2", send.call_args.args[0])
            self.assertNotIn("hc read --lines 100 t3", send.call_args.args[0])

    def test_worker_error_defers_until_recipient_can_receive_and_retries_preflight_failure(self):
        engine = w.Engine(self.config)
        with patch.object(w.HC, "send", side_effect=[w.DeliveryNotAttempted("status changed"), {"turn": 1}]) as send:
            engine.step({"t1": "blocked", "t2": "error"}, 0, send)
            send.assert_not_called()
            with self.assertRaises(w.DeliveryNotAttempted):
                engine.step({"t1": "idle", "t2": "error"}, 10, send)
            engine.step({"t1": "idle", "t2": "error"}, 20, send)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])

    def test_uncertain_worker_error_delivery_is_not_repeated(self):
        engine = w.Engine(self.config)
        errors = {"t1": "idle", "t2": "error"}
        with patch.object(w.HC, "send", side_effect=TimeoutError("uncertain delivery")) as send:
            with self.assertRaises(TimeoutError):
                engine.step(errors, 0, send)
            w.Engine(self.config).step(errors, 10, send)
            send.assert_called_once()



if __name__ == "__main__":
    unittest.main()
