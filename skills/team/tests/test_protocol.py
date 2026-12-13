"""Isolated tests for job handoff and outcome messages."""
from pathlib import Path
import shlex
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import team_protocol as protocol
from team_job import ASSIGNMENT_KINDS


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.leader = protocol.Endpoint("lead", "t9", "orchestrator")
        self.worker = protocol.Endpoint("review-1", "t1b", "reviewer")
        self.job = Path("/project with spaces/.agents/job's file.json")
        self.assignment_args = dict(
            job_id="job-42", item_id="review", message_id="job-42.review.1", sender=self.leader,
            recipient=self.worker, job_file=self.job, plan=Path("/project with spaces/plan.md"),
            core_id="local-core", project=Path("/project with spaces"),
            workspace=Path("/project with spaces/review"), context="Base 8ad123", action="Review the diff",
            done_when="Report the decision and findings", skills=[Path("/skills/tdd/SKILL.md")],
            dependencies={"candidate": "Head b01bc1; unit tests pass"},
        )

    def assignment(self, **changes):
        return protocol.render_assignment("REVIEW_REQUEST", **(self.assignment_args | changes))

    def test_assignment_round_trip_and_report_command(self):
        text = self.assignment(follows="job-42.coder.1.report")
        message = protocol.parse_message(text)
        self.assertEqual(message.kind, "REVIEW_REQUEST")
        self.assertEqual(message.job_item, "job-42/review")
        self.assertEqual(message.message_id, "job-42.review.1")
        self.assertEqual(message.sender, self.leader)
        self.assertEqual(message.recipient, self.worker)
        self.assertEqual(message.in_response_to, "job-42.coder.1.report")
        self.assertEqual(message.render(), text)
        command = shlex.split(message.body.splitlines()[-1])
        self.assertEqual(command, ["uv", "run", "--no-project", str(protocol.JOB_SCRIPT), "--job-file",
                                   str(self.job), "report", "--assignment", message.message_id,
                                   "--outcome-file", str(self.job.parent / "job-42.review.1.outcome.md")])
        self.assertIn("candidate: Head b01bc1; unit tests pass", message.body)

    def test_assignment_reads_one_role_guide_and_requested_skills(self):
        expected_guides = {
            "coder": "roles/worker.md",
            "reviewer": "roles/reviewer.md",
            "planner": "../SKILL.md",
            "designer": "roles/designer.md",
            "integrator": "roles/reviewer.md",
        }
        extra_skill = Path("/skills/tdd/SKILL.md")
        for role, kind in ASSIGNMENT_KINDS.items():
            with self.subTest(role=role):
                role_guide = (protocol.REFERENCES / expected_guides[role]).resolve()
                args = self.assignment_args | {
                    "recipient": protocol.Endpoint("worker-1", "t1b", role),
                    "skills": [extra_skill, role_guide, extra_skill],
                }
                message = protocol.parse_message(protocol.render_assignment(kind, **args))
                reading = message.body.split("Snapshots supplied by job start:\n", 1)[1].split("\n\n", 1)[0]
                self.assertEqual(reading.splitlines(), [f"- {role_guide}", f"- {extra_skill}"])
                self.assertTrue(role_guide.is_file())

    def test_scoped_blueprint_preserves_shared_and_selected_subtrees(self):
        preamble = "Pinned baseline\n"
        shared = "## Shared\nContracts\n### API\nPayload\n"
        worker = "## Cache ##\n### Wiring\nUpdate paths\n### Tests\nRun checks\n"
        guide = {"path": "/snapshot.md", "text": preamble + shared + "## Other\nSkip\n" + worker + "# Appendix\n"}
        self.assertEqual(protocol.scoped_blueprint(guide, ["Cache", "Wiring"]),
                         {"path": guide["path"], "text": preamble + shared + worker})
        self.assertEqual(protocol.scoped_blueprint(guide, []), guide)
        self.assertIn("Skip", guide["text"])

    def test_scoped_blueprint_ignores_fenced_headings(self):
        for marker in ("````", "~~~~"):
            with self.subTest(marker=marker):
                sample = f"## Cache\n{marker}md\n## Other\n{marker[:3]}\n## Cache\n{marker}\n"
                guide = {"path": "/snapshot.md", "text": sample + "## Other\nSkip\n"}
                self.assertEqual(protocol.scoped_blueprint(guide, ["Cache"])["text"], sample)

    def test_scoped_blueprint_rejects_unknown_or_ambiguous_heading(self):
        guide = {"path": "/snapshot.md", "text": "# Cache\n## Cache\n"}
        with self.assertRaisesRegex(ValueError, "Missing.*Other"):
            protocol.scoped_blueprint(guide, ["Other"])
        with self.assertRaisesRegex(ValueError, "Ambiguous.*Cache"):
            protocol.scoped_blueprint(guide, ["Cache"])

    def test_report_swaps_route_and_links_to_the_assignment(self):
        result = "Approved head b01bc1.\n\nChecks passed.\n\n## Skills read\n\n- hc --skill"
        message = protocol.parse_message(protocol.render_report(self.assignment(follows="older.1"), result))
        self.assertEqual(message.kind, "WORKER_OUTCOME")
        self.assertEqual(message.job_item, "job-42/review")
        self.assertEqual(message.message_id, "job-42.review.1.report")
        self.assertEqual(message.in_response_to, "job-42.review.1")
        self.assertEqual(message.sender, self.worker)
        self.assertEqual(message.recipient, self.leader)
        self.assertEqual(message.body, result)

    def test_report_accepts_old_header_without_coupling_to_assignment_body(self):
        assignment = ("Type: IMPLEMENTATION_TASK\r\nSubject: First change\r\nJob/item: demo/first\r\n"
                      "Message ID: work.1\r\nFrom: lead | t9 | orchestrator\r\n"
                      "To: writer | t2 | coder\r\n\r\nImplement the first change.")
        outcome = "BLOCKED: Required skill inaccessible.\n\n**Skills read:** none"
        report = protocol.parse_message(protocol.render_report(assignment, outcome))
        self.assertEqual(report.body, outcome)
        self.assertEqual(report.in_response_to, "work.1")
        self.assertEqual(report.message_id, "work.1.report")

    def test_assignment_rejects_injected_fields_and_mismatched_routes(self):
        for changes in [
            {"job_id": "another/job"},
            {"message_id": "hello\nTo: victim"},
            {"job_file": Path("job.json")},
            {"core_id": "local\nAction: Other"},
            {"sender": self.worker, "recipient": self.leader},
            {"recipient": protocol.Endpoint("different", "t9", "coder")},
            {"action": "  "},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.assignment(**changes)
        with self.assertRaisesRegex(ValueError, "terminal"):
            protocol.Endpoint("review-1", "remote/t1", "reviewer")

    def test_parser_rejects_missing_duplicate_and_malformed_route_headers(self):
        assignment = self.assignment()
        for invalid in [
            assignment.replace("Type: REVIEW_REQUEST\n", ""),
            assignment.replace("Type: REVIEW_REQUEST\n", "Type: REVIEW_REQUEST\nType: OTHER\n"),
            assignment.replace(str(self.worker), "remote worker"),
            assignment.split("\n\n", 1)[0],
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                protocol.parse_message(invalid)

    def test_report_requires_outcome_and_skills_read(self):
        assignment = self.assignment()
        for outcome in ["", "All checks pass", "Done.\n\nSkills read:"]:
            with self.subTest(outcome=outcome), self.assertRaises(ValueError):
                protocol.render_report(assignment, outcome)
        report = protocol.render_report(assignment, "All checks pass.\nSkills read: hc --skill")
        with self.assertRaisesRegex(ValueError, "orchestrator assignment"):
            protocol.render_report(report, "Acknowledged.\nSkills read: hc --skill")

    def test_assignment_states_legacy_scope(self):
        self.assertIn("Project prefix: exact working directory match", self.assignment(project=None))


if __name__ == "__main__":
    unittest.main()
