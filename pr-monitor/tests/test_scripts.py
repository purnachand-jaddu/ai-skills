import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

# Stands in for glab: answers from files in $FAKE_GLAB, fails `api` calls while $FAKE_GLAB/fail exists.
FAKE_GLAB = """#!/usr/bin/env bash
d=$FAKE_GLAB
case "$*" in
  "mr view"*) cat "$d/mr.json" ;;
  *) echo "$*" >> "$d/calls"; [[ -f $d/fail ]] && exit 1
     case "${!#}" in
       */jobs/*/trace*) id=$(printf '%s' "${!#}" | sed -n 's#.*/jobs/\\([0-9]*\\)/trace.*#\\1#p'); cat "$d/trace-$id.txt" 2>/dev/null || true ;;
       */discussions*) if [[ "$*" == *"page=2"* && -f "$d/discussions2.json" ]]; then cat "$d/discussions2.json"; else cat "$d/discussions.json"; fi ;;
       */pipelines\\?*scope=finished*) cat "$d/mainpipes.json" 2>/dev/null || echo '[]' ;;
       */branches/*) cat "$d/branches.json" 2>/dev/null || echo '{}' ;;
       */merge_requests\\?state=opened*) cat "$d/openmrs.json" 2>/dev/null || echo '[]' ;;
       */pipelines/*/bridges*) cat "$d/bridges.json" 2>/dev/null || echo '[]' ;;
       */pipelines/*/jobs*) pid2=$(printf '%s' "${!#}" | sed -n 's#.*/pipelines/\\([0-9]*\\)/jobs.*#\\1#p'); cat "$d/jobs-$pid2.json" 2>/dev/null || cat "$d/jobs.json" 2>/dev/null || echo '[]' ;;

       */merge_requests/*) cat "$d/mr.json" ;;
       *) echo '[]' ;;
     esac ;;
esac
"""


def mr(**kw):
    base = {"project_id": 7, "iid": 42, "sha": "aaa", "state": "opened", "has_conflicts": False,
            "target_branch": "main", "head_pipeline": {"id": 1, "status": "success"}}
    return {**base, **kw}


def discussion(note_id, system=False):
    return {"id": f"d{note_id}", "notes": [{"id": note_id, "system": system, "author": {"username": "sam"},
                                             "created_at": "2026-12-05T00:00:00Z", "body": "x"}]}


def zsh():
    return shutil.which("zsh", path=f"{os.environ.get('ZSH_DIR', '')}:{os.environ['PATH']}")


