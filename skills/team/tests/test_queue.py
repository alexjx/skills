"""Exercise the implementation queue through its CLI and real on-disk job state."""
import json
import os
from unittest.mock import patch

from test_job import AgentObservation, Job, JobFixture, execute, state_path
from team_job import parser


class QueueTests(JobFixture):
    def setUp(self):
        super().setUp()
        self.cli = parser()
        self.job = self.load()
        self.brief = self.project / "brief.json"
        self.task = {
            "design": "design", "sections": ["Storage"], "write_scope": ["src", "tests"],
            "context": "Storage", "action": "Evict storage", "done_when": "Tests pass",
        }

    def command(self, *argv):
        args = self.cli.parse_args(["--job-file", str(self.path), "queue", *argv])
        return execute(self.job, args)

    def add(self, name, **changes):
        self.brief.write_text(json.dumps(dict(self.task, id=name, **changes)))
        return self.command("add", "--file", str(self.brief))

    def setup_design(self):
        self.verify(self.job, "design", "designer", str(self.blueprint))

    def approve(self, *names):
        for name in names:
            self.job.record_local(f"{name}.approve", name, "Reviewed", "reviewer")

    def test_prepared_queue_has_no_owner_until_dispatch_and_uses_current_capacity(self):
        self.assertIn("blueprint", self.command("list")["queue"][0]["reason"])
        self.setup_design()
        self.add("storage")
        self.assertIn("brief approval", self.command("list")["queue"][1]["reason"])
        self.approve("storage")
        rows = self.job.queue({})
        self.assertEqual([r["item"] for r in rows], ["storage", "implement"])
        self.assertEqual(rows[0]["state"], "ready")
        self.assertIsNone(rows[0]["worker"])
        self.assertEqual(rows[0]["eligible"], [])
        self.assertEqual(self.job.queue({"t3": AgentObservation("working")})[0]["eligible"], [])
        self.assertEqual(self.command("list")["queue"][0]["eligible"], ["coder"])
        ident = self.job.dispatch("storage", "coder")["message_id"]
        self.assertEqual(self.command("list")["queue"][0]["state"], "working")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            self.job.start(ident)
            self.job.report(ident, "Verified locally")
        row = self.command("list")["queue"][0]
        self.assertEqual((row["state"], row["worker"]), ("reported", "coder"))
        self.job.resolve(ident, "verified", "Inspected", "abc", False, True)
        view = self.command("list")
        self.assertEqual((view["verified"], view["total"]), (1, 2))
        self.assertIn("storage.review", view["queue"][-1]["reason"])
        self.job.record_local("storage.review", "abc", "Approved", "reviewer")
        self.assertIn("storage.integrate", self.command("list")["queue"][-1]["reason"])
        self.job.record_local("storage.integrate", "def", "Integrated", "reviewer")
        self.assertEqual(self.command("list")["queue"][-1]["reason"], "Integrated")

    def test_queue_check_distinguishes_empty_waiting_review_and_finished(self):
        self.setup_design()
        self.approve("implement")
        self.verify(self.job, "implement", "coder", "abc")
        with self.assertRaisesRegex(ValueError, "1 unfinished.*implement"):
            self.command("check")
        self.job.record_local("implement.review", "abc", "Approved", "reviewer")
        self.assertEqual(self.command("list")["remaining"], 1)
        self.job.record_local("implement.integrate", "def", "Integrated", "reviewer")
        self.assertEqual(self.command("check")["state"], "finished")
        self.add("backlog")
        listed = self.command("list")
        self.assertEqual((listed["state"], listed["total"], listed["remaining"]), ("unfinished", 2, 1))
        self.assertEqual(listed["queue"][0]["state"], "waiting")
        self.assertEqual(self.job.compact(self.job.status())["queue"]["first_unfinished"], "backlog")
        with self.assertRaisesRegex(ValueError, "backlog"):
            self.command("check")
        with self.assertRaisesRegex(ValueError, "backlog"):
            self.job.decide("complete", "Initial work finished")
        self.command("remove", "backlog", "--reason", "User withdrew")
        self.assertEqual(self.command("check")["state"], "finished")
        self.job.reopen("implement.review", "Review again")
        with self.assertRaisesRegex(ValueError, "1 unfinished"):
            self.command("check")

    def test_empty_queue_is_not_finished(self):
        self.setup_design()
        self.command("remove", "implement", "--reason", "User withdrew")
        self.assertEqual(self.command("list")["state"], "empty")
        self.assertEqual(self.job.compact(self.job.status())["progress"], "0/0")
        with self.assertRaisesRegex(ValueError, "empty"):
            self.command("check")

    def test_priority_changes_preserve_dependencies_and_order_on_reload(self):
        self.setup_design()
        self.add("a")
        self.add("b")
        self.add("c", depends_on=["a"])
        self.approve("implement", "a", "b", "c")
        self.command("move", "b", "--before", "implement")
        self.command("move", "c", "--before", "a")
        self.job = Job(self.path, runtime=self.runtime)
        rows = self.command("list")["queue"]
        self.assertEqual([row["item"] for row in rows], ["b", "implement", "a", "c"])
        self.assertEqual(rows[-1]["state"], "waiting")
        self.assertIn("a.integrate", rows[-1]["reason"])
        with self.assertRaisesRegex(ValueError, "dependent"):
            self.command("remove", "a", "--reason", "no longer needed")
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.command("move", "a", "--before", "a")

    def test_validate_before_writing_and_withdraw_without_losing_evidence(self):
        with self.assertRaisesRegex(ValueError, "Verify blueprint"):
            self.add("new")
        self.setup_design()
        paths = self.path, self.plan, state_path(self.path)
        original = [p.read_bytes() for p in paths]
        for attrs in ({"worker": "coder"}, {"depends_on": ["missing"]}, {"sections": ["missing"]},
                      {"depends_on": ["new"]}, {"write_scope": []}):
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                self.add("new", **attrs)
            self.assertEqual([p.read_bytes() for p in paths], original)
        self.add("new")
        self.assertIn("hc:item new.approve", self.plan.read_text())
        self.approve("new")
        self.brief.write_text(json.dumps(dict(self.task, action="Changed brief")))
        with self.assertRaisesRegex(ValueError, "Reopen"):
            self.command("update", "new", "--file", str(self.brief))
        self.job.reopen("new.approve", "Revised scope")
        self.command("update", "new", "--file", str(self.brief))
        self.assertEqual(self.job.spec.items["new"].action, "Changed brief")
        self.approve("new")
        self.command("remove", "new", "--reason", "User withdrew")
        self.job = Job(self.path, runtime=self.runtime)
        self.job.lint()
        self.assertEqual(self.command("list")["withdrawn"], {"new": "User withdrew"})
        self.assertTrue(any(r["item"] == "new.approve" for r in self.job.assignments.values()))
        self.assertNotIn("new", self.job.spec.items)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.add("new")
        self.command("remove", "implement", "--reason", "User withdrew last task")
        self.assertEqual(self.command("list")["total"], 0)
        self.job.lint()

    def test_active_tasks_and_unauthorized_updates_are_protected(self):
        self.setup_design()
        self.approve("implement")
        self.job.dispatch("implement", "coder")
        with self.assertRaisesRegex(ValueError, "active"):
            self.command("remove", "implement", "--reason", "Remove")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "terminal"):
            self.add("unauthorized")
        self.assertEqual(list(self.job.spec.outcomes), ["implement"])

    def test_queue_add_checks_plan_before_publishing_manifest(self):
        self.setup_design()
        self.plan.write_text(self.plan.read_text() + "\n```text\nunfinished")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "fence"):
            self.add("storage")
        self.assertEqual(before, self.path.read_bytes())

    def test_ambiguous_delivery_blocked_and_reopened_work(self):
        self.setup_design()
        self.approve("implement")
        ident = self.job.dispatch("implement", "coder")["message_id"]
        self.job.assignments[ident]["delivery"] = "uncertain"
        row = self.command("list")["queue"][0]
        self.assertIn("Reconcile", row["reason"])
        self.job.resolve(ident, "blocked", "Needs input", None, True, False)
        self.assertEqual(self.command("list")["queue"][0]["state"], "blocked")
        with self.assertRaisesRegex(ValueError, "blocked"):
            self.command("remove", "implement", "--reason", "Removed")
        self.job.reopen("implement", "New input")
        self.assertEqual(self.command("list")["queue"][0]["state"], "ready")

    def test_shared_integration_and_withdrawal_preserve_live_stage_links(self):
        self.setup_design()
        self.add("a", integration_group="pair")
        self.add("b", integration_group="pair")
        self.brief.write_text(json.dumps(dict(self.task, integration_group="new")))
        with self.assertRaisesRegex(ValueError, "integration group"):
            self.command("update", "a", "--file", str(self.brief))
        self.command("remove", "a", "--reason", "Out of scope")
        self.assertIn("pair.integrate", self.job.spec.items)
        self.assertIn("pair.integrate", self.job.plan_checklist()[2])
        self.assertNotIn("a.approve", self.job.plan_checklist()[2])
        self.assertIn("a.approve", self.plan.read_text())
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.add("a.approve")
        self.command("remove", "b", "--reason", "Remove remainder")
        self.assertNotIn("pair.integrate", self.job.plan_checklist()[2])

    def test_revision_suspends_queue_mutation_and_readiness(self):
        self.setup_design()
        self.approve("implement")
        self.job.state["revisions"] = {"design": {"reason": "Scope change", "affected": ["design", "implement"]}}
        row = self.command("list")["queue"][0]
        self.assertEqual(row["state"], "suspended")
        self.assertEqual(row["eligible"], [])
        with self.assertRaisesRegex(ValueError, "suspended"):
            self.command("remove", "implement", "--reason", "Changed")
        with self.assertRaisesRegex(ValueError, "Verify blueprint"):
            self.add("another")
