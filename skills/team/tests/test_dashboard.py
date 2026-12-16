"""Render actual ledgers and exercise the Team Server's interactive terminal."""
import os
import re
import select
import termios
import time
from unittest.mock import patch

from test_job import JobFixture, state_path, AgentObservation
from team_job import stop_from_dashboard, instance_lock, Job
from team_dashboard import Dashboard, View, details, paint, task_times, wrap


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
        self.assertIn("161/164 verified", "\n".join(frame))
        self.assertIn("161 hidden", "\n".join(frame))
        for size in [(80, 36), (24, 16)]:
            frame = view.render(*args, size)
            rows = [line for line in frame if "blocked" in line]
            self.assertEqual(len(rows), 3)
            self.assertEqual(len({line.index("blocked") for line in rows}), 1)
            self.assertTrue(rows[0].startswith("> "))
        self.assertIn("…", rows[0])
        self.assertIn(names[0], view.render(*args, (80, 36), b"\r")[1])
        view.render(*args, (80, 36), b"\x1b")
        frame = view.render(*args, (80, 36), b"f")
        finished = next(line for line in frame if "  verified " in line)
        selected = next(line for line in frame if line.startswith("> "))
        self.assertEqual(finished.rindex("verified"), selected.index("blocked"))

    def test_only_verified_items_are_hidden(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        view = View()
        args = job, {}, "monitoring", "", (80, 24)
        frame = "\n".join(view.render(*args))
        self.assertIn("1/2 verified", frame)
        self.assertIn("implement", frame)
        self.assertNotIn("  design ", frame)
        self.assertIn("  design ", "\n".join(view.render(*args, b"f")))


class DashboardTests(JobFixture):
    def test_efficiency_reader_shows_coverage_and_raw_report(self):
        job = self.load()
        view = View()
        args = job, {}, "monitoring", "", (96, 30)
        frame = "\n".join(view.render(*args, b"e"))
        self.assertIn("Integrated 0", frame)
        self.assertIn("Missing    lead", frame)
        self.assertIn('"accepted_outcomes": 0', "\n".join(view.render(*args, b"r")))
        self.assertIn("Queue", "\n".join(view.render(*args, b"\x1b")))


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

    def test_queue_clock_accumulates_attempts_and_stops_at_report(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))

        def clock(seconds):
            return patch("time.time_ns", return_value=seconds * 1_000_000_000)

        def elapsed(seconds, width=100):
            with clock(seconds):
                frame = View().render(self.load(), {}, "monitoring", "", (width, 24))
            header = next(line for line in frame if line.startswith("  TASK "))
            row = next(line for line in frame if line.startswith("  implement "))
            return row[header.index("ELAPSED"):].split()[0]

        with clock(100):
            ident = job.dispatch("implement", "coder")["message_id"]
        self.assertEqual(elapsed(101), "-")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            with clock(102):
                job.ack(ident)
            with clock(104):
                job.ack(ident)
            self.assertEqual(elapsed(109, 50), "00:00:07")
            with clock(112):
                job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: aaa\nChecks: tests passed — First attempt")
            with clock(115):
                job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: aaa\nChecks: tests passed — First attempt")
        self.assertEqual(elapsed(116), "00:00:10")
        with clock(117):
            job.resolve(ident, "retry", "Correct the candidate", None, False, True, retry_reason="review")
        history = "\n".join(line for line, _ in details(self.load(), "Outcomes", "implement")[0])
        for label in ("Dispatch delay 00:00:02", "Worker time 00:00:10",
                      "Resolution delay 00:00:05", "Total 00:00:17"):
            self.assertIn(label, history)
        with clock(200):
            retry = job.dispatch("implement", "coder")["message_id"]
        self.assertEqual(elapsed(201), "00:00:10")
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            with clock(203):
                job.ack(retry)
            self.assertEqual(elapsed(210), "00:00:17")
            with clock(214):
                job.report(retry, "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: tests passed — Corrected")
        with clock(220):
            job.resolve(retry, "verified", "Checked", "abc", False, False)
        self.assertEqual(elapsed(300), "00:00:21")
        job.assignments[ident].pop("started_at")
        job.save()
        self.assertEqual(elapsed(301), "-")

    def test_unmeasured_attempts_never_keep_ticking(self):
        records = {
            "legacy": {"item": "old", "started": True, "report": {}},
            "recovered": {"item": "lost", "started_at": 100, "resolution": {"decision": "retry"}},
            "skew": {"item": "future", "started_at": 500},
            "fast": {"item": "instant", "started_at": 200, "reported_at": 200, "report": {}},
        }
        self.assertEqual(task_times(records, 300), {"old": None, "lost": None, "future": None, "instant": 0})

    def test_state_color_is_confined_to_the_label_after_clipping(self):
        job = self.load()
        snapshot = {"t1": AgentObservation("done"), "t3": AgentObservation("working")}
        for width in (25, 54, 80, 120):
            view = View()

            def draw(key=b""):
                lines = view.render(job, snapshot, "blocked", "", (width, 24), key)
                colored = [paint(line, style) for line, style in zip(lines, view.styles)]
                self.assertFalse(any("\x1b[7m" in line for line in colored))
                self.assertEqual(sum(line.startswith("> ") for line in lines), 0 if view.inspect else 1)
                self.assertEqual([re.sub(r"\x1b\[[0-9;]+m", "", line) for line in colored], lines)
                return "\n".join(colored)

            frame = draw()
            self.assertIn("\x1b[1;32mdone\x1b[0m", frame)
            self.assertIn("\x1b[1;36mworking\x1b[0m", frame)
            self.assertIn("\x1b[1;33mwaiting\x1b[0m", draw(b"\t"))
            if width >= 54:
                self.assertIn("\x1b[1;31mblocked\x1b[0;1;36m", frame)
                self.assertIn("\x1b[1;33mwaiting\x1b[0;1m", draw(b"\r"))

    def test_reports_are_distinct_from_review_and_integration(self):
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        ident = job.dispatch("implement", "coder")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t3"}):
            job.ack(ident)
            job.report(ident, "READY\nContext: Review cache invalidation on rollback.\nCandidate: abc\nChecks: tests passed — Candidate abc ready")
        snap = {"t3": AgentObservation("done")}
        view = View()

        def draw(key=b""):
            return "\n".join(view.render(job, snap, "monitoring", "", (100, 24), key))

        self.assertIn("0/1 integrated", draw())
        self.assertIn("done", next(line for line in draw().splitlines() if line.startswith("  coder ")))
        self.assertIn("reported", draw())
        job.resolve(ident, "verified", "Inspected diff", "abc", False, False)
        self.assertIn("verified", draw())
        self.assertIn("implement.review", draw())
        job.record_local("implement.review", "abc", "Checked rollback", "reviewer")
        self.assertIn("implement.integrate", draw())
        job.record_local("implement.integrate", "def", "Integrated abc", "reviewer")
        self.assertIn("1/1 integrated", draw())
        self.assertIn("1 hidden", draw())
        self.assertNotIn("implement", draw())
        self.assertIn("implement", draw(b"f"))
        history = "\n".join(line for line, _ in details(job, "Outcomes", "implement")[0])
        for evidence in ["Candidate abc ready", "Checked rollback", "Integrated abc", "Evict cached reads"]:
            self.assertIn(evidence, history)
        job.reopen("implement", "New requirements")
        self.assertIn("0/1 integrated", draw(b"f"))
        self.assertIn("implement", draw())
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
        job.blocked["task-99"] = "Missing contract"
        view = View()

        def render(key=b""):
            return "\n".join(view.render(job, {}, "monitoring", "", (80, 16), key))

        frame = render(b"\t")
        self.assertIn("100/101 integrated", frame)
        self.assertIn("100 hidden", frame)
        self.assertIn("Missing contract", frame)
        self.assertNotIn("task-98", frame)
        frame = render(b"f")
        self.assertIn("task-0 ", frame)
        self.assertIn("> task-99", frame)
        self.assertIn("> task-99", render(b"f"))
        self.assertIn("task-99  /", render(b"\r"))
        job.blocked.clear()
        job.verified.update(dict.fromkeys(job.spec.outcomes["task-99"].stages.values(), {}))
        self.assertIn("task-99  /  integrated", render())
        self.assertIn("101 hidden", render(b"\x1b"))
        self.assertIn("task-0 ", render(b"f"))

    def test_backlog_pages_keep_workers_pinned_and_selection_across_tabs_and_reordering(self):
        outcomes = self.manifest["outcomes"]
        for index in range(510):
            outcomes[f"issue-{index:03}"] = dict(outcomes["implement"])
        for index in range(5):
            self.manifest["slots"][f"extra-{index}"] = dict(self.manifest["slots"]["coder"])
        job = self.load()
        for index in range(5):
            job.bind(f"extra-{index}", f"t{index + 4}")
        view = View()

        def render(key=b""):
            return view.render(job, {}, "monitoring", "", (100, 24), key)

        frame = render(b"\t")
        self.assertIn("1–11 of 511", frame[10])
        self.assertIn("extra-4", frame[9])
        self.assertIn("> implement", frame[12])
        for key, target in [(b"\x1b[6~", "issue-010"), (b"\x1b[F", "issue-509"),
                            (b"\x1b[5~", "issue-498"), (b"\x1bOH", "implement"),
                            (b"\x1b[4~", "issue-509")]:
            next_frame = render(key)
            self.assertEqual(frame[:10], next_frame[:10])
            self.assertIn("> " + target, "\n".join(next_frame))
        self.assertIn("501–511 of 511", next_frame[10])
        self.assertIn("> lead", "\n".join(render(b"\t")))
        self.assertIn("> issue-509", "\n".join(render(b"\t")))
        job.blocked["issue-509"] = "Needs a new brief"
        self.assertIn("> issue-509", render()[12])
        self.assertIn("Needs a new brief", render()[12])

    def test_search_live_text_and_clear_after_inspection(self):
        self.manifest["outcomes"]["metrics"] = dict(self.manifest["outcomes"]["implement"],
                                                    action="验证缓存 Metrics")
        job = self.load()
        view = View()

        def draw(key=b""):
            return "\n".join(view.render(job, {}, "monitoring", "", (80, 14), key))

        draw(b"/")
        for char in "缓存 mEtrx":
            draw(char.encode())
        self.assertIn("No matching tasks", draw())
        self.assertIn("2 unfinished overall", draw())
        self.assertIn("> metrics", draw(b"\x7f"))
        self.assertNotIn("implement", draw(b"\r"))
        self.assertIn("Acceptance", draw(b"\r"))
        self.assertIn("Esc clear", draw(b"\x1b"))
        self.assertNotIn("implement", draw())
        self.assertIn("implement", draw(b"\x1b"))
        self.assertIn("> metrics", draw())

    def test_release_hides_slot_and_closes_reader_without_losing_history(self):
        self.manifest["slots"]["unused"] = dict(self.manifest["slots"]["coder"])
        job = self.load()
        ident = self.verify(job, "design", "designer", str(self.blueprint))
        view = View()
        args = {}, "monitoring", "", (100, 24)
        frame = "\n".join(view.render(job, *args, b"j"))
        self.assertNotIn("unused", frame)
        self.assertIn("> designer", frame)
        view.render(job, *args, b"\r")
        self.assertTrue(view.inspect)
        job.release("designer")
        frame = "\n".join(view.render(self.load(), *args))
        self.assertFalse(view.inspect)
        self.assertNotIn("designer", frame)
        self.assertIn("coder", frame)
        self.assertNotIn("worker_history", job.state)
        history = "\n".join(line for line, _ in details(job, "Outcomes", "implement")[0])
        self.assertIn(ident, history)
        job.bind("designer", "t4")
        self.assertIn("designer", "\n".join(view.render(self.load(), *args)))
        self.assertNotIn(ident, "\n".join(line for line, _ in details(job, "Agents", "designer")[0]))

    def test_dynamic_templates_draining_and_revision_hold(self):
        self.manifest["templates"] = {"coder": ["fs-example-worker"]}
        self.manifest["slots"]["coder"]["template"] = "fs-example-worker"
        job = self.load()
        job.release("coder")
        job.state["draining"] = {"coder": {"action": "replace", "template": "new-worker"}}
        job.state["retired"] = {"designer": True}
        job.verified.update(dict.fromkeys(job.spec.items, {}))
        job.state["revisions"] = {"design": {"affected": ["implement"], "reason": "Changed contract"}}
        view = View()
        args = job, {}, "monitoring", "", (100, 24)
        frame = "\n".join(view.render(*args, b"j"))
        self.assertNotIn("designer", frame)
        self.assertIn("fs-example-worker", frame)
        self.assertIn("replacing", frame)
        self.assertIn("suspended", frame)
        self.assertIn("0/1 integrated", frame)
        self.assertIn("new-worker", "\n".join(view.render(*args, b"\r")))

    def test_withdrawing_last_task_closes_inspector_and_keeps_the_roster(self):
        view = View()
        args = {}, "monitoring", "", (80, 24)
        job = self.load()
        view.render(job, *args, b"\t")
        view.render(job, *args, b"\r")
        self.assertTrue(view.inspect)
        self.manifest["withdrawn"] = {"implement": "User removed requirement"}
        frame = "\n".join(view.render(self.load(), *args))
        self.assertFalse(view.inspect)
        self.assertIn("Queue empty", frame)
        self.assertIn("0/0 integrated", frame)
        self.assertIn("designer", frame)
        self.assertNotIn("  design ", frame)

    def test_queue_reader_keeps_full_messages_accessible(self):
        job = self.load()
        ident = self.verify(job, "design", "designer", str(self.blueprint))
        view = View()

        def draw(key=b"", height=60):
            return "\n".join(view.render(job, {}, "monitoring", "", (80, height), key))

        draw(b"\t")
        page = draw(b"\r")
        for title in ("Decision  /  verified", "Report  /  sent", "Completed and verified",
                      "Action\n  Design the change", "Outcome  /  implement", "Worker: coder",
                      "Blueprint\n  Shared"):
            self.assertIn(title, page)
        self.assertNotIn("Session history", page)
        for boilerplate in ("Message ID:", "Required final action:", "Outcome briefs: {"):
            self.assertNotIn(boilerplate, page)
        self.assertIn(ident, draw(b"]", 9).splitlines()[2])
        self.assertIn("1-6/", draw(b"[", 9))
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
        rows, _ = details(job, "Outcomes", "implement", 32)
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

    def test_operator_stop_checks_run_and_serializes_with_dispatch(self):
        job = self.load()
        old_run = job.state["queue_run"]
        job.set_queue_running(False)
        job.set_queue_running(True)
        with self.assertRaisesRegex(ValueError, "Queue changed"):
            stop_from_dashboard(self.path, old_run)
        current = job.state["queue_run"]
        with instance_lock(state_path(self.path)), self.assertRaisesRegex(RuntimeError, "job command"):
            stop_from_dashboard(self.path, current)
        self.assertEqual(Job(self.path).state["queue_run"], current)
        stop_from_dashboard(self.path, current)
        self.assertNotIn("queue_run", Job(self.path).state)

    def test_terminal_navigation_refresh_recovery_and_restoration(self):
        job = self.load()
        ident = job.dispatch("design", "designer")["message_id"]
        with patch.dict(os.environ, {"HC_TERMINAL_ID": "t2"}):
            job.ack(ident)
            job.report(ident, "Ready for review")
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
            return data

        with os.fdopen(slave, "r", closefd=False) as terminal, \
                patch("sys.stdin", terminal), patch("sys.stdout", terminal), \
                Dashboard(self.path) as dashboard:
            dashboard.update({"t3": AgentObservation("working", "coder", time.time_ns() // 1_000_000)}, "monitoring")
            expect(b"working")
            # Rendering and observation clocks can straddle a second boundary.
            self.assertRegex(expect(b"working"), rb"\x1b\[1;36mworking\x1b\[0m +\d\d:\d\d:\d\d +00:00:0[1-9]")
            os.write(master, b"x")
            expect(b"Stop queue?")
            os.write(master, b"n")
            expect(b"x stop queue")
            os.write(master, b"/xy")
            expect(b"/xy")
            os.write(master, b"\x1b")
            expect(b"x stop queue")
            os.write(master, b"f")
            expect(b"f hide finished")
            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ISIG)
            os.write(master, b"j\r")
            expect(b"\x1b[1mReport  /  sent")
            os.write(master, b"r")
            expect(b"Message ID:")
            os.write(master, b"q")
            expect(b"Enter inspect")
            os.write(master, "/缓存".encode())
            expect("/缓存".encode())
            os.write(master, b"\x1b")
            expect(b"> implement")
            os.write(master, b"\x1b[4~\r")
            expect(b"Acceptance")
            ledger.write_text("{")
            expect(b"Waiting")
            ledger.write_bytes(before)
            dashboard.update({}, "complete")
            expect(b"complete")
        self.assertFalse(dashboard.active)
        self.assertEqual(termios.tcgetattr(slave), saved)
        self.assertEqual(ledger.read_bytes(), before)