def conflict_repo(root):
    """A repo whose `side` conflicts with main's tip and `side2` does not: (repo, merge base, side, side2, main tip)."""
    repo = root / "repo"; repo.mkdir()
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()
    git("init", "-q", "-b", "main"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    (repo / "f.txt").write_text("base\n"); git("add", "."); git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    git("switch", "-qc", "side"); (repo / "f.txt").write_text("side\n"); git("commit", "-qam", "side")
    git("switch", "-qc", "side2", base); (repo / "g.txt").write_text("new\n"); git("add", "."); git("commit", "-qm", "side2")
    git("switch", "-q", "main"); (repo / "f.txt").write_text("main\n"); git("commit", "-qam", "main")
    git("remote", "add", "origin", str(repo)); git("config", "uploadpack.allowTipSHA1InWant", "true")
    return repo, base, git("rev-parse", "side"), git("rev-parse", "side2"), git("rev-parse", "main")


class Env:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp())
        self.fake, self.state_dir, bin_dir = self.root / "fake", self.root / "state", self.root / "bin"
        for d in (self.fake, self.state_dir, bin_dir):
            d.mkdir()
        (bin_dir / "glab").write_text(FAKE_GLAB)
        (bin_dir / "glab").chmod(0o755)
        self.env = {**os.environ, "FAKE_GLAB": str(self.fake), "PR_MONITOR_DIR": str(self.state_dir),
                    "PATH": f"{bin_dir}:{os.environ.get('ZSH_DIR', '')}:{os.environ['PATH']}",
                    "WAIT_POLL_SECONDS": "1"}
        self.set(mr(), [discussion(10)])

    def set(self, mr_json, discussions):
        (self.fake / "mr.json").write_text(json.dumps(mr_json))
        (self.fake / "discussions.json").write_text(json.dumps(discussions))
        (self.fake / "discussions2.json").unlink(missing_ok=True)

    def set_pages(self, pages):
        (self.fake / "discussions.json").write_text(json.dumps(pages[0]))
        if len(pages) > 1:
            (self.fake / "discussions2.json").write_text(json.dumps(pages[1]))

    def set_jobs(self, jobs, traces=None, pipe_id=None):
        name = "jobs.json" if pipe_id is None else f"jobs-{pipe_id}.json"
        (self.fake / name).write_text(json.dumps(jobs))
        for job_id, text in (traces or {}).items():
            (self.fake / f"trace-{job_id}.txt").write_text(text)

    def set_bridges(self, bridges):
        (self.fake / "bridges.json").write_text(json.dumps(bridges))

    def set_branch_tip(self, sha):
        (self.fake / "branches.json").write_text(json.dumps({"commit": {"id": sha}}))

    def set_openmrs(self, mrs):
        (self.fake / "openmrs.json").write_text(json.dumps(mrs))

    def state(self, **kw):
        base = {"sha": "aaa", "mr_state": "opened", "has_conflicts": False, "pipeline_id": 1,
                "pipeline_status": "success", "last_note_id": 10}
        (self.state_dir / "7-42.json").write_text(json.dumps({**base, **kw}))

    def run(self, script, *args, cwd=None, **env):
        path = SCRIPTS / script
        # The zsh scripts name /bin/zsh, which Linux may lack; run them through the zsh on PATH.
        argv = [zsh(), str(path)] if path.read_text().startswith("#!/bin/zsh") else [str(path)]
        return subprocess.run([*argv, *args], capture_output=True, text=True,
                              env={**self.env, **env}, timeout=30, cwd=cwd)


class WaitForChangeTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.e.state()

    def wake(self, *args, **env):
        out = self.e.run("wait-for-change.sh", "42", *args, **env)
        return out.returncode, json.loads(out.stdout.strip().splitlines()[-1])

    def test_quiet_mr_waits_until_the_deadline_and_marks_itself_alive(self):
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        self.assertTrue((self.e.state_dir / "7-42.waiting").exists())
        self.assertFalse((self.e.state_dir / "7-42.wait.pid").exists())

    def test_takes_an_mr_url(self):
        out = self.e.run("wait-for-change.sh", "https://gitlab.com/acme/app/-/merge_requests/42", "1")
        self.assertEqual(json.loads(out.stdout), {"wake": "deadline"})
        self.assertIn("api --hostname gitlab.com projects/acme%2Fapp/merge_requests/42",
                      (self.e.fake / "calls").read_text())

    def test_wakes_on_a_new_head(self):
        self.e.set(mr(sha="bbb"), [discussion(10)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["sha"]}))

    def test_wakes_on_a_new_human_note_but_not_a_system_note(self):
        self.e.set(mr(), [discussion(10), discussion(11, system=True)])
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        self.e.set(mr(), [discussion(10), discussion(12)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["new_note"]}))

    def test_wakes_when_a_pipeline_finishes_not_while_it_runs(self):
        self.e.set(mr(head_pipeline={"id": 2, "status": "running"}), [discussion(10)])
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        self.e.set(mr(head_pipeline={"id": 2, "status": "failed"}), [discussion(10)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["pipeline"]}))

    def test_wakes_when_a_thread_is_resolved(self):
        thread = {**discussion(10), "notes": [{**discussion(10)["notes"][0], "resolvable": True, "resolved": False}]}
        self.e.state(unresolved_threads=1)
        self.e.set(mr(), [thread])
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        thread["notes"][0]["resolved"] = True
        self.e.set(mr(), [thread])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["threads"]}))

    def test_wakes_on_merge_and_on_conflicts(self):
        self.e.set(mr(state="merged"), [discussion(10)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["state"]}))
        self.e.set(mr(has_conflicts=True), [discussion(10)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["conflicts"]}))

    def test_state_without_mr_state_takes_the_first_poll_as_baseline(self):
        (self.e.state_dir / "7-42.json").write_text(json.dumps(
            {"sha": "aaa", "pipeline_id": 1, "pipeline_status": "success", "last_note_id": 10}))
        self.e.set(mr(state="merged"), [discussion(10)])
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))

    def test_a_new_waiter_replaces_the_running_one(self):
        first = subprocess.Popen([str(SCRIPTS / "wait-for-change.sh"), "42", "60"], stdout=subprocess.PIPE,
                                 text=True, env=self.e.env)
        lock = self.e.state_dir / "7-42.wait.pid"
        while not (lock.exists() and lock.read_text().strip() == str(first.pid)):
            time.sleep(0.1)
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        out, _ = first.communicate(timeout=10)
        self.assertEqual(json.loads(out), {"wake": "replaced"})

    def test_a_lock_held_by_another_program_is_left_alone(self):
        (self.e.state_dir / "7-42.wait.pid").write_text(str(os.getpid()))
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))

    def test_a_stale_lock_is_taken_over(self):
        (self.e.state_dir / "7-42.wait.pid").write_text("999999")
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))

    def test_repeated_glab_failures_wake_with_an_error(self):
        (self.e.fake / "fail").write_text("")
        code, out = self.wake("30", WAIT_MAX_ERRORS="2")
        self.assertEqual((code, out["wake"]), (1, "error"))

    def test_discussion_pages_are_all_polled(self):
        # Page 1 ends at note 100, the state file already saw it; only page 2's note 101 may wake the waiter.
        self.e.state(last_note_id=100)
        self.e.set_pages([[discussion(i) for i in range(1, 101)], [discussion(101)]])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["new_note"]}))

    def test_absent_conflicts_is_unknown_not_false(self):
        # A recorded unknown baseline must not silently adopt the first answered poll: unknown -> true wakes.
        self.e.state(has_conflicts=None)
        self.e.set(mr(has_conflicts=True), [discussion(10)])
        self.assertEqual(self.wake("5"), (0, {"wake": "change", "changed": ["conflicts"]}))
        # Recorded unknown + forge still silent: no wake. Known false + forge silent: no news either.
        self.e.state(has_conflicts=None)
        without = mr(); del without["has_conflicts"]
        self.e.set(without, [discussion(10)])
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))
        self.e.state(has_conflicts=False)
        self.assertEqual(self.wake("1"), (0, {"wake": "deadline"}))

    def test_a_repeated_discussion_page_is_an_error_not_a_count(self):
        page = [discussion(i) for i in range(1, 101)]
        self.e.set_pages([page, page])
        code, out = self.wake("30", WAIT_MAX_ERRORS="2")
        self.assertEqual((code, out["wake"]), (1, "error"))

    def test_no_state_file_is_an_error(self):
        (self.e.state_dir / "7-42.json").unlink()
        code, out = self.wake("1")
        self.assertEqual((code, out["wake"]), (1, "error"))


