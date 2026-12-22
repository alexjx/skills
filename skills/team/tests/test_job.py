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
from team_job import Job, execute, init, parser, state_path
from team_protocol import parse_message
from team_server import AgentObservation, read_decision, write_decision


class JobFixture(unittest.TestCase):
    legacy = False
    version = 5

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
        self.blueprint.write_text("""## Shared
### Architecture
Evict cached reads after a successful write.
### Components
Store owns commits. Cache owns eviction.
### Interfaces
Cache.evict(key) succeeds for an absent key.
## Storage
### Implementation
Call evict after update and delete commit in Store.
### Verification
Prime the cache, update and read the new value. Delete and expect a miss.
""")
        self.path = self.project / "job.json"
        self.runtime = Mock()
        terminal = {"foreground": {"cwd": str(self.project)}, "status": {"state": "idle"}}
        self.runtime.verify_route.return_value = (terminal, terminal)
        self.runtime.client.live_directory.return_value = self.project
        self.runtime.server_status.return_value = {"ready": True}
        self.runtime.send.return_value = {"turn": 4}
        self.runtime.members.return_value = {ident: AgentObservation("idle") for ident in ("t1", "t2", "t3")}
        args = SimpleNamespace(id="cache-job", orchestrator="lead", project=self.project,
                               plan=self.plan, terminal="t1", watchdog_config=None)
        with patch("team_job.discover_core", return_value="test-core"), patch("team_job.Runtime", return_value=self.runtime):
            init(args, self.path)
        self.manifest = json.loads(self.path.read_text())
        if not self.legacy and self.version < 6:
            self.manifest["version"] = self.version
            ledger = state_path(self.path)
            ledger.write_text(json.dumps({**json.loads(ledger.read_text()), "version": self.version}))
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
        implementation = self.manifest["items"]["implement"]
        if self.legacy:
            self.manifest.pop("outcomes")
            self.manifest["version"] = 3
            ledger = state_path(self.path)
            ledger.write_text(json.dumps({**json.loads(ledger.read_text()), "version": 3}))
        else:
            self.manifest["items"].pop("implement")
            implementation.pop("role")
            implementation.pop("depends_on")
            self.manifest["outcomes"]["implement"] = dict(implementation, design="design", worker="coder")
        if self.version == 6:
            self.manifest.pop("designer")
            self.manifest.pop("reviewer")
            self.manifest["slots"].pop("designer")
            self.contract = self.project / "contract.md"
            self.contract.write_text("Evict after commit.")
            self.manifest["contracts"] = {"architecture": dict(artifact=str(self.contract), baseline="abc")}
            self.manifest["items"]["design"]["depends_on"] = ["architecture"]
            self.manifest["outcomes"]["implement"]["tickets"] = ["cache-42"]
        job = self.load()
        job.start()
        job.set_queue_running(True)
        for worker, terminal_id in (("designer", "t2"), ("coder", "t3")):
            if worker not in self.manifest["slots"]:
                continue
            job.bind(worker, terminal_id)
            job.mark_context(worker, None, "Fresh prompt verified")

    def load(self):
        self.path.write_text(json.dumps(self.manifest))
        return Job(self.path, runtime=self.runtime)

    def verify(self, job, item, worker, artifact):
        ident = job.dispatch(item, worker)["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": job.terminals[worker]}):
            job.ack(ident)
            job.report(ident, f"READY\nContext: Review cache invalidation on rollback.\nCandidate: {artifact}\nChecks: tests passed"
                       if job.spec.items[item].role == "coder" else "Completed and verified")
        job.resolve(ident, "verified", "Evidence inspected", artifact, False, False)
        return ident



