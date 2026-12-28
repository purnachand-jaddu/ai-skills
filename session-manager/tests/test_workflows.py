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
from session_manager.backends.t3 import cli_path  # noqa: E402
from session_manager.workflows import Refused  # noqa: E402

ASKED = [{"runId": "r1", "name": "merge", "request": {
    "title": "Ship it?", "choices": ["Merge", "Leave it"], "choiceDetails": [{"value": "Leave it", "requireReason": True}]}}]


class FakeT3:
    """Records t3 commands and answers them with one open question on run r1."""

    def __init__(self, said="Delivered.\n", status="paused"):
        self.calls, self.said, self.status = [], said, status

    def __call__(self, args, want_json=True):
        self.calls.append(args)
        if args[1] == "questions":
            return ASKED
        if args[1] == "show":
            return {"run": {"runId": args[2], "status": self.status}}
        return self.said if args[1] == "signal" else {"runId": "r1"}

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
        workflows.resume("r1", fake)
        self.assertEqual(len(fake.sent("resume")), 1)
        fake = FakeT3(status="waiting")
        with self.assertRaisesRegex(Refused, "is waiting, not paused"):
            workflows.resume("r1", fake)
        self.assertEqual(fake.sent("resume"), [])

    def test_the_command_line_passes_everything_on(self):
        fake = FakeT3()
        for argv in (["start", "tidy", "--key", "k1", "--input", '{"a": 1}'], ["list", "--status", "paused", "--limit", "5"],
                     ["questions", "--kind", "ready"], ["cancel", "r1", "--reason", "old"]):
            workflows.dispatch(cli.parse_args(["workflow", *argv]), fake)
        self.assertEqual(fake.calls, [["workflow", "start", "tidy", "--key", "k1", "--input", '{"a": 1}', "--json"],
                                      ["workflow", "list", "--limit", "5", "--status", "paused", "--json"],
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
