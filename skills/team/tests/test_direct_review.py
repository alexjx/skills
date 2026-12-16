"""Exercise the current design → implementation → review → integration graph."""
import os
from unittest.mock import patch

from test_job import AgentObservation, JobFixture
from team_job import execute, parser
from team_protocol import validate_coder_reply


class DirectReviewTests(JobFixture):
    def prepare(self, delegated=False):
        if delegated:
            self.manifest["reviewer"] = "check"
            self.runtime.members.return_value["t4"] = AgentObservation("idle")
            self.manifest["slots"]["check"] = dict(role="reviewer", workspace=str(self.project), write_scope="target")
        job = self.load()
        self.assertEqual(job.spec.version, 5)
        self.assertEqual(set(job.spec.items), {"design", "implement", "implement.review", "implement.integrate"})
        job.start()
        job.scaffold()
        if delegated:
            job.bind("check", "t4")
            job.mark_context("check", None, "Fresh")
        self.verify(job, "design", "designer", str(self.blueprint))
        self.assertEqual(job.status()["ready"], {"implement": ["coder"]})
        self.assertEqual(job.status()["local"], [])
        self.assertEqual(job.queue({})[0]["state"], "ready")
        return job

    def submit(self, job, revision="abc"):
        ident = job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            job.ack(ident)
            job.report(ident, f"READY\nContext: Kept existing defaults.\nCandidate: {revision}\nChecks: update-read passed")
        return ident

    def test_direct_review_and_corrections_retain_the_candidate_and_all_findings(self):
        job = self.prepare(delegated=True)
        ident = self.submit(job)
        args = parser().parse_args(["--job-file", str(self.path), "review", ident])
        routed = execute(job, args)
        review = routed["message_id"]
        text = job.assignments[review]["text"]
        self.assertIn("Kept existing defaults.", text)
        self.assertIn("Candidate: abc", text)
        self.assertIn("unplanned edge cases", text)
        self.assertNotIn("implement.integrate", job.status()["ready"])
        findings = "Update returns stale value. Evict after commit in Store.update and rerun TestUpdateRead."
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t4"}):
            job.ack(review)
            job.report(review, findings)
        job.resolve(review, "retry", "Read-back failed", None, False, False, retry_reason="review")
        job.reopen("implement", "Correct the planned update path")
        job = self.load()
        second = self.submit(job, "def")
        self.assertIn(findings, job.assignments[second]["text"])
        self.assertIn("Required fixes for abc", job.assignments[second]["text"])
        self.assertEqual(job.review_ready(second)["reviewer"], "check")
        self.assertEqual(len(job.active()), 1)

    def test_local_review_is_required_even_with_a_passing_worker_report(self):
        job = self.prepare()
        ident = self.submit(job)
        with self.assertRaisesRegex(ValueError, "exact READY"):
            job.resolve(ident, "verified", "Incorrect revision", "def", False, False)
        self.assertEqual(job.review_ready(ident)["local"], "implement.review")
        with self.assertRaisesRegex(ValueError, "Unverified dependencies"):
            job.record_local("implement.integrate", "abc", "Skipped review", "reviewer")
        job.record_local("implement.review", "abc", "Main path passed. For user discussion: empty input.", "reviewer")
        self.assertEqual(job.status()["local"], ["implement.integrate"])
        self.assertEqual(job.state.get("review_reopens", 0), 0)

    def test_pending_review_waits_for_eligible_reviewer_without_redispatching_coder(self):
        job = self.prepare(delegated=True)
        job.release("check")
        ident = self.submit(job)
        job.set_queue_running(False)
        with self.assertRaisesRegex(ValueError, "Queue is stopped"):
            job.review_ready(ident)
        self.assertNotIn("implement", job.verified)
        job.set_queue_running(True)
        self.assertIn("pending", job.review_ready(ident))
        self.assertEqual(job.queue({})[0]["reason"], "Awaiting implement.review")
        job.bind("check", "t4")
        job.mark_context("check", None, "Fresh")
        self.assertEqual(job.status()["ready"], {"implement.review": ["check"]})

    def test_busy_reviewer_keeps_the_completed_candidate_queued(self):
        job = self.prepare(delegated=True)
        ident = self.submit(job)
        self.runtime.members.return_value["t4"] = AgentObservation("working")
        self.assertIn("pending", job.review_ready(ident))
        self.assertEqual(job.verified["implement"]["artifact"], "abc")
        self.assertFalse(job.active())
        self.assertNotIn("implement.review", job.verified)

    def test_retry_preserves_scope_without_preliminary_approval(self):
        job = self.prepare()
        ident = job.dispatch("implement", "coder")["message_id"]
        job.resolve(ident, "retry", "Session lost", None, True, False, retry_reason="runtime")
        self.manifest["outcomes"]["implement"]["done_when"] = "Just one file"
        with self.assertRaisesRegex(ValueError, "Reopen implement"):
            self.load().dispatch("implement", "coder")

    def test_design_is_not_a_missing_resource(self):
        blocked = ("BLOCKED\nReason: Need a choice\nMissing: design\nPrerequisite: Pick a default\n"
                   "Provider: Designer\nPrevented: Choose default\n"
                   "Evidence: Two choices\nCheckpoint: abc")
        with self.assertRaisesRegex(ValueError, "Resolve implementation choices locally"):
            validate_coder_reply(blocked)
        legacy = blocked.replace("Provider: Designer\nPrevented: Choose default\n", "")
        validate_coder_reply(legacy.replace("Missing: design", "Question: Can you restore access?"), version=5)