@unittest.skipUnless(zsh(), "zsh not installed; set ZSH_DIR to a folder holding zsh")
class ZshScriptsTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def test_snapshot_records_mr_state_and_conflicts_for_the_waiter(self):
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        state = json.loads((self.e.state_dir / "7-42.json").read_text())
        self.assertEqual((state["mr_state"], state["has_conflicts"], state["unresolved_threads"]), ("opened", False, 0))

    def test_snapshot_paginates_discussions(self):
        def unresolved(note_id):
            return {**discussion(note_id), "notes": [{**discussion(note_id)["notes"][0], "resolvable": True, "resolved": False}]}
        self.e.set_pages([[discussion(i) for i in range(1, 100)] + [unresolved(100)], [unresolved(101)]])
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        state = json.loads((self.e.state_dir / "7-42.json").read_text())
        self.assertEqual(state["unresolved_threads"], 2)

    def test_snapshot_records_absent_conflicts_as_null(self):
        without = mr(); del without["has_conflicts"]
        self.e.set(without, [discussion(10)])
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIsNone(json.loads(out.stdout)["mr"]["has_conflicts"])
        self.assertIsNone(json.loads((self.e.state_dir / "7-42.json").read_text())["has_conflicts"])

    def test_snapshot_attributes_a_shared_ci_failure(self):
        (self.e.state_dir / "ci-seen-failures-7.tsv").write_text(f"TestFlakyThing\t99\t123\t{int(time.time())}\n")
        self.e.set_jobs([{"id": 5, "name": "test-backend", "stage": "test", "status": "failed",
                          "allow_failure": False, "web_url": "u", "coverage": None}],
                        {5: "running\n--- FAIL: TestFlakyThing (0.10s)\nFAIL\tpkg\t0.2s\n"})
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        failed = json.loads(out.stdout)["pipeline"]["failed_jobs"]
        self.assertEqual(failed[0]["tests"], ["TestFlakyThing"])
        self.assertEqual(failed[0]["shared_with"], [99])
        self.assertIn("TestFlakyThing\t42\t5\t", (self.e.state_dir / "ci-seen-failures-7.tsv").read_text())
        self.assertIn("5\t", (self.e.state_dir / "ci-traced-jobs-7.tsv").read_text())

    def test_snapshot_survives_a_failure_with_no_test_names(self):
        # A lint failure has no Go FAIL line: attribution stays empty and the snapshot still succeeds.
        self.e.set_jobs([{"id": 6, "name": "lint", "stage": "test", "status": "failed",
                          "allow_failure": False, "web_url": "u", "coverage": None}],
                        {6: "lint: 3 problems found\n"})
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        failed = json.loads(out.stdout)["pipeline"]["failed_jobs"]
        self.assertEqual((failed[0]["tests"], failed[0]["shared_with"]), ([], []))
        # The empty result is cached, so the trace is not refetched (and job 16 is not starved) next run.
        self.assertIn("6\t", (self.e.state_dir / "ci-traced-jobs-7.tsv").read_text())

    def test_snapshot_follows_bridges_into_the_child_pipeline(self):
        self.e.set_bridges([{"id": 9, "name": "trigger", "status": "failed",
                             "downstream_pipeline": {"id": 77}}])
        self.e.set_jobs([{"id": 5, "name": "test-backend", "stage": "test", "status": "failed",
                          "allow_failure": False, "web_url": "u", "coverage": None}],
                        {5: "--- FAIL: TestFlakyThing (0.10s)\n"}, pipe_id=77)
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        failed = json.loads(out.stdout)["pipeline"]["failed_jobs"]
        self.assertEqual([j["id"] for j in failed], [5])
        self.assertEqual(failed[0]["tests"], ["TestFlakyThing"])

    def test_snapshot_seeds_the_target_branch_failures_through_bridges(self):
        failed = {"name": "t", "stage": "test", "status": "failed", "allow_failure": False, "web_url": "u", "coverage": None}
        (self.e.fake / "mainpipes.json").write_text(json.dumps([{"id": 50}]))
        self.e.set_bridges([{"id": 9, "status": "failed", "downstream_pipeline": {"id": 77}}])
        self.e.set_jobs([{**failed, "id": 5}], {5: "--- FAIL: TestBroken (0.10s)\n"}, pipe_id=1)
        self.e.set_jobs([], pipe_id=50)
        self.e.set_jobs([{**failed, "id": 6}], {6: "--- FAIL: TestBroken (0.10s)\n"}, pipe_id=77)
        for _ in range(2):
            out = self.e.run("mr-snapshot.sh", "42")
            self.assertEqual(out.returncode, 0, out.stderr)
        rows = (self.e.state_dir / "ci-seen-failures-7.tsv").read_text().splitlines()
        self.assertEqual(len(rows), 2, rows)  # cached rows are not appended again
        self.assertEqual((self.e.state_dir / "ci-main-7.pipeline").read_text().strip(), "50")

    def test_snapshot_labels_a_failure_main_shares(self):
        failed = {"name": "t", "stage": "test", "status": "failed", "allow_failure": False, "web_url": "u", "coverage": None}
        (self.e.fake / "mainpipes.json").write_text(json.dumps([{"id": 50}]))
        self.e.set_jobs([{**failed, "id": 5}], {5: "--- FAIL: TestBroken (0.10s)\n"}, pipe_id=1)
        self.e.set_jobs([{**failed, "id": 6}], {6: "--- FAIL: TestBroken (0.10s)\n"}, pipe_id=50)
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["pipeline"]["failed_jobs"][0]["shared_with"], [0])

    def test_snapshot_handles_discussions_larger_than_an_argument(self):
        big = [discussion(i) for i in range(1, 100)]
        for d in big:
            d["notes"][0]["body"] = "x" * 15000
        self.e.set(mr(), big)
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(json.loads(out.stdout)["threads"]["new_notes"]), 99)

    def test_snapshot_confirms_unknown_conflicts_with_merge_tree(self):
        repo, _, head, _, tip = conflict_repo(self.e.root)
        self.e.set_branch_tip(tip)
        self.e.set(mr(has_conflicts=None, sha=head), [discussion(10)])
        out = self.e.run("mr-snapshot.sh", "42", cwd=str(repo))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIs(json.loads(out.stdout)["mr"]["has_conflicts"], True)

    def test_snapshot_errors_on_a_repeated_discussion_page(self):
        page = [discussion(i) for i in range(1, 101)]
        self.e.set_pages([page, page])
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 1)
        self.assertIn("repeated", out.stdout)

    def test_snapshot_errors_on_a_malformed_discussion_page(self):
        self.e.set_pages([[discussion(i) for i in range(1, 101)]])
        (self.e.fake / "discussions2.json").write_text("null")
        out = self.e.run("mr-snapshot.sh", "42")
        self.assertEqual(out.returncode, 1)
        self.assertIn("malformed", out.stdout)

    def test_a_polling_waiter_keeps_a_watch_from_counting_as_stale(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 7200))
        self.e.state(checked_at=old, watched_by={"name": "mr-42-monitor"})
        self.assertIn('"loop":"stale"', self.e.run("stale-watches.sh").stdout)
        (self.e.state_dir / "7-42.waiting").touch()
        self.assertEqual(self.e.run("stale-watches.sh").stdout, "")


