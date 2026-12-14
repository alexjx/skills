"""Render actual ledgers and exercise the Team Server's interactive terminal."""
import os
import select
import termios
import time
from unittest.mock import patch

from test_job import JobFixture, state_path, AgentObservation
from team_dashboard import Dashboard, View, details, overview, wrap


class LegacyDashboardTests(JobFixture):
    legacy = True

    def test_aligned_statuses_and_filter_for_large_legacy_job(self):
        items = self.manifest["items"]
        for i in range(159):
            items[f"verified-{i}"] = dict(items["implement"])
        names = ["issue-50-dataset-tool", "issue-116-original-scope", "issue-50-training-continue"]
        for name in names:
            items[name] = dict(items["implement"])
        job = self.load()
        job.verified.update(dict.fromkeys(job.spec.items.keys() - set(names), {}))
        job.blocked.update(dict.fromkeys(names, "Needs review"))
        view = View()
        args = job, {}, "stopped", ""
        frame = view.render(*args, (80, 36), b"\t")
        self.assertIn("161/164 verified", frame[1])
        self.assertIn("161 hidden", frame[1])
        for size in [(80, 36), (24, 16)]:
            frame = view.render(*args, size)
            rows = [line for line in frame if line.endswith("blocked")]
            self.assertEqual(len(rows), 3)
            self.assertEqual(len({line.index("blocked") for line in rows}), 1)
            self.assertTrue(rows[0].startswith("> "))
        self.assertIn("…", rows[0])
        self.assertIn(names[0], view.render(*args, (80, 36), b"\r")[1])
        view.render(*args, (80, 36), b"\x1b")
        frame = view.render(*args, (80, 36), b"f")
        finished = next(line for line in frame if line.endswith("  verified"))
        selected = next(line for line in frame if line.startswith("> "))
        self.assertEqual(finished.rindex("verified"), selected.index("blocked"))

    def test_only_verified_items_are_hidden(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        summary, rows = overview(job, {})
        self.assertIn("1/2 verified", summary)
        self.assertEqual([name for group, name, _ in rows if group == "Items"], ["implement"])
        self.assertIn(("Items", "design", "verified"), overview(job, {}, show_finished=True)[1])


class DashboardTests(JobFixture):
    def test_agent_clocks_show_local_start_and_elapsed_across_resizes(self):
        job = self.load()
        view = View()
        since = 1_750_000_000_000
        start = time.strftime("%H:%M:%S", time.localtime(since / 1000))
        snapshot = {"t3": AgentObservation("working", "coder", since)}
        def draw(seconds, cols=100):
            with patch("team_dashboard.time.time_ns", return_value=(since + seconds * 1000) * 1_000_000):
                return view.render(job, snapshot, "monitoring", "", (cols, 24))

        frame = draw(3723)
        header = next(line for line in frame if "AGENTS" in line)
        worker = next(line for line in frame if "working" in line)
        for title, value in [("STATE", "working"), ("SINCE", start), ("ELAPSED", "01:02:03")]:
            self.assertEqual(header.index(title), worker.index(value))
        self.assertNotIn("detach", frame[-1])
        self.assertIn("01:02:04", "\n".join(draw(3724, 50)))
        snapshot["t3"] = AgentObservation("changed", "coder", since + 3724000, "idle")
        self.assertIn("00:00:02", next(line for line in draw(3726) if "idle" in line))
        self.assertIn("00:00:03", "\n".join(draw(3727, 40)))
        self.assertIn("unknown", next(line for line in frame if "lead" in line))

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
        self.assertEqual(overview(job, snap)[1][-1][-1], "integration")
        job.record_local("implement.integrate", "def", "Integrated abc", "reviewer")
        summary, rows = overview(job, snap)
        self.assertIn("1/1 integrated", summary)
        self.assertIn("1 hidden", summary)
        self.assertTrue(all(group == "Agents" for group, _, _ in rows))
        self.assertEqual(overview(job, snap, show_finished=True)[1][-1][-1], "integrated")
        history = "\n".join(line for line, _ in details(job, "Outcomes", "implement")[0])
        for evidence in ["Candidate abc ready", "Checked rollback", "Integrated abc", "Evict cached reads"]:
            self.assertIn(evidence, history)
        job.reopen("implement", "New requirements")
        self.assertIn("0/1 integrated", overview(job, snap)[0])
        self.assertEqual(overview(job, snap)[1][-1][1], "implement")
        history = "\n".join(line for line, _ in details(job, "Outcomes", "implement")[0])
        self.assertIn("New requirements", history)
        self.assertIn("previously verified  abc", history)

    def test_filter_preserves_selection_and_open_inspector_on_large_jobs(self):
        outcomes = self.manifest["outcomes"]
        for i in range(100):
            outcomes[f"task-{i}"] = dict(outcomes["implement"])
        job = self.load()
        for name, outcome in list(job.spec.outcomes.items())[:-1]:
            job.verified.update(dict.fromkeys(outcome.stages.values(), {}))
        job.blocked["task-99.approve"] = "Missing contract"
        view = View()

        def render(key=b""):
            return "\n".join(view.render(job, {}, "monitoring", "", (80, 16), key))

        frame = render(b"\t")
        self.assertIn("100/101 integrated", frame)
        self.assertIn("100 hidden", frame)
        self.assertIn("Missing contract", frame)
        self.assertNotIn("task-98", frame)
        frame = render(b"f")
        self.assertIn("task-98", frame)
        self.assertIn("> task-99", frame)
        self.assertIn("> task-99", render(b"f"))
        self.assertIn("task-99  /", render(b"\r"))
        job.blocked.clear()
        job.verified.update(dict.fromkeys(job.spec.outcomes["task-99"].stages.values(), {}))
        self.assertIn("task-99  /  integrated", render())
        self.assertIn("101 hidden", render(b"\x1b"))
        self.assertIn("task-0 ", render(b"f"))

    def test_reader_prioritizes_saved_work_and_keeps_full_messages_accessible(self):
        job = self.load()
        ident = self.verify(job, "design", "designer", str(self.blueprint))
        view = View()

        def draw(key=b"", height=60):
            return "\n".join(view.render(job, {}, "monitoring", "", (80, height), key))

        draw(b"j")
        page = draw(b"\r")
        for title in ("Decision  /  verified", "Report  /  sent", "Completed and verified",
                      "Action\n  Design the change", "Outcome  /  implement", "Worker: coder",
                      "Blueprint\n  Shared", "Session history", "Fresh prompt verified"):
            self.assertIn(title, page)
        self.assertLess(page.index(ident), page.index("Session history"))
        for boilerplate in ("Message ID:", "Required final action:", "Outcome briefs: {"):
            self.assertNotIn(boilerplate, page)
        self.assertIn(ident, draw(b"]", 9).splitlines()[2])
        self.assertIn("Session history", draw(b"]", 9))
        self.assertIn(ident, draw(b"[", 9).splitlines()[2])
        raw = draw(b"r", 100)
        self.assertIn(f"Message ID: {ident}.report", raw)
        self.assertIn("Required final action:", raw)
        self.assertEqual(draw(b"r"), page)

    def test_reader_wraps_prose_and_preserves_unrecognized_messages(self):
        self.assertEqual(list(wrap("Check the result", 12, words=True)), ["Check the", "result"])
        self.assertEqual(list(wrap("a 中英文", 4, words=True)), ["a", "中英", "文"])
        job = self.load()
        ident = self.verify(job, "design", "designer", str(self.blueprint))
        record = job.assignments[ident]
        record["brief"] = "Old brief\n" + "x" * 100
        record["report"]["text"] = "## Findings\n\x1b[2Jok\n```\n# literal\n```"
        rows, _ = details(job, "Agents", "designer", 32)
        self.assertIn(("  Findings", "1"), rows)
        self.assertIn(("  # literal", "0"), rows)
        self.assertIn(("  Old brief", "0"), rows)
        self.assertTrue(all(len(line) <= 32 and "\x1b" not in line for line, _ in rows))
        self.assertEqual(sum(line.count("x") for line, _ in rows if line.startswith("  xxx")), 100)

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
        self.verify(self.load(), "design", "designer", str(self.blueprint))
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
            dashboard.update({"t3": AgentObservation("working", "coder", time.time_ns() // 1_000_000)}, "monitoring")
            expect(b"working")
            expect(b"00:00:01")
            os.write(master, b"f")
            expect(b"f hide finished")
            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ISIG)
            os.write(master, b"j\r")
            expect(b"\x1b[1mReport  /  sent")
            os.write(master, b"r")
            expect(b"Message ID:")
            os.write(master, b"q")
            expect(b"Enter inspect")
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
