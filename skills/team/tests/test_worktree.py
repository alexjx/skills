"""Exercise managed worktrees against an isolated Git repository."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_job import JobFixture
from team_job import execute, init, parser
from team_worktree import manage, prepare_task_dir, require_clean, writer_conflict


class WorktreeTests(JobFixture):
    def setUp(self):
        super().setUp()
        self.git(self.project, "init", "-q")
        self.git(self.project, "config", "user.name", "Fixture")
        self.git(self.project, "config", "user.email", "fixture@example.test")
        self.git(self.project, "config", "commit.gpgSign", "false")
        (self.project / ".gitignore").write_text(".agents/\n*.log\n")
        (self.project / "code").write_text("base")
        self.git(self.project, "add", ".gitignore", "code")
        self.git(self.project, "commit", "-qm", "Base")
        self.root = self.project / ".agents/tasks/cache-job"
        self.tree = self.root / "worktrees/coder"
        self.load().release("coder")
        self.manifest["slots"]["coder"]["workspace"] = str(self.tree)

    def git(self, cwd, *args):
        return subprocess.check_output(["git", "-C", cwd, *args], text=True).strip()

    def cli(self, *args):
        parsed = parser().parse_args(["--job-file", str(self.path), "worktree", *args])
        return execute(self.load(), parsed)

    def test_two_coders_can_write_in_main_and_nested_ignored_worktree(self):
        self.manifest["slots"]["main-coder"] = dict(role="coder", workspace=str(self.project),
                                                   write_scope="code")
        self.manifest["outcomes"]["other"] = dict(self.manifest["outcomes"]["implement"], worker="main-coder")
        self.cli("create", "coder", "--branch", "feature")
        self.git(self.project, "check-ignore", self.tree.relative_to(self.project))
        job = self.load()
        job.scaffold()
        self.verify(job, "design", "designer", str(self.blueprint))
        for name in ("implement", "other"):
            job.record_local(name + ".approve", name, "Approved", "reviewer")
        job.bind("main-coder", "t4")
        job.mark_context("main-coder", None, "Fresh")
        job.dispatch("other", "main-coder")
        source, worker = self.runtime.verify_route.return_value
        self.runtime.verify_route.return_value = (source, {**worker, "foreground": {"cwd": str(self.tree)}})
        job.bind("coder", "t3")
        job.mark_context("coder", None, "Fresh")
        job.dispatch("implement", "coder")
        self.assertEqual(len(job.active()), 2)
        self.assertFalse(writer_conflict(self.project, self.tree))

    def test_ignored_directory_still_shares_main_checkout(self):
        self.assertTrue(writer_conflict(self.project, self.root / "tmp"))
        self.assertTrue(writer_conflict(self.root / "artifacts", self.root / "tmp"))

    def prepare_parallel_integration(self, *, delegated=False, shared=False):
        self.manifest["outcomes"]["other"] = dict(self.manifest["outcomes"]["implement"])
        if delegated:
            self.manifest["reviewer"] = "review"
            self.manifest["slots"]["review"] = dict(role="reviewer", workspace=str(self.project),
                                                   write_scope="integration branch")
        if shared:
            self.tree = self.project / "src"
            self.tree.mkdir()
            self.manifest["slots"]["coder"]["workspace"] = str(self.tree)
        else:
            self.cli("create", "coder", "--branch", "feature")
        job = self.load()
        job.start()
        job.scaffold()
        self.verify(job, "design", "designer", str(self.blueprint))
        if delegated:
            job.bind("review", "t4")

        def review(stage, artifact):
            if delegated:
                job.mark_context("review", stage, "Related review")
                self.verify(job, stage, "review", artifact)
            else:
                job.record_local(stage, artifact, "Reviewed", "reviewer")

        review("implement.approve", "implement")
        review("other.approve", "other")
        source, worker = self.runtime.verify_route.return_value
        self.runtime.verify_route.return_value = (source, {**worker, "foreground": {"cwd": str(self.tree)}})
        job.bind("coder", "t3")
        job.mark_context("coder", None, "Fresh")
        (self.tree / "change").write_text("reviewed")
        self.git(self.tree, "add", "change")
        self.git(self.tree, "commit", "-qm", "Candidate")
        revision = self.git(self.tree, "rev-parse", "HEAD")
        self.verify(job, "implement", "coder", revision)
        self.runtime.verify_route.return_value = (source, worker)
        review("implement.review", revision)
        if delegated:
            job.mark_context("review", "implement.integrate", "Integrate approved candidate")
        self.runtime.verify_route.return_value = (source, {**worker, "foreground": {"cwd": str(self.tree)}})
        job.mark_context("coder", "other", "Related work")
        job.dispatch("other", "coder")
        (self.tree / "code").write_text("in progress")
        self.runtime.verify_route.return_value = (source, worker)
        return job, revision

    def test_local_integration_while_another_assignment_writes_in_linked_worktree(self):
        job, revision = self.prepare_parallel_integration()
        self.assertIn("implement.integrate", job.status()["local"])
        self.git(self.project, "merge", "--ff-only", revision)
        job.record_local("implement.integrate", revision, "Verified merge", "reviewer")
        self.assertEqual((self.project / "change").read_text(), "reviewed")
        self.assertEqual((self.project / "code").read_text(), "base")
        self.assertEqual((self.tree / "code").read_text(), "in progress")
        self.assertEqual([r["item"] for r in job.active()], ["other"])

    def test_delegated_integration_accepts_nested_worktree(self):
        job, _ = self.prepare_parallel_integration(delegated=True)
        job.dispatch("implement.integrate", "review")
        self.assertEqual(len(job.active()), 2)

    def test_local_integration_still_rejects_writer_in_same_checkout(self):
        job, revision = self.prepare_parallel_integration(shared=True)
        self.assertNotIn("implement.integrate", job.status()["local"])
        with self.assertRaisesRegex(ValueError, "active writer"):
            job.record_local("implement.integrate", revision, "Checked", "reviewer")

    def test_managed_checkout_blocks_completion_until_removed(self):
        self.assertTrue(all((self.root / name).is_dir() for name in ("artifacts", "tmp", "worktrees")))
        self.assertTrue(self.cli("create", "coder", "--branch", "feature")["created"])
        job = self.load()
        self.verify(job, "design", "designer", str(self.blueprint))
        job.record_local("implement.approve", "implement", "Brief ready", "reviewer")
        source, worker = self.runtime.verify_route.return_value
        self.runtime.verify_route.return_value = (source, {**worker, "foreground": {"cwd": str(self.tree)}})
        job.bind("coder", "t3")
        job.mark_context("coder", None, "Fresh")
        with self.assertRaisesRegex(ValueError, "Release"):
            manage(job, "remove", "coder")
        (self.tree / "code").write_text("feature")
        self.git(self.tree, "commit", "-qam", "Feature")
        revision = self.git(self.tree, "rev-parse", "HEAD")
        self.verify(job, "implement", "coder", revision)
        job.release("coder")
        with self.assertRaisesRegex(ValueError, "integration"):
            manage(job, "remove", "coder")
        job.record_local("implement.review", revision, "Reviewed", "reviewer")
        job.record_local("implement.integrate", revision, "Integrated", "reviewer")
        job.sync_checklist()
        with self.assertRaisesRegex(ValueError, "worktree remove"):
            job.decide("complete", "Done")
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t3"}):
            with self.assertRaisesRegex(ValueError, "assigned Herdr terminal"):
                self.cli("remove", "coder")
        self.assertTrue(self.cli("remove", "coder")["removed"])
        self.assertFalse(self.cli("remove", "coder")["removed"])
        self.assertFalse(self.tree.exists())
        self.assertEqual(self.git(self.project, "rev-parse", "feature"), revision)
        self.assertEqual(self.load().decide("complete", "Done")["decision"], "complete")

    def test_normalized_job_and_workspace_drift(self):
        self.path = self.root / "job.json"
        args = parser().parse_args(["--job-file", str(self.path), "init", "--id", "cache-job",
                                    "--project", str(self.project), "--plan", str(self.plan),
                                    "--orchestrator", "lead", "--terminal", "t1"])
        with patch("team_job.discover_core", return_value="test-core"), patch("team_job.Runtime", return_value=self.runtime):
            self.assertEqual(init(args, self.path)["task_dir"], str(self.root))
        self.manifest = json.loads(self.path.read_text())
        self.manifest["slots"]["coder"] = {"role": "coder", "workspace": str(self.tree)}
        self.cli("create", "coder")
        self.manifest["slots"]["coder"]["workspace"] = str(self.project)
        with self.assertRaisesRegex(ValueError, "Restore"):
            self.cli("remove", "coder")
        self.manifest["slots"]["coder"]["workspace"] = str(self.tree)
        self.cli("remove", "coder")
        self.assertTrue(self.path.is_file())

    def test_refuses_dirty_ignored_and_unpreserved_detached_work(self):
        manage(self.load(), "create", "coder")
        for name in ("code", "scratch", "test.log"):
            file = self.tree / name
            file.write_text("keep")
            with self.assertRaisesRegex(ValueError, "changes"):
                manage(self.load(), "remove", "coder")
            self.assertEqual(file.read_text(), "keep")
            if name == "code":
                self.git(self.tree, "commit", "-qam", "Detached")
            else:
                file.unlink()
        with self.assertRaisesRegex(ValueError, "Preserve HEAD"):
            manage(self.load(), "remove", "coder")
        self.git(self.tree, "branch", "saved")
        self.assertTrue(manage(self.load(), "remove", "coder")["removed"])

    def test_never_adopts_existing_or_replacement_worktrees(self):
        manage(self.load(), "create", "coder")
        self.git(self.project, "worktree", "remove", str(self.tree))
        self.git(self.project, "worktree", "add", "-q", "--detach", str(self.tree))
        with self.assertRaisesRegex(ValueError, "ownership"):
            manage(self.load(), "remove", "coder")
        job = self.load()
        job.state.pop("worktrees")
        with self.assertRaisesRegex(ValueError, "not owned"):
            manage(job, "remove", "coder")
        with self.assertRaisesRegex(ValueError, "new worktree path"):
            manage(job, "create", "coder")
        require_clean(job)
        self.assertTrue((self.tree / "code").is_file())

    def test_preserve_blocked_job_and_moved_worktree(self):
        manage(self.load(), "create", "coder")
        job = self.load()
        with patch.dict(job.blocked, {"design": "Need help"}):
            with self.assertRaisesRegex(ValueError, "blocked"):
                manage(job, "remove", "coder")
        moved = self.root / "moved"
        self.git(self.project, "worktree", "move", self.tree, moved)
        with self.assertRaisesRegex(ValueError, "moved"):
            manage(job, "remove", "coder")
        self.git(self.project, "worktree", "move", moved, self.tree)
        job.block_stage("design", "Missing customer schema", "No contract in the supplied fixtures")
        job.decide("blocked", "Supply the schema", prerequisites="Checked repository and fixtures",
                   alternatives="The required contract belongs to the customer")
        with self.assertRaisesRegex(ValueError, "blocked"):
            manage(self.load(), "remove", "coder")
        self.assertTrue(self.tree.exists())

    def test_rejects_redirected_task_root_and_unknown_base(self):
        with self.assertRaises(ValueError):
            manage(self.load(), "create", "coder", "invalid-commit")
        require_clean(self.load())
        (self.root / "worktrees").rmdir()
        (self.root / "worktrees").symlink_to(self.project)
        with self.assertRaisesRegex(ValueError, "redirected"):
            prepare_task_dir(self.project, "cache-job")

    def test_existing_branch_failure_and_interrupted_removal_are_recoverable(self):
        self.git(self.project, "branch", "reserved")
        with self.assertRaises(ValueError):
            self.cli("create", "coder", "--branch", "reserved")
        require_clean(self.load())
        self.cli("create", "coder")
        self.git(self.project, "worktree", "remove", self.tree)
        with self.assertRaisesRegex(ValueError, "worktree remove"):
            require_clean(self.load())
        self.cli("remove", "coder")
        require_clean(self.load())