class JobTests(JobFixture):
    legacy = True

    def test_saved_design_question_can_be_retried_without_a_designer_handoff(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        ident = job.dispatch("implement", "coder")["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t3"}):
            job.ack(ident)
            job.report(ident, "READY\nContext: Replay defaults\nCandidate: abc\nChecks: passed")
        report = job.assignments[ident]["report"]
        report["text"] = report["text"].replace("READY\n", "DESIGN QUESTION\n")
        with self.assertRaisesRegex(ValueError, "legacy question"):
            job.resolve(ident, "blocked", "Need a decision", None, True, False, prerequisites="Read plan")
        job.resolve(ident, "retry", "Use the existing contract", None, False, False, retry_reason="authority")
        self.assertIn("implement", job.status()["ready"])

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

    def test_direct_assignment_requires_lightweight_ack_before_reply(self):
        extra = self.project / "task-guide.md"
        extra.write_text("Apply the cache plan.")
        self.manifest["items"]["design"]["skills"] = [str(extra)]
        job = self.load()
        ident = job.dispatch("design", "designer")["message_id"]
        notice = self.runtime.send.call_args.args[2]
        lookup = SimpleNamespace(command="message", message_id=ident)
        self.assertNotIn("start --assignment", notice)
        self.assertIn("Apply the cache plan.", notice)
        self.assertIn("Action: Design the change", notice)
        self.assertEqual(execute(job, lookup), {"text": notice})
        brief = SimpleNamespace(command="message", message_id=ident, brief=True)
        self.assertEqual(execute(job, brief), {"brief": job.assignments[ident]["brief"]})
        with self.assertRaisesRegex(ValueError, "assigned Herdr terminal t2"):
            job.start(ident)
        with self.assertRaisesRegex(ValueError, "assigned Herdr terminal t2"):
            job.report(ident, "Plan ready")

        extra.write_text("Later task guide revision.")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            self.assertEqual(execute(job, lookup), {"text": notice})
            with self.assertRaisesRegex(ValueError, "terminal t1"):
                execute(job, brief)
            with self.assertRaisesRegex(ValueError, "job ack"):
                job.report(ident, "Plan ready")
            self.assertFalse(self.load().assignments[ident]["started"])
            self.assertEqual(job.ack(ident), {"started": True})
            start_time = job.assignments[ident]["started_at"]
            self.assertEqual(job.ack(ident), {"started": True})
            self.assertEqual(job.assignments[ident]["started_at"], start_time)
            job.report(ident, "Plan ready")
        self.assertTrue(self.load().status()["active"][ident]["started"])

    def test_retained_leader_can_skip_guides_and_recover_after_loss(self):
        job = self.load()
        self.assertEqual(job.start(retained=True)["guides"], [])
        self.assertTrue(job.start()["guides"])
        job.state["orchestrator_guides"] = "old"
        self.assertTrue(job.start(retained=True)["guides"])

    def test_retained_readings_survive_a_gap_and_recovery_is_measured(self):
        extra = self.project / "rules.md"
        extra.write_text("Require rollback.")
        for readings in ([str(extra)], [], [str(extra)]):
            self.manifest["items"]["design"]["skills"] = readings
            job = self.load()
            ident = job.dispatch("design", "designer")["message_id"]
            record = job.assignments[ident]
            with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
                job.ack(ident)
                if "Reuse retained readings" in record["text"]:
                    self.assertEqual(record["guide_chars"], 0)
                    self.assertNotIn("Require rollback.", record["text"])
                    opened = job.start(ident)
                    self.assertEqual(record["repeated_guide_chars"], sum(len(g["text"]) for g in opened["guides"]))
                job.report(ident, "Blueprint ready")
            job.resolve(ident, "retry", "Review updates", None, False, True, retry_reason="review")
        self.assertIn("Reuse retained readings", record["text"])
        self.assertGreater(self.load().assignments[ident]["repeated_guide_chars"], 0)

    def test_continuations_send_changes_and_fresh_sessions_get_full_context(self):
        extra = self.project / "design-rules.md"
        extra.write_text("Check the cache key.")
        self.manifest["items"]["design"]["skills"] = [str(extra)]
        job = self.load()

        def attempt():
            ident = job.dispatch("design", "designer")["message_id"]
            sent = self.runtime.send.call_args.args[2]
            self.assertNotIn("start --assignment", sent)
            with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
                job.ack(ident)
                job.report(ident, "Blueprint ready")
            job.resolve(ident, "retry", "Clarify TTL", None, False, True, retry_reason="review")
            return sent

        first = attempt()
        second = attempt()
        self.assertIn("Check the cache key.", first)
        self.assertNotIn("Check the cache key.", second)
        self.assertNotIn("Reading:", second)
        self.assertIn("Clarify TTL", second)
        self.assertLess(len(second), len(first))
        extra.write_text("Check cache eviction.")
        changed = attempt()
        self.assertIn("Check cache eviction.", changed)
        self.assertNotIn("roles/designer.md", changed)
        job.mark_context("designer", None, "New session")
        fresh = attempt()
        self.assertIn("roles/designer.md", fresh)
        self.assertIn("Check cache eviction.", fresh)

    def test_recovery_reads_frozen_guides(self):
        extra = self.project / "task-guide.md"
        extra.write_text("Apply the cache plan.")
        self.manifest["items"]["design"]["skills"] = [str(extra)]
        job = self.load()
        ident = job.dispatch("design", "designer")["message_id"]
        extra.write_text("New version.")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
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
                         ["reviewer.md"])
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            with self.assertRaisesRegex(ValueError, "assigned Herdr terminal t1"):
                job.dispatch("design", "designer")
        self.assertIn("message_id", job.dispatch("design", "designer"))

    def test_role_guides_are_selected_only_by_assigned_role(self):
        from team_protocol import guide_paths
        roles = [guide_paths(role)[0] for role in ("coder", "reviewer", "designer", "planner")]
        extra = self.project / "rules.md"
        extra.write_text("Project-specific check.")
        self.manifest["items"]["implement"]["skills"] = list(map(str, [*roles, extra]))
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        ident = job.dispatch("implement", "coder")["message_id"]
        record = job.assignments[ident]
        self.assertEqual([g["path"] for g in record["guides"]], list(map(str, [roles[0], self.blueprint, extra])))
        for path in roles[1:]:
            self.assertNotIn(path.read_text().strip(), record["text"])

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
                         ["designer.md", "reviewer.md"])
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

    def test_dispatch_preserves_active_work_and_obeys_server_and_concurrency(self):
        self.manifest["max_parallel"] = 1
        self.manifest["items"]["follow-up-design"] = {
            **self.manifest["items"]["design"], "action": "Design a separate change"}
        job = self.load()
        self.runtime.server_status.return_value = {"ready": False}
        with self.assertRaisesRegex(ValueError, "Team Server"):
            job.dispatch("design", "designer")
        self.runtime.server_status.return_value = {"ready": True}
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


