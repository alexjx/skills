"""Exercise lead-owned jobs through the same CLI routes as interactive sessions."""
import json
import os
from unittest.mock import patch

from test_job import JobFixture
from team_job import execute, parser
from team_queue import stage_action


class ContractTests(JobFixture):
    version = 6

    def run_job(self, job, *args):
        return execute(job, parser().parse_args(["--job-file", str(self.path), *args]))

    def assessment(self, job, name="architecture", **changes):
        packet = self.run_job(job, "design", "inspect", name)
        review = dict(reviewer=f"fresh-{name}-{packet['revision']}", revision=packet["revision"], verdict="approve",
                      findings="Store commits before the cache is evicted. Read-back tests cover both writes.")
        review.update(changes)
        path = self.project / f"{name}-assessment.json"
        path.write_text(json.dumps(review))
        return path

    def approve(self, job, name="architecture", path=None):
        return self.run_job(job, "design", "approve", name, "--assessment", str(path or self.assessment(job, name)),
                            "--evidence", "Checked read-after-write against the agreed contract.")

    def test_approval_through_delivery_and_rework(self):
        job = self.load()
        self.assertEqual(job.spec.version, 6)
        self.assertEqual(job.spec.designer, job.spec.orchestrator)
        self.assertEqual(job.spec.reviewer, job.spec.orchestrator)
        self.assertEqual(job.status()["local"], ["architecture"])
        with self.assertRaisesRegex(ValueError, "architecture"):
            job.record_blueprint("design", str(self.blueprint), "Reviewed")
        with self.assertRaisesRegex(ValueError, "design approve"):
            job.record_local("architecture", "abc", "Skipped assessment", "reviewer")
        result = self.approve(job)
        self.assertEqual(result["unlocked"], ["design"])
        job = self.load()
        self.assertTrue(job.item_detail("architecture")["verified"]["assessment"]["reviewer"].startswith("fresh-"))
        job.record_blueprint("design", str(self.blueprint), "Reviewed")
        ident = job.dispatch("implement", "coder")["message_id"]
        self.assertIn("cache-42", job.assignments[ident]["text"])
        with patch.dict(os.environ, HC_TERMINAL_ID="t3"):
            job.ack(ident)
            job.report(ident, "READY\nContext: Cache reads\nCandidate: abc\nChecks: update-read passed")
        self.assertEqual(job.review_ready(ident)["local"], "implement.review")
        job.record_local("implement.review", "abc", "Read-back passed", "reviewer")
        job.record_local("implement.integrate", "def", "Integrated abc, checks passed", "reviewer")
        job.reopen("implement", "More checks needed")
        self.assertEqual(set(job.verified), {"architecture", "design"})

    def test_stale_incomplete_or_self_assessment_cannot_approve(self):
        job = self.load()
        stale = self.assessment(job)
        self.contract.write_text("New contract")
        with self.assertRaisesRegex(ValueError, "revision"):
            self.approve(job, path=stale)
        for change in (dict(reviewer="lead"), dict(reviewer="t1"), dict(findings=" "), dict(verdict="changes")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.approve(job, path=self.assessment(job, **change))
        self.assertNotIn("architecture", self.load().verified)

    def test_upstream_revision_suspends_consumers_and_preserves_unrelated_work(self):
        for name in ("client", "unrelated"):
            path = self.project / f"{name}.md"
            path.write_text(f"Contract for {name}")
            self.manifest["contracts"][name] = dict(artifact=str(path), baseline="abc",
                                                    depends_on=["architecture"] if name == "client" else [])
            self.manifest["items"][name + "-design"] = dict(self.manifest["items"]["design"], depends_on=[name])
            self.manifest["outcomes"][name + "-work"] = dict(self.manifest["outcomes"]["implement"],
                design=name + "-design", tickets=[name], depends_on=["implement"] if name == "client" else [])
        job = self.load()
        self.approve(job)
        job.record_blueprint("design", str(self.blueprint), "Verified")
        for name in ("client", "unrelated"):
            self.approve(job, name)
            job.record_blueprint(name + "-design", str(self.blueprint), "Verified")
        old = self.assessment(job, "client", reviewer="other-session")
        job.revise_design("architecture", "Scope changed")
        self.assertIn("suspended", job.eligibility("implement", "coder"))
        self.assertIsNone(job.eligibility("unrelated-work", "coder"))
        job.reopen("architecture", "Update contracts")
        self.assertEqual(set(job.verified), {"unrelated", "unrelated-design"})
        self.contract.write_text("Changed behavior")
        self.approve(job)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.approve(job, "client", old)

    def test_review_precedes_preparing_next_batch(self):
        self.manifest["items"]["later"] = dict(self.manifest["items"]["design"])
        job = self.load()
        self.assertIn("architecture", job.queue({})[0]["reason"])
        self.approve(job)
        job.record_blueprint("design", str(self.blueprint), "Verified")
        ident = job.dispatch("implement", "coder")["message_id"]
        self.assertNotIn("local", job.next_actions(job.status()))
        self.assertEqual(stage_action(job, {}), "")
        with patch.dict(os.environ, HC_TERMINAL_ID="t3"):
            job.ack(ident)
            job.report(ident, "READY\nContext: Cache reads\nCandidate: abc\nChecks: update-read passed")
        job.review_ready(ident)
        self.assertEqual(job.next_actions(job.status())["local"], "implement.review")
        self.assertIn("implement.review", stage_action(job, {}))
        job.record_local("implement.review", "abc", "Read-back passed", "reviewer")
        self.assertEqual(job.next_actions(job.status())["local"], "implement.integrate")
        job.record_local("implement.integrate", "def", "Integrated", "reviewer")
        self.assertEqual(job.next_actions(job.status())["local"], "later")

    def test_suspended_contract_covers_new_designs(self):
        job = self.load()
        self.approve(job)
        job.revise_design("architecture", "Invalidation changed")
        self.manifest["items"]["next"] = dict(self.manifest["items"]["design"])
        self.manifest["outcomes"]["extra"] = dict(self.manifest["outcomes"]["implement"],
                                                   design="next", tickets=["cache-43"])
        job = self.load()
        job.scaffold()
        self.assertNotIn("next", job.status()["local"])
        with self.assertRaisesRegex(ValueError, "suspended"):
            job.record_blueprint("next", str(self.blueprint), "Must not use stale approval")
        self.assertIn("extra", job.reopen("architecture", "Reconcile")["reopened"])

    def test_review_session_must_be_new_and_outside_the_roster(self):
        job = self.load()
        session = "review-session"
        self.approve(job, path=self.assessment(job, reviewer=session))
        job.reopen("architecture", "New requirements")
        self.contract.write_text("Changed behavior")
        self.manifest["slots"]["reserve"] = self.manifest["slots"]["coder"]
        job = self.load()
        for reviewer in (session, "reserve"):
            with self.assertRaisesRegex(ValueError, "fresh"):
                self.approve(job, path=self.assessment(job, reviewer=reviewer))

    def test_ticket_references_do_not_replace_required_context(self):
        outcome = self.manifest["outcomes"]["implement"]
        for value in ("", None):
            outcome["context"] = value
            with self.assertRaisesRegex(ValueError, "context"):
                self.load()
        outcome.update(context="Cache", tickets=[])
        with self.assertRaisesRegex(ValueError, "ticket"):
            self.load()

    def test_cannot_omit_review_or_assign_permanent_reviewer(self):
        self.manifest["items"]["design"]["depends_on"] = []
        with self.assertRaisesRegex(ValueError, "contract"):
            self.load()
        self.manifest["items"]["design"]["depends_on"] = ["architecture"]
        self.manifest["reviewer"] = "coder"
        with self.assertRaisesRegex(ValueError, "reviewer"):
            self.load()
