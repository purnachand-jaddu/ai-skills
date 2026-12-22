import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from session_manager import worktrees  # noqa: E402
from session_manager.interface import SessionError  # noqa: E402

LATER = time.time() + 48 * 3600


def sh(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True)


class CleanWorktreesTest(unittest.TestCase):
    """Runs on real repositories: a wrong answer here deletes someone's work."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        origin, self.repo = self.root / "origin", self.root / "repo"
        origin.mkdir()
        sh(origin, "init", "-q", "-b", "main")
        (origin / ".gitignore").write_text(".env\nnode_modules/\n*.log\n")
        sh(origin, "add", ".gitignore")
        sh(origin, "commit", "-q", "-m", "init")
        sh(self.root, "clone", "-q", str(origin), str(self.repo))

    def tree(self, name, *args):
        path = self.root / name
        sh(self.repo, "worktree", "add", "-q", *(args or ("-b", name)), str(path), "origin/main")
        return path

    def clean(self, apply=True, now=LATER, in_use=lambda: {"/"}):
        out = worktrees.clean(str(self.repo), apply=apply, now=now, in_use=in_use)
        return [Path(t["path"]).name for t in out.get("removed", out.get("removable", []))], {
            Path(t["path"]).name: t["why"] for t in out["kept"]}

    def test_removes_a_merged_clean_idle_worktree_and_keeps_its_branch(self):
        path = self.tree("done")
        self.assertEqual(self.clean(), (["done"], {}))
        self.assertFalse(path.exists())
        branches = subprocess.run(["git", "branch", "--list", "done"], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertIn("done", branches)

    def test_without_apply_nothing_is_removed(self):
        path = self.tree("done")
        self.assertEqual(self.clean(apply=False), (["done"], {}))
        self.assertTrue(path.exists())

    def test_a_worktree_just_created_from_main_is_kept(self):
        path = self.tree("fresh")
        removed, kept = self.clean(now=time.time() + 3600)
        self.assertEqual(removed, [])
        self.assertIn("active", kept["fresh"])
        self.assertTrue(path.exists())

    def test_keeps_work_that_exists_nowhere_else(self):
        (self.tree("dirty") / "notes.txt").write_text("x")
        sh(self.tree("ahead"), "commit", "-q", "--allow-empty", "-m", "wip")
        (self.tree("secret") / ".env").write_text("A=1")
        (self.tree("log") / "findings.log").write_text("x")
        removed, kept = self.clean()
        self.assertEqual(removed, [])
        self.assertIn("findings.log", kept["log"])
        self.assertIn("1 uncommitted", kept["dirty"])
        self.assertIn("commits not in origin/main", kept["ahead"])
        self.assertIn(".env", kept["secret"])

    def test_rebuildable_ignored_files_do_not_block_removal(self):
        path = self.tree("built")
        (path / "node_modules" / "pkg").mkdir(parents=True)
        (path / "node_modules" / "pkg" / ".env").write_text("sample")
        self.assertEqual(self.clean()[0], ["built"])

    def test_keeps_a_worktree_a_process_is_working_in(self):
        path = self.tree("busy")
        neighbour = self.tree("busy-2")
        removed, kept = self.clean(in_use=lambda: {str(path / "sub")})
        self.assertEqual((removed, kept), (["busy-2"], {"busy": "a running process is in it"}))
        self.assertFalse(neighbour.exists())

    def test_keeps_locked_and_default_branch_worktrees(self):
        sh(self.repo, "worktree", "lock", str(self.tree("locked")))
        sh(self.repo, "switch", "-q", "-c", "elsewhere")
        main = self.root / "main-tree"
        sh(self.repo, "worktree", "add", "-q", str(main), "main")
        self.assertEqual(self.clean(), ([], {"locked": "locked", "main-tree": "default branch"}))

    def test_refuses_when_running_processes_cannot_be_read(self):
        path = self.tree("done")
        with self.assertRaises(SessionError):
            self.clean(in_use=lambda: None)
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