class DesignPreviewTests(JobFixture):
    def test_design_reading_stays_with_designer(self):
        skill = self.project / "SKILL.md"
        skill.write_text("Evaluate alternatives for cache ownership.")
        self.manifest["items"]["design"]["skills"] = [str(skill)]
        job = self.load()
        design = self.verify(job, "design", "designer", str(self.blueprint))
        self.assertIn(skill.read_text(), job.assignments[design]["text"])
        coding = job.dispatch("implement", "coder")["message_id"]
        brief = job.assignments[coding]["text"]
        self.assertIn(self.blueprint.read_text().strip(), brief)
        self.assertNotIn(skill.read_text(), brief)

    def test_preview_matches_verified_slice_without_unlocking_work(self):
        self.manifest["outcomes"]["implement"]["sections"] = ["Storage"]
        self.blueprint.write_text("Approved behavior\n" + self.blueprint.read_text() + "## Other\nUnrelated\n")
        job = self.load()
        args = parser().parse_args(["--job-file", str(self.path), "design", "preview", "implement",
                                    "--artifact", str(self.blueprint)])
        before = state_path(self.path).read_bytes()
        preview = execute(job, args)
        self.assertEqual(state_path(self.path).read_bytes(), before)
        self.assertEqual(preview["brief"], job.design_briefs("design")["implement"])
        self.assertEqual(preview["blueprint"]["text"], self.blueprint.read_text().split("## Other")[0])
        self.verify(job, "design", "designer", str(self.blueprint))
        self.assertEqual([preview["blueprint"]], job.blueprints("implement"))

    def test_preview_rejects_incomplete_slice(self):
        self.manifest["outcomes"]["implement"]["sections"] = ["Shared"]
        job = self.load()
        with self.assertRaisesRegex(ValueError, "implement: .*Verification"):
            job.preview_design("implement", str(self.blueprint))
        self.assertNotIn("design", job.verified)


