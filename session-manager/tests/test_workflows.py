import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from session_manager import cli, workflows  # noqa: E402
from session_manager.backends import t3  # noqa: E402
from session_manager.backends.t3 import cli_path  # noqa: E402
from session_manager.workflows import Refused  # noqa: E402

ASKED = [{"runId": "r1", "name": "merge", "request": {
    "title": "Ship it?", "choices": ["Merge", "Leave it"], "choiceDetails": [{"value": "Leave it", "requireReason": True}]}}]


class FakeT3:
    """Records t3 commands and answers them with one open question on run r1."""

    def __init__(self, said="Delivered.\n", status="paused", after="running"):
        self.calls, self.said, self.status, self.after = [], said, status, after

    def __call__(self, args, want_json=True, notes=False):
        self.calls.append(args)
        if args[1] == "questions":
            return ASKED
        if args[1] == "show":
            return {"run": {"runId": args[2], "status": self.status}}
        return self.said if args[1] == "signal" else {"run": {"runId": "r1", "status": self.after}}

    def sent(self, op):
        return [c for c in self.calls if c[1] == op]


class AnswerTest(unittest.TestCase):
    def test_an_open_question_gets_one_of_its_own_answers(self):
        fake = FakeT3()
        self.assertTrue(workflows.answer("r1", "merge", "Leave it", " too early ", fake)["delivered"])
        [signal] = fake.sent("signal")
        self.assertEqual(json.loads(signal[2]), {"choice": "Leave it", "reason": "too early"})
        self.assertEqual(signal[3:], ["--run", "r1", "--wait", "merge", "--id", "answer/r1/merge"])

    def test_nothing_is_sent_when_the_answer_does_not_fit(self):
        for run_id, question, choice, says in (("r2", "merge", "Merge", "no open question"), ("r1", "push", "Merge", "no open question"),
                                               ("r1", "merge", "Yes", "not one of the answers: Merge, Leave it"), ("r1", "merge", "Leave it", "needs a reason")):
            fake = FakeT3()
            with self.assertRaisesRegex(Refused, says):
                workflows.answer(run_id, question, choice, " ", fake)
            self.assertEqual(fake.sent("signal"), [])

    def test_an_answer_nobody_waits_for_is_not_reported_as_delivered(self):
        with self.assertRaisesRegex(Refused, "stopped waiting"):
            workflows.answer("r1", "merge", "Merge", "", FakeT3(said="Kept until a run waits for it.\n"))


class RunTest(unittest.TestCase):
    def test_only_a_paused_run_is_tried_again(self):
        fake = FakeT3()
        self.assertEqual(workflows.resume("r1", fake), {"run": "r1", "status": "running"})
        self.assertEqual(len(fake.sent("resume")), 1)
        fake = FakeT3(status="waiting")
        with self.assertRaisesRegex(Refused, "is waiting, not paused"):
            workflows.resume("r1", fake)
        self.assertEqual(fake.sent("resume"), [])

    def test_a_run_that_ended_first_is_not_reported_as_cancelled(self):
        self.assertEqual(workflows.cancel("r1", "old", FakeT3(after="cancelled")), {"run": "r1", "status": "cancelled"})
        with self.assertRaisesRegex(Refused, "is completed, nothing to cancel"):
            workflows.cancel("r1", "old", FakeT3(after="completed"))

    def test_the_command_line_reaches_the_run(self):
        def said(*argv):
            return workflows.dispatch(cli.parse_args(["workflow", *argv]), FakeT3())
        self.assertEqual(said("show", "r1")["run"]["runId"], "r1")
        self.assertEqual(said("answer", "--reason=-no", "--", "r1", "merge", "Leave it")["choice"], "Leave it")
        self.assertEqual(said("resume", "r1"), {"run": "r1", "status": "running"})

    def test_the_command_line_passes_everything_on(self):
        fake = FakeT3(after="cancelled")
        for argv in (["start", "tidy", "--key", "k1", "--input", '{"a": 1}'], ["list", "--status", "paused", "--limit", "5", "--before", "r0"],
                     ["questions", "--kind", "ready"], ["cancel", "r1", "--reason", "old"]):
            workflows.dispatch(cli.parse_args(["workflow", *argv]), fake)
        self.assertEqual(fake.calls, [["workflow", "start", "tidy", "--key", "k1", "--input", '{"a": 1}', "--json"],
                                      ["workflow", "list", "--limit", "5", "--status", "paused", "--before", "r0", "--json"],
                                      ["workflow", "questions", "--kind", "ready", "--json"],
                                      ["workflow", "cancel", "r1", "--reason", "old", "--json"]])

    def test_a_refusal_can_be_told_from_a_failure_and_needs_no_session(self):
        def main(error):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(workflows, "dispatch", side_effect=error), contextlib.redirect_stderr(out):
                self.assertEqual(cli.main(["workflow", "questions"]), 1)
            return json.loads(out.getvalue())
        self.assertEqual(main(Refused("answered")), {"error": "answered", "refused": True})
        self.assertEqual(main(cli.SessionError("away")), {"error": "away"})


class CommandTest(unittest.TestCase):
    def ask(self, script, **kwargs):
        path = Path(tempfile.mkdtemp()) / "t3"
        if script:
            path.write_text(f"#!/bin/sh\n{script}\n")
            path.chmod(0o755)
        with mock.patch.dict(os.environ, {"T3CODE_CLI_PATH": str(path)}), mock.patch.object(t3, "COMMAND_SECONDS", 1):
            return t3.run(["workflow", "list"], **kwargs)

    def test_a_t3_that_does_not_answer_is_a_plain_error(self):
        for script, says in ((None, "could not run"), ("echo hello", "not JSON: hello"), ("exec sleep 5", "may still have gone through")):
            with self.assertRaisesRegex(cli.SessionError, says):
                self.ask(script)

    def test_what_t3_says_beside_a_list_is_shown(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(self.ask("echo 'More runs follow' >&2; echo '[]'", notes=True), [])
        self.assertEqual(out.getvalue(), "More runs follow\n")


class CliPathTest(unittest.TestCase):
    def test_t3_is_found_on_the_path_when_it_is_not_in_its_own_folder(self):
        home = Path(tempfile.mkdtemp())
        (home / "t3").touch(mode=0o755)
        with mock.patch.dict(os.environ, {"HOME": str(home), "PATH": str(home)}, clear=True):
            self.assertEqual(cli_path(), str(home / "t3"))
            (home / ".t3/bin").mkdir(parents=True)
            (home / ".t3/bin/t3").touch()
            self.assertEqual(cli_path(), str(home / ".t3/bin/t3"))


if __name__ == "__main__":
    unittest.main()
