"""Check job-level accounting independently of the live terminal clients."""
from unittest.mock import patch

from test_job import JobFixture
from team_job import execute, parser
from team_efficiency import efficiency, record_usage


class EfficiencyTests(JobFixture):
    def test_cli_uses_reported_and_reopened_work_on_disk(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        self.verify(job, "implement", "coder", "abc")
        job.reopen("implement", "Rollback leaves a stale entry", review_finding=True)

        def command(*args):
            return execute(self.load(), parser().parse_args(["--job-file", str(self.path), *args]))

        command("usage", "lead", "--tokens", "1024", "--source", "Session log")
        report = command("efficiency")
        self.assertEqual(report["tokens"]["leader"], 1024)
        self.assertEqual(report["tokens"]["missing_slots"], ["coder", "designer"])
        self.assertEqual(report["accepted_outcomes"], 0)
        self.assertEqual(report["handoffs"], 2)
        self.assertEqual(report["review_findings"], 1)
        self.assertEqual(report["reopened_outcomes"], {"implement": 1})
        self.assertGreater(report["guides"]["characters"], 0)
        self.assertEqual(report["guides"]["repeated_characters"], 0)
        self.assertGreaterEqual(report["wall_clock_ms"], 0)

    def test_grouped_integration_counts_each_outcome_and_every_report_once(self):
        self.manifest["outcomes"]["other"] = dict(self.manifest["outcomes"]["implement"],
                                                   integration_group="implement")
        job = self.load()
        job.state.update(created_at=500, completed_at=4500, review_reopens=1,
                         reopen_counts={"implement": 2, "design": 1})
        job.assignments.update({
            "a": dict(item="implement", worker="coder", dispatched_at=600, report={}, reported_at=800,
                      guide_chars=100, repeated_guide_chars=0,
                      resolution={"decision": "retry", "retry_reason": "review"}),
            "b": dict(item="design", worker="designer", dispatched_at=900, report={}, reported_at=1000,
                      guide_chars=60, repeated_guide_chars=0, resolution={"decision": "verified"}),
            "c": dict(item="implement", worker="coder", dispatched_at=1050, delivery="rejected"),
            "d": dict(item="implement", worker="replacement", dispatched_at=1200, report={}, reported_at=1800,
                      guide_chars=70, repeated_guide_chars=30, resolution={"decision": "verified"}),
            "e": dict(item="implement.review", worker="lead", resolved_at=1900),
        })
        job.verified["implement.review"] = {"assignment": "e"}
        self.assertIsNone(efficiency(job)["handoffs_per_accepted_outcome"])
        job.verified["implement.integrate"] = {"assignment": "f"}
        result = efficiency(job)
        self.assertEqual(result["accepted_outcomes"], 2)
        self.assertEqual(result["handoffs"], 3)
        self.assertEqual(result["handoffs_per_accepted_outcome"], 1.5)
        self.assertEqual(result["retry_reasons"], {"review": 1})
        self.assertEqual(result["review_findings"], 2)
        self.assertEqual(result["reopened_outcomes"], {"implement": 2})
        self.assertEqual(result["guides"], {"characters": 230, "repeated_characters": 30,
                                             "unmeasured_assignments": 0})
        self.assertEqual(result["redispatch"], {"intervals": 1, "wait_ms": 400, "unmeasured_intervals": 0})
        self.assertEqual(result["wall_clock_ms"], 4000)

    def test_usage_is_cumulative_persistent_and_requires_coverage(self):
        job = self.load()
        job.assignments["a"] = dict(item="implement", worker="retired", dispatched_at=1200)
        job.verified["implement.integrate"] = {"assignment": "f"}
        self.assertIsNone(efficiency(job)["tokens"]["total"])
        record_usage(job, "lead", 100, "Codex job totals")
        record_usage(job, "lead", 100, "Codex job totals")
        partial = efficiency(self.load())["tokens"]
        self.assertEqual(partial["missing_slots"], ["retired"])
        self.assertEqual(partial["leader"], 100)
        self.assertIsNone(partial["workers"])
        self.assertIsNone(partial["per_accepted_outcome"])
        record_usage(job, "retired", 200, "Pi session")
        record_usage(job, "retired", 500, "Both Pi sessions")
        full = efficiency(self.load())["tokens"]
        self.assertEqual(full["workers"], 500)
        self.assertEqual(full["total"], 600)
        self.assertEqual(full["per_accepted_outcome"], 600)
        self.assertEqual(full["by_slot"]["retired"]["source"], "Both Pi sessions")
        job.assignments["a"]["reported_at"] = full["by_slot"]["retired"]["recorded_at"] + 1000
        stale = efficiency(job)["tokens"]
        self.assertEqual(stale["stale_slots"], ["lead", "retired"])
        self.assertIsNone(stale["total"])

    def test_usage_validates_slot_source_total_and_authority(self):
        job = self.load()
        record_usage(job, "lead", 10, "Codex")
        for args in (("wrong", 20, "Pi"), ("lead", 20, " "), ("lead", 9, "Codex"),
                     ("coder", -1, "Pi"), ("coder", True, "Pi")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                record_usage(job, *args)
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t3"}), self.assertRaisesRegex(ValueError, "terminal"):
            record_usage(job, "coder", 10, "Pi")
        self.assertEqual(efficiency(self.load())["tokens"]["by_slot"]["lead"]["tokens"], 10)

    def test_legacy_job_does_not_invent_missing_timing_or_reasons(self):
        job = self.load()
        job.state.pop("created_at", None)
        job.assignments["a"] = dict(item="implement", worker="coder", report={}, resolution={"decision": "retry"})
        job.assignments["b"] = dict(item="implement", worker="coder", dispatched_at=123)
        result = efficiency(job)
        self.assertIsNone(result["wall_clock_ms"])
        self.assertEqual(result["redispatch"]["unmeasured_intervals"], 1)
        self.assertEqual(result["guides"]["unmeasured_assignments"], 2)
        self.assertEqual(result["retry_reasons"], {"unclassified": 1})