class ConflictSweepTest(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def sweep(self, cwd, **env):
        out = self.e.run("conflict-sweep.sh", "sam", cwd=str(cwd), **env)
        return out.returncode, out.stdout

    def openmr(self, iid, title, **kw):
        return {"iid": iid, "title": title, "has_conflicts": True, "target_branch": "main", "sha": "head", **kw}

    def test_reports_conflicts_outside_a_checkout(self):
        self.e.set_openmrs([self.openmr(7, "broken"),
                            self.openmr(8, "fine", has_conflicts=False)])
        code, out = self.sweep(self.e.root, CONFLICT_SWEEP_PROJECT="7")
        self.assertEqual(code, 1)
        self.assertIn("REPORTED !7 broken", out)
        self.assertNotIn("!8", out)

    def test_clean_when_nothing_conflicts(self):
        self.e.set_openmrs([self.openmr(8, "fine", has_conflicts=False)])
        self.assertEqual(self.sweep(self.e.root, CONFLICT_SWEEP_PROJECT="7"), (0, ""))

    def test_needs_a_project_outside_a_checkout(self):
        self.assertEqual(self.sweep(self.e.root)[0], 2)

    def test_confirms_with_merge_tree_inside_a_checkout(self):
        repo, _, head, clean_head, target_tip = conflict_repo(self.e.root)
        self.e.set_branch_tip(target_tip)
        self.e.set_openmrs([
            {"iid": 7, "title": "broken", "has_conflicts": True, "target_branch": "main",
             "sha": head},
            {"iid": 8, "title": "stale flag", "has_conflicts": True, "target_branch": "main",
             "sha": clean_head}])
        code, out = self.sweep(repo)
        self.assertEqual(code, 1)
        self.assertIn("CONFLICT !7 broken", out)
        self.assertIn("clean (forge flag stale) !8 stale flag", out)


if __name__ == "__main__":
    unittest.main()
