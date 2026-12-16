"""Isolated tests for verified local Herdr operations."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
sys.path.insert(0, SCRIPTS)
try:
    from team_runtime import LAUNCH_LABEL, SUPERVISOR_LABEL, Runtime, discover_core
    from team_server import AgentObservation, Config, DeliveryNotAttempted, instance_lock
finally:
    sys.path.remove(SCRIPTS)


def terminal(ident, directory, **fields):
    return {"address": ident, "state": "live", "status": {"state": "idle"},
            "cwd": str(directory), "foreground": {"cwd": str(directory)}, "labels": {}, **fields}


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.config_path = self.root / "watchdog.json"
        self.config = Config("run-1", "core-1", "t1", ["t1"], "watchdog-job=run-1",
                             self.root / "plan.md", self.root / "decision.json", self.root / "state.json",
                             cwd_prefix=self.project)
        self.runtime = Runtime(self.config, self.config_path, self.project / "job.json")

    def test_discover_core_reads_server_status(self):
        with patch("team_runtime.hc_call", return_value={"core": {"id": "core-1"}}) as call:
            self.assertEqual(discover_core(), "core-1")
        call.assert_called_once_with(["server", "status", "--json"])

    def test_verified_send_checks_current_directories_and_sets_sender(self):
        workspace = self.project / "workspace"
        data = [{"core": {"id": "core-1"}}, terminal("t1", self.project),
                terminal("t2", workspace, cwd=str(self.root)), {"turn": 42}]
        with patch.object(self.runtime.client, "call", side_effect=data) as call:
            self.assertEqual(self.runtime.send("t1", "t2", "Implement", quiet=True), {"turn": 42})
        requests = [c.kwargs["request"] for c in call.call_args_list[1:3]]
        self.assertEqual([r["params"] for r in requests], [{"terminal": "t1"}, {"terminal": "t2"}])
        self.assertTrue(all(r["method"] == "terminal.get" for r in requests))
        self.assertEqual(call.call_args.args[0], ["send", "--json", "--if", "idle", "t2", "Implement"])
        self.assertEqual(call.call_args.kwargs, {"caller": "t1"})

    def test_project_fallback_excludes_workers_and_outside_directories(self):
        lead = terminal("t1", self.project, foreground=None)
        worker = terminal("t2", self.project)
        core = {"core": {"id": "core-1"}}
        with patch.object(self.runtime.client, "call", side_effect=[core, worker, lead, {"turn": 1}]):
            self.assertEqual(self.runtime.send("t2", "t1", "Report"), {"turn": 1})
        for source, target in [
            (lead, {**worker, "foreground": None}),
            ({**lead, "cwd": str(self.root)}, worker),
            ({**lead, "foreground": {"cwd": str(self.root)}}, worker),
            ({**lead, "foreground": {"cwd": "relative"}}, worker),
        ]:
            with self.subTest(source=source, target=target), \
                    patch.object(self.runtime.client, "call", side_effect=[core, source, target]):
                with self.assertRaises(DeliveryNotAttempted):
                    self.runtime.send("t1", "t2", "Implement")

    def test_server_and_orchestrator_can_monitor_without_foreground(self):
        server = terminal("t9", self.project, foreground=None, parent="t1", argv=["--job-file", "job.json"])
        lead = terminal("t1", self.project, foreground={"cwd": None})
        state = {"terminal": "t9", "outcome": "monitoring", "ready": True}
        with patch("team_runtime.load_state", return_value=state), \
                patch.object(self.runtime, "members", return_value={"t1": AgentObservation("idle")}):
            self.assertTrue(self.runtime._server_status(server)["ready"])
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t9"}), \
                patch.object(self.runtime.client, "call", side_effect=[
                    {"core": {"id": "core-1"}}, server, lead, {"turn": 1}]):
            self.assertEqual(self.runtime.client.send("Reminder"), {"turn": 1})

    def test_send_rejects_wrong_scope_wrong_core_and_busy_assignment_before_typing(self):
        core = {"core": {"id": "core-1"}}
        source = terminal("t1", self.project)
        cases = [([{"core": {"id": "wrong"}}], "identity"),
                 ([core, source, terminal("t2", self.root / "project-other")], "scope"),
                 ([core, source, terminal("t2", self.project, status={"state": "working"})], "idle or done")]
        for data, error in cases:
            with self.subTest(error=error), patch.object(self.runtime.client, "call", side_effect=data) as call:
                with self.assertRaisesRegex(DeliveryNotAttempted, error):
                    self.runtime.send("t1", "t2", "Implement", quiet=True)
            self.assertNotIn("send", [c.args[0][0] for c in call.call_args_list])

    def test_report_accepts_working_orchestrator_but_rejects_ambiguous_turn(self):
        source = terminal("t2", self.project)
        target = terminal("t1", self.project, status={"state": "working"})
        with patch.object(self.runtime, "verify_route", return_value=(source, target)), \
                patch.object(self.runtime.client, "call", return_value={"turn": True}) as call:
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                self.runtime.send("t2", "t1", "Outcome")
        call.assert_called_once_with(["send", "--json", "t1", "Outcome"], caller="t2")

    def test_observation_does_not_release_foreign_job_label(self):
        source = terminal("t1", self.project)
        target = terminal("t2", self.project, state="finished", labels={"watchdog-job": "other"})
        with patch.object(self.runtime.client, "call", side_effect=[{"core": {"id": "core-1"}}, source,
                                                                   {"terminals": [target]}]) as call:
            with self.assertRaisesRegex(RuntimeError, "does not belong"):
                self.runtime.release_worker("t1", "t2")
        self.assertEqual(call.call_count, 3)

    def test_release_accepts_finished_in_scope_worker(self):
        source = terminal("t1", self.project)
        target = terminal("t2", self.project, state="finished", labels={"watchdog-job": "run-1"})
        with patch.object(self.runtime.client, "call", side_effect=[{"core": {"id": "core-1"}}, source,
                                                                   {"terminals": [target]}, {}]) as call:
            self.runtime.release_worker("t1", "t2")
        self.assertEqual(call.call_args.args[0], ["label", "--json", "t2", "watchdog-job=", "watchdog-role=", f"{LAUNCH_LABEL}="])

    def test_release_recovers_after_label_or_terminal_removal(self):
        source, target = terminal("t1", self.project), terminal("t2", self.project)
        for records in ([target], []):
            with self.subTest(records=records), patch.object(self.runtime.client, "call", side_effect=[
                    {"core": {"id": "core-1"}}, source, {"terminals": records}]) as call:
                self.runtime.release_worker("t1", "t2")
            self.assertEqual(call.call_count, 3)

    def test_reset_checks_job_ownership_and_quiet_status(self):
        source = terminal("t1", self.project)
        target = terminal("t2", self.project, labels={"watchdog-job": "run-1"}, status={"state": "working"})
        with patch.object(self.runtime, "verify_route", return_value=(source, target)), \
                patch.object(self.runtime.client, "call") as call:
            with self.assertRaisesRegex(RuntimeError, "idle or done"):
                self.runtime.reset_worker("t1", "t2", "/new")
            call.assert_not_called()
            target["status"]["state"] = "done"
            self.runtime.reset_worker("t1", "t2", "/new")
        call.assert_called_once_with(["keys", "--json", "t2", "/", "n", "e", "w", "enter"], caller="t1")

    def test_model_arguments_reach_herdr_unchanged_for_each_role(self):
        launches = {
            "designer": ["codex", "--model", "large-design"],
            "reviewer": ["codex", "--model", "large-review"],
            "coder": ["codex", "--oss", "--local-provider", "ollama", "--model", "tiny:latest"],
        }
        with patch.object(self.runtime, "terminal", return_value=terminal("t1", self.project)), \
                patch.object(self.runtime.client, "list_terminals", return_value=[]), \
                patch.object(self.runtime.client, "call", return_value={"address": "t2"}) as call:
            for role, argv in launches.items():
                self.runtime.launch_worker("t1", role, self.project, argv, role)
                command = call.call_args.args[0]
                self.assertIn("--no-notify", command[:command.index("--")])
                self.assertEqual(command[command.index("--") + 1:], argv)

    def test_template_catalog_hides_command_and_checks_launch_confirmation(self):
        row = {"name": "fixture", "description": "Fixture worker", "command": "do not copy"}
        with patch.object(self.runtime.client, "call", return_value={"templates": [row]}) as call:
            self.assertEqual(self.runtime.templates(), {"fixture": "Fixture worker"})
            call.assert_called_once_with(["templates", "--json"])
            call.return_value = {"templates": [row, row]}
            with self.assertRaisesRegex(ValueError, "duplicate"):
                self.runtime.templates()
        with patch.object(self.runtime, "terminal", return_value=terminal("t1", self.project)), \
                patch.object(self.runtime.client, "list_terminals", return_value=[]), \
                patch.object(self.runtime.client, "call", return_value={"address": "t2"}) as call:
            args = "t1", "extra", self.project, ["fixture"], "coder"
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                self.runtime.launch_worker(*args, template="fixture")
            call.return_value = {"address": "t2", "template": "fixture"}
            self.assertEqual(self.runtime.launch_worker(*args, template="fixture"), "t2")
            command = call.call_args.args[0]
            self.assertEqual(command[-3:-1], ["--", "fixture"])
            self.assertIn("Never use hc send", command[-1])
            self.assertIn("job report", command[-1])

    def test_interrupt_validates_worker_and_reports_unconfirmed_stop(self):
        target = terminal("t2", self.project, status={"state": "working"})
        with patch.object(self.runtime, "verify_route", return_value=({}, target)), \
                patch.object(self.runtime.client, "call", return_value={"outcome": "unknown"}) as call:
            with self.assertRaisesRegex(RuntimeError, "does not belong"):
                self.runtime.interrupt_worker("t1", "t2", self.project)
            target["labels"]["watchdog-job"] = "run-1"
            with self.assertRaisesRegex(ValueError, "outside"):
                self.runtime.interrupt_worker("t1", "t2", self.root)
            call.assert_not_called()
            self.assertEqual(self.runtime.interrupt_worker("t1", "t2", self.project), "unknown")
            call.assert_called_once_with(["interrupt", "--json", "t2"], caller="t1")
            target["status"] = "idle"
            self.assertEqual(self.runtime.interrupt_worker("t1", "t2", self.project), "already quiet")
            target["status"] = None
            self.assertEqual(self.runtime.interrupt_worker("t1", "t2", self.project), "unknown")
            self.assertEqual(call.call_count, 1)

    def test_retire_preserves_bound_terminals_and_refuses_busy_workers(self):
        target = terminal("t2", self.project, labels={"watchdog-job": "run-1"}, parent="t1")
        terminals = {"t1": terminal("t1", self.project), "t2": target}
        with patch.object(self.runtime, "terminal", side_effect=terminals.__getitem__), \
                patch.object(self.runtime.client, "call", return_value={"address": "t2", "state": "finished"}) as call:
            self.runtime.retire_worker("t1", "t2", self.project)
            target["labels"][LAUNCH_LABEL] = "launched"
            target["status"] = "working"
            with self.assertRaisesRegex(RuntimeError, "idle or done"):
                self.runtime.retire_worker("t1", "t2", self.project)
            call.assert_not_called()
            target["status"] = "done"
            self.runtime.retire_worker("t1", "t2", self.project)
            call.assert_called_once_with(["kill", "--json", "t2"], caller="t1")

    def test_named_worker_recovers_matching_launch_without_starting_second_process(self):
        parent = terminal("t1", self.project)
        with patch.object(self.runtime, "terminal", return_value=parent), \
                patch.object(self.runtime.client, "list_terminals", return_value=[]) as listed, \
                patch.object(self.runtime.client, "call", return_value={"address": "t2"}) as call:
            self.assertEqual(self.runtime.launch_worker("t1", "reviewer-1", self.project, ["agent"], "reviewer"), "t2")
            command = call.call_args.args[0]
            label = next(arg.split("=", 1)[1] for arg in command if arg.startswith(f"{LAUNCH_LABEL}="))
            listed.return_value = [terminal("t2", self.project, name="reviewer-1", parent="t1",
                                            labels={"watchdog-job": "run-1", "watchdog-role": "reviewer",
                                                    LAUNCH_LABEL: label})]
            call.reset_mock()
            self.assertEqual(self.runtime.launch_worker("t1", "reviewer-1", self.project, ["agent"], "reviewer"), "t2")
            with self.assertRaisesRegex(RuntimeError, "already belongs"):
                self.runtime.launch_worker("t1", "reviewer-1", self.project, ["agent", "--model", "large"], "reviewer")
            call.assert_not_called()

    def test_server_launch_labels_supervisor_and_refuses_hidden_existing_lock(self):
        parent = terminal("t1", self.project)
        with patch.object(self.runtime, "terminal", return_value=parent), \
                patch.object(self.runtime, "_server_record", return_value=None), \
                patch.object(self.runtime.client, "call", side_effect=[{}, {"address": "t2"}]) as call:
            with instance_lock(self.config.state):
                with self.assertRaisesRegex(RuntimeError, "owns this state file"):
                    self.runtime.ensure_server()
            call.assert_not_called()
            self.assertEqual(self.runtime.ensure_server(), {"terminal": "t2", "state": "starting", "ready": False})
        self.assertIn(f"{SUPERVISOR_LABEL}=run-1", call.call_args.args[0])
        self.assertNotIn("watchdog-job=run-1", call.call_args.args[0])

    def test_inspection_launch_uses_orchestrator_parent_without_reclaiming_label(self):
        for decision in ("complete", "blocked"):
            with self.subTest(decision=decision), patch("team_runtime.read_decision", return_value=decision), \
                    patch.object(self.runtime, "_server_record", return_value=None), \
                    patch.object(self.runtime, "terminal", return_value=terminal("t1", self.project)), \
                    patch.object(self.runtime.client, "call", return_value={"address": "t2"}) as call:
                self.runtime.ensure_server()
                call.assert_called_once()
                argv = call.call_args.args[0]
                self.assertEqual(argv[argv.index("--parent") + 1], "t1")
                self.assertIn("--outlive-parent", argv)
                self.assertNotIn("--no-parent", argv)

    def test_parentless_server_is_not_reused_for_monitoring(self):
        record = terminal("t9", self.project, parent=None, argv=["--job-file", "job.json"])
        with patch.object(self.runtime, "_server_record", return_value=record):
            self.assertFalse(self.runtime.server_status()["ready"])
            with self.assertRaisesRegex(RuntimeError, "no orchestrator parent"):
                self.runtime.ensure_server()

    def test_server_adopts_unlabeled_legacy_terminal_and_uses_its_snapshot(self):
        watchdog = terminal("t3", self.project, argv=["uv", "run", "--no-project", "/skills/hc_watchdog.py",
                                                       "run", "--config", str(self.config_path)])
        parent = terminal("t1", self.project, labels={"watchdog-job": "run-1"})
        with patch.object(self.runtime.client, "verify_core"), \
                patch.object(self.runtime, "terminal", return_value=parent), \
                patch.object(self.runtime.client, "list_terminals", return_value=[watchdog]), \
                patch.object(self.runtime, "members", return_value={"t1": AgentObservation("working")}), \
                patch.object(self.runtime.client, "call", return_value={"text": "12:00:00  Agents    t1 (orchestrator) working"}) as call:
            result = self.runtime.ensure_server()
        self.assertEqual(result, {"terminal": "t3", "state": "ready", "ready": True, "unavailable_agents": []})
        call.assert_called_once_with(["read", "--json", "--lines", "100", "t3"])

    def test_previous_finished_server_does_not_block_new_run(self):
        watchdog = terminal("t3", self.project, state="finished", parent="t4", labels={SUPERVISOR_LABEL: "old"},
                            argv=["/skills/hc_watchdog.py", "run", "--config", str(self.config_path)])
        with patch.object(self.runtime.client, "verify_core"), \
                patch.object(self.runtime.client, "list_terminals", return_value=[watchdog]):
            self.assertEqual(self.runtime.server_status(), {"terminal": None, "state": "missing", "ready": False})
            watchdog["state"] = "live"
            with self.assertRaisesRegex(RuntimeError, "different run or Herdr parent"):
                self.runtime.server_status()


if __name__ == "__main__":
    unittest.main()
