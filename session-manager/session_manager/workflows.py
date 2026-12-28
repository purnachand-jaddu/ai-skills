"""T3 Code's durable workflow runs: start one, see what waits, answer, try again. Works outside a T3 thread too."""
import json

from .backends.t3 import run as t3
from .interface import SessionError


class Refused(SessionError):
    """The request no longer fits the run, so it changed nothing."""


def start(name: str, key: str, given: str, run=t3) -> dict:
    """Start a run; the same key again is the same run."""
    return run(["workflow", "start", name, "--key", key, "--input", given, "--json"])


def listed(status: str | None, limit: int, before: str | None = None, run=t3) -> list[dict]:
    """One page of runs, newest first; t3 says on stderr when more follow."""
    return run(["workflow", "list", "--limit", str(limit), *(["--status", status] if status else []),
                *(["--before", before] if before else []), "--json"], notes=True)


def show(run_id: str, run=t3) -> dict:
    return run(["workflow", "show", run_id, "--json"])


def questions(kind: str | None = None, run=t3) -> list[dict]:
    """The questions that wait for the user."""
    return run(["workflow", "questions", *([f"--kind={kind}"] if kind else []), "--json"])


def answer(run_id: str, question: str, choice: str, reason: str, run=t3) -> dict:
    """Answer an open question with one of its own choices."""
    asked = next((q for q in questions(run=run) if q["runId"] == run_id and q["name"] == question), None)
    if asked is None:
        raise Refused(f"run {run_id} has no open question {question!r}: it was answered or no longer applies")
    request = asked["request"]
    if choice not in request["choices"]:
        raise Refused(f"{choice!r} is not one of the answers: {', '.join(request['choices'])}")
    if not reason.strip() and any(d["value"] == choice and d.get("requireReason") for d in request.get("choiceDetails", [])):
        raise Refused(f"{choice!r} needs a reason")
    value = {"choice": choice, **({"reason": reason.strip()} if reason.strip() else {})}
    # A fixed id makes a repeated answer the same answer.
    said = run(["workflow", "signal", json.dumps(value), "--run", run_id, "--wait", question,
                "--id", f"answer/{run_id}/{question}"], want_json=False)
    if not said.startswith("Delivered"):
        raise Refused(f"run {run_id} stopped waiting for {question!r}: {said.strip()}")
    return {"run": run_id, "question": question, "choice": choice, "delivered": True}


def resume(run_id: str, run=t3) -> dict:
    """Try the failed step of a paused run again."""
    status = show(run_id, run)["run"]["status"]
    if status != "paused":
        raise Refused(f"run {run_id} is {status}, not paused")
    return {"run": run_id, "status": run(["workflow", "resume", run_id, "--json"])["run"]["status"]}


def cancel(run_id: str, reason: str, run=t3) -> dict:
    # t3 also exits 0 when the run had already ended.
    status = run(["workflow", "cancel", run_id, f"--reason={reason}", "--json"])["run"]["status"]
    if status != "cancelled":
        raise Refused(f"run {run_id} is {status}, nothing to cancel")
    return {"run": run_id, "status": status}


def add_parser(sub) -> None:
    ops = sub.add_parser("workflow", help="T3 Code's durable workflow runs").add_subparsers(dest="workflow_op", required=True)
    s = ops.add_parser("start")
    s.add_argument("name")
    s.add_argument("--key", required=True, help="the same key again is the same run")
    s.add_argument("--input", default="{}", help="the run's payload, as JSON")
    ls = ops.add_parser("list")
    ls.add_argument("--status", choices=["running", "waiting", "paused", "completed", "stopped", "skipped", "cancelled"])
    ls.add_argument("--limit", type=int, default=50, help="at most 500")
    ls.add_argument("--before", help="the last run id of the page before")
    ops.add_parser("show").add_argument("run")
    ops.add_parser("questions").add_argument("--kind")
    a = ops.add_parser("answer")
    a.add_argument("run")
    a.add_argument("question")
    a.add_argument("choice")
    a.add_argument("--reason", default="")
    ops.add_parser("resume").add_argument("run")
    c = ops.add_parser("cancel")
    c.add_argument("run")
    c.add_argument("--reason", required=True)


def dispatch(args, run=t3):
    if args.workflow_op == "start":
        return start(args.name, args.key, args.input, run)
    if args.workflow_op == "list":
        return listed(args.status, args.limit, args.before, run)
    if args.workflow_op == "show":
        return show(args.run, run)
    if args.workflow_op == "questions":
        return questions(args.kind, run)
    if args.workflow_op == "answer":
        return answer(args.run, args.question, args.choice, args.reason, run)
    if args.workflow_op == "resume":
        return resume(args.run, run)
    return cancel(args.run, args.reason, run)