class OutcomeTests(JobFixture):
    version = 4  # Compatibility with jobs that include a brief approval stage.
    def test_init_and_start_with_missing_orchestrator_foreground(self):
        path = self.project / "new.json"
        args = SimpleNamespace(id="new", orchestrator="lead", project=self.project,
                               plan=self.plan, terminal="t1", watchdog_config=None)
        core = {"core": {"id": "test-core"}}
        lead = {"address": "t1", "state": "live", "cwd": str(self.project), "foreground": None}
        with patch("team_job.discover_core", return_value="test-core"), \
                patch("team_runtime.HC.call", side_effect=[core, lead, core, lead]):
            init(args, path)
            manifest = json.loads(path.read_text())
            self.assertEqual(manifest["slots"]["lead"]["workspace"], str(self.project))
            manifest.update(designer="lead", reviewer="lead")
            manifest["slots"]["coder"] = self.manifest["slots"]["coder"]
            path.write_text(json.dumps(manifest))
            self.assertTrue(Job(path).start()["guides"])

    def test_dispatch_restarts_missing_server_but_respects_manual_pause(self):
        job = self.load()
        self.runtime.server_status.return_value = {"state": "stopped", "ready": False}
        with self.assertRaisesRegex(ValueError, "Team Server"):
            job.dispatch("design", "designer")
        self.runtime.ensure_server.assert_not_called()
        self.runtime.server_status.return_value = {"state": "finished", "ready": False}
        self.runtime.ensure_server.return_value = {"state": "ready", "ready": True}
        job.dispatch("design", "designer")
        self.runtime.ensure_server.assert_called_once_with()

    def test_resume_waits_until_the_server_observes_the_request(self):
        job = self.load()
        self.runtime.ensure_server.return_value = {"state": "starting", "ready": False}
        self.runtime.server_status.side_effect = [
            {"state": "stopped", "ready": False}, {"state": "ready", "ready": True}]
        with patch("team_job.time.sleep"):
            self.assertTrue(job.start_server()["ready"])

    def test_local_design_rejects_empty_and_fenced_sections(self):
        self.manifest["designer"] = "lead"
        job = self.load()
        job.start()
        self.assertEqual(job.item_detail("design")["briefs"]["implement"]["scope"], "src and tests")
        original = self.blueprint.read_text()
        contract = "Cache.evict(key) succeeds for an absent key."
        for content in ("Just implement it.", original.replace(contract, ""),
                        original.replace(contract, "N/A"), original.replace(contract, "Unchanged"),
                        original.replace("### Interfaces", "```md\n### Interfaces\n```")):
            self.blueprint.write_text(content)
            with self.assertRaisesRegex(ValueError, "Interfaces"):
                job.record_blueprint("design", str(self.blueprint), "Checked")
            self.assertNotIn("design", job.verified)
        self.blueprint.write_text(original.replace(contract, "Unchanged: " + contract))
        job.record_blueprint("design", str(self.blueprint), "Checked")
        self.assertIn("design", job.verified)

    def test_delegated_design_checks_each_delivered_slice_before_unlocking_review(self):
        outcomes = self.manifest["outcomes"]
        outcomes["api"] = dict(outcomes["implement"], sections=["API"], action="Wire endpoint")
        self.blueprint.write_text(self.blueprint.read_text() + "## API\n### Implementation\nCall Store.update.\n")
        job = self.load()
        ident = job.dispatch("design", "designer")["message_id"]
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            opened = job.start(ident)
            self.assertIn("Wire endpoint", opened["assignment"])
            self.assertIn('"sections": ["API"]', opened["assignment"])
            job.report(ident, "Ready")
        with self.assertRaisesRegex(ValueError, "api: .*Verification"):
            job.resolve(ident, "verified", "Checked", str(self.blueprint), False, False)
        self.assertNotIn("design", self.load().verified)
        self.blueprint.write_text(self.blueprint.read_text() + "### Verification\nGET returns updated value.\n")
        job.resolve(ident, "verified", "Checked", str(self.blueprint), False, False)
        self.assertIn("api.approve", job.status()["local"])

    def test_scaffold_and_local_review(self):
        self.plan.write_text("# Cache requirements\n")
        job = self.load()
        self.assertEqual(len(job.scaffold()["added"]), 5)
        self.assertEqual(job.scaffold()["added"], [])
        self.assertTrue(self.plan.read_text().startswith("# Cache requirements"))
        self.verify(job, "design", "designer", str(self.blueprint))
        self.assertEqual(job.status()["local"], ["implement.approve"])
        self.assertEqual(job.item_detail("implement.approve")["brief"]["action"], "Implement")
        with self.assertRaisesRegex(ValueError, "unverified dependencies"):
            job.dispatch("implement", "coder")
        job.record_local("implement.approve", "implement", "Brief accepted", "reviewer")
        self.verify(job, "implement", "coder", "abc")
        with self.assertRaisesRegex(ValueError, "Unverified dependencies"):
            job.record_local("implement.integrate", "def", "Premature", "reviewer")
        self.assertEqual(job.compact(job.status())["outcomes"]["implement"], ["review", "ready"])
        with self.assertRaisesRegex(ValueError, "candidate revision"):
            job.record_local("implement.review", "stale", "Wrong revision", "reviewer")
        self.assertNotIn("implement.review", job.verified)
        job.record_local("implement.review", "abc", "Approved abc", "reviewer")
        # Older ledgers could record a review of an unrelated revision.
        with patch.dict(job.verified["implement.review"], artifact="stale"):
            with self.assertRaisesRegex(ValueError, "candidate revision"):
                job.record_local("implement.integrate", "def", "Stale approval", "reviewer")
        with self.assertRaisesRegex(ValueError, "Verify all"):
            job.decide("complete", "Premature")
        job.record_local("implement.integrate", "def", "Integrated abc, smoke test passed", "reviewer")
        self.assertEqual(job.compact(job.status())["progress"], "1/1")
        self.assertEqual(len(job.sync_checklist()["updated"]), 5)
        job.decide("complete", "Requirements checked")

    def test_shared_design_group_and_downstream_dependency(self):
        outcomes = self.manifest["outcomes"]
        outcomes["implement"]["integration_group"] = "batch"
        outcomes["api"] = dict(outcomes["implement"], action="API")
        outcomes["docs"] = dict(outcomes["api"], integration_group="docs", depends_on=["api", "implement"])
        job = self.load()
        self.assertEqual(job.spec.items["batch.integrate"].depends_on, ("api.review", "implement.review"))
        self.assertEqual(job.spec.items["docs"].depends_on.count("batch.integrate"), 1)
        outcomes["api"]["depends_on"] = ["implement"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.load()

    def test_reviewer_and_worker_receive_scoped_snapshot_and_rework(self):
        self.manifest["slots"]["check"] = dict(role="reviewer", workspace=str(self.project), write_scope="target")
        self.manifest["reviewer"] = "check"
        self.manifest["outcomes"]["implement"]["sections"] = ["Storage"]
        self.blueprint.write_text(self.blueprint.read_text() + "TTL\n## API\nHTTP")
        job = self.load()
        job.start()
        job.bind("check", "t4")
        job.mark_context("check", None, "Fresh")
        self.verify(job, "design", "designer", str(self.blueprint))
        self.blueprint.write_text("Changed on disk")
        approval = self.verify(job, "implement.approve", "check", "implement")
        self.assertIn("src and tests", job.assignments[approval]["brief"])
        coding = self.verify(job, "implement", "coder", "first")
        for ident in (approval, coding):
            text = job.assignments[ident]["guides"][1]["text"]
            self.assertIn("TTL", text)
            self.assertNotIn("HTTP", text)
        job.mark_context("check", "implement.review", "Same feature")
        review = job.dispatch("implement.review", "check")["message_id"]
        sent = job.assignments[review]["text"]
        self.assertNotIn("Implementation brief:", sent)
        self.assertNotIn("Reading:", sent)
        self.assertIn("Candidate: first", sent)
        self.assertIn("Review the exact candidate", sent)
        self.assertIn("READY\nContext: Review cache invalidation on rollback.\nCandidate: first",
                      job.assignments[review]["brief"])
        job.resolve(review, "retry", "Fix TTL", None, True, False, retry_reason="review")
        job.reopen("implement", "Fix TTL")
        self.assertIn("implement.approve", job.verified)
        self.verify(job, "implement", "coder", "second")
        with self.assertRaisesRegex(ValueError, "candidate revision"):
            self.verify(job, "implement.review", "check", "first")
        pending, = job.active()
        job.resolve(parse_message(pending["text"]).message_id, "verified", "Checked second",
                    "second", False, False)
        job.mark_context("check", "implement.integrate", "Approved revision")
        integration = self.verify(job, "implement.integrate", "check", "merged")
        self.assertIn("second", job.assignments[integration]["brief"])

    def test_retry_and_first_open_require_live_job_but_report_recovery_remains_available(self):
        job = self.load()
        self.runtime.send.side_effect = subprocess.TimeoutExpired("hc send", 10)
        with self.assertRaises(subprocess.TimeoutExpired):
            job.dispatch("design", "designer")
        ident = next(iter(job.assignments))
        self.runtime.server_status.return_value = {"ready": False}
        with self.assertRaisesRegex(ValueError, "Team Server"):
            job.recover_delivery(ident, "retry", "Absent")
        # Simulate a pre-existing decision from a job started before the blocking gate.
        write_decision(job.spec.config, "blocked", "Need user")
        self.runtime.server_status.return_value = {"ready": True}
        with self.assertRaisesRegex(ValueError, "terminal job decision"):
            job.recover_delivery(ident, "retry", "Absent")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            with self.assertRaisesRegex(ValueError, "terminal job decision"):
                job.start(ident)
        self.assertEqual(self.runtime.send.call_count, 1)
        execute(job, SimpleNamespace(command="watchdog", action="clear-block"))
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t2"}):
            job.start(ident)
            with self.assertRaises(subprocess.TimeoutExpired):
                job.report(ident, "Checkpoint")
        # Simulate a pre-existing decision from a job started before the blocking gate.
        write_decision(job.spec.config, "blocked", "Need user")
        self.runtime.send.side_effect = None
        job.recover_delivery(ident + ".report", "retry", "Report absent")
        self.assertEqual(self.runtime.send.call_count, 3)

    def test_context_switch_and_dependency_delta(self):
        self.manifest["outcomes"]["other"] = dict(self.manifest["outcomes"]["implement"])
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        for item in ("implement", "other"):
            result = job.record_local(item + ".approve", item, "Brief accepted", "reviewer")
            self.assertEqual(result["unlocked"], [item])
        self.verify(job, "implement", "coder", "abc")
        status = job.compact(job.status())
        self.assertEqual(status["check_context"], {"other": "coder"})
        self.assertNotIn("verified", status)
        job.mark_context("coder", "other", "Ready for other item")
        self.assertEqual(job.status()["ready"], {"other": ["coder"]})

    def test_ownership_cannot_change_during_implementation(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        job.record_local("implement.approve", "implement", "Brief accepted", "reviewer")
        job.dispatch("implement", "coder")
        self.manifest["slots"]["second"] = dict(self.manifest["slots"]["coder"])
        self.manifest["outcomes"]["implement"]["worker"] = "second"
        with self.assertRaisesRegex(ValueError, "scope of active assignment"):
            self.load().lint()

    def test_invalid_scaffolds_do_not_write_plan(self):
        before = self.plan.read_bytes()
        for change in ({"worker": "lead"}, {"design": "missing"}, {"sections": "Storage"},
                       {"depends_on": ["unknown"]}):
            with self.subTest(change=change):
                original = self.manifest["outcomes"]["implement"]
                self.manifest["outcomes"]["implement"] = dict(original, **change)
                with self.assertRaises(ValueError):
                    self.load().scaffold()
                self.manifest["outcomes"]["implement"] = original
        self.assertEqual(self.plan.read_bytes(), before)

    def test_design_change_can_preserve_unaffected_approval(self):
        self.manifest["outcomes"]["api"] = dict(self.manifest["outcomes"]["implement"])
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        for name in ("implement", "api"):
            job.record_local(name + ".approve", name, "Brief accepted", "reviewer")
        original = job.verified["api.approve"]
        job.reopen("implement.approve", "Designer and reviewer agreed only storage needs revision")
        self.manifest["items"]["storage-design"] = dict(self.manifest["items"]["design"])
        self.manifest["outcomes"]["implement"]["design"] = "storage-design"
        job = self.load()
        job.scaffold()
        job.lint()
        self.assertEqual(job.verified["api.approve"], original)
        self.assertEqual(job.status()["ready"], {"api": ["coder"]})
        self.assertNotIn("implement.approve", job.status()["local"])
        job.mark_context("designer", "storage-design", "Designer revising storage")
        self.verify(job, "storage-design", "designer", str(self.blueprint))
        self.assertEqual(job.status()["local"], ["implement.approve"])
