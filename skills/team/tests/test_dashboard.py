"""Render actual ledgers and exercise the Team Server's interactive terminal."""
import os
import select
import termios
import time
from unittest.mock import patch

from test_job import JobFixture, state_path, AgentObservation
from team_dashboard import Dashboard, View, details, overview, wrap


class DashboardTests(JobFixture):
    def test_reports_are_distinct_from_review_and_integration(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        job.record_local("implement.approve", "implement", "Approved brief", "reviewer")
        ident = job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            job.start(ident)
            job.report(ident, "Candidate abc ready")
        snap = {"t3": AgentObservation("done")}
        summary, rows = overview(job, snap)
        self.assertIn("0/1 integrated", summary)
        self.assertIn("done", next(label for _, name, label in rows if name == "coder"))
        self.assertIn("reported", rows[-1][-1])
        job.resolve(ident, "verified", "Inspected diff", "abc", False, False)
        self.assertEqual(overview(job, snap)[1][-1][-1], "review")
        job.record_local("implement.review", "abc", "Checked rollback", "reviewer")
        job.record_local("implement.integrate", "def", "Integrated abc", "reviewer")
        self.assertIn("1/1 integrated", overview(job, snap)[0])
        history = "\n".join(details(job, "Outcomes", "implement"))
        for evidence in ["Candidate abc ready", "Checked rollback", "Integrated abc", "Evict cached reads"]:
            self.assertIn(evidence, history)
        job.reopen("implement", "New requirements")
        self.assertIn("0/1 integrated", overview(job, snap)[0])
        history = "\n".join(details(job, "Outcomes", "implement"))
        self.assertIn("New requirements", history)
        self.assertIn("previously verified  abc", history)

    def test_inspector_scroll_resize_and_escape(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        view = View()
        args = job, {}, "blocked", "notice"
        view.render(*args, (80, 24), b"\t")
        first = view.render(*args, (80, 10), b"\r")
        self.assertIn("implement", first[1])
        self.assertNotEqual(first[2], view.render(*args, (80, 10), b"\x1b[6~")[2])
        narrow = view.render(*args, (24, 7), b"\x1b")
        self.assertEqual(len(narrow), 7)
        self.assertTrue(all(len(line) < 24 for line in narrow))
        self.assertFalse(view.inspect)
        self.assertEqual(list(wrap("中英", 2)), ["中", "英"])
        self.assertNotIn("\x1b", "".join(wrap("x\x1b]52;dangerous\a", 8)))

    def test_terminal_navigation_refresh_recovery_and_restoration(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        saved = termios.tcgetattr(slave)
        termios.tcsetwinsize(slave, (24, 80))
        ledger = state_path(self.path)
        before = ledger.read_bytes()

        def expect(text):
            data = bytearray()
            deadline = time.monotonic() + 3
            while text not in data:
                if not select.select([master], [], [], max(0, deadline - time.monotonic()))[0]:
                    self.fail(f"Missing {text!r} in {data!r}")
                data.extend(os.read(master, 8192))

        with os.fdopen(slave, "r", closefd=False) as terminal, \
                patch("sys.stdin", terminal), patch("sys.stdout", terminal), \
                Dashboard(self.path) as dashboard:
            dashboard.update({"t3": AgentObservation("working")}, "monitoring")
            expect(b"working")
            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ISIG)
            os.write(master, b"\t\r")
            expect(b"Acceptance")
            ledger.write_text("{")
            expect(b"Waiting")
            ledger.write_bytes(before)
            dashboard.update({}, "complete")
            expect(b"complete")
        self.assertFalse(dashboard.active)
        self.assertEqual(termios.tcgetattr(slave), saved)
        self.assertEqual(ledger.read_bytes(), before)
