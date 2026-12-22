"""Find and remove worktrees that hold nothing: clean, merged into the default branch, idle and unused."""
import os
import subprocess
import time
from pathlib import Path

from . import core
from .interface import SessionError

IDLE_HOURS = 24
# The only ignored files a removal may delete: `git worktree remove` drops ignored files without a word.
REBUILT_DIRS = {"node_modules", ".venv", ".next", ".turbo", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
REBUILT_FILES = {".DS_Store"}


def dirs_in_use() -> set[str] | None:
    """Working directories of this user's running processes; None when they can't be read."""
    try:
        proc = subprocess.run(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fn"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = {os.path.realpath(line[1:]) for line in proc.stdout.splitlines() if line.startswith("n")}
    return found or None


def parse(porcelain: str) -> list[dict]:
    """`git worktree list --porcelain` as one dict per checkout; the first entry is the main one."""
    trees = []
    for block in porcelain.replace("\r\n", "\n").strip().split("\n\n"):
        tree = {}
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            tree[key] = value or True
        if tree:
            trees.append(tree)
    return trees


def default_ref(cwd: str, git) -> str:
    """The remote's default branch, e.g. origin/main."""
    try:
        return git(["-C", cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"]).strip()
    except SessionError:
        return "origin/main"


def last_activity(path: str, git) -> float:
    """When HEAD last moved in this worktree (creation, commit, checkout, reset)."""
    git_dir = Path(git(["-C", path, "rev-parse", "--absolute-git-dir"]).strip())
    return max(p.stat().st_mtime for p in (git_dir / "logs" / "HEAD", git_dir / "HEAD") if p.exists())


def ignored_file(path: str, git) -> str | None:
    """The first ignored file that isn't known to be rebuildable."""
    for name in git(["-C", path, "ls-files", "-z", "--others", "--ignored", "--exclude-standard"]).split("\0"):
        parts = Path(name).parts
        if name and not REBUILT_DIRS & set(parts[:-1]) and parts[-1] not in REBUILT_FILES:
            return name
    return None


def reason_to_keep(tree: dict, target: str, in_use: set[str], idle_hours: float, git, now: float) -> str | None:
    """Why this worktree must stay, or None when removing it loses nothing."""
    path = tree["worktree"]
    if "locked" in tree:
        return "locked"
    if "prunable" in tree or not Path(path).is_dir():
        return "folder missing (git worktree prune)"
    if tree.get("branch") == "refs/heads/" + target.split("/", 1)[1]:
        return "default branch"
    root = os.path.realpath(path)
    if any(d == root or d.startswith(root + os.sep) for d in in_use):
        return "a running process is in it"
    changed = git(["-C", path, "status", "--porcelain"]).splitlines()
    if changed:
        return f"{len(changed)} uncommitted or untracked files"
    if git(["-C", path, "rev-list", "--count", f"{target}..HEAD"]).strip() != "0":
        return f"commits not in {target}"
    idle = (now - last_activity(path, git)) / 3600
    if idle < idle_hours:
        return f"active {idle:.0f} h ago"
    lost = ignored_file(path, git)
    return f"ignored file would be lost: {lost}" if lost else None


def clean(cwd: str, apply: bool = False, idle_hours: float = IDLE_HOURS, git=None, in_use=dirs_in_use, now=None) -> dict:
    """List worktrees that hold nothing and, with apply, remove them; branches are always kept."""
    git = git or core.run_git
    using = in_use()
    if using is None:
        raise SessionError("can't tell which folders running processes use (lsof failed); not removing anything")
    git(["-C", cwd, "fetch", "--quiet", "origin"])
    target = default_ref(cwd, git)
    trees = parse(git(["-C", cwd, "worktree", "list", "--porcelain"]))
    out = {"target": target, "removed" if apply else "removable": [], "kept": []}
    for tree in trees[1:]:
        path, branch = tree["worktree"], str(tree.get("branch", "detached")).removeprefix("refs/heads/")
        try:
            why = reason_to_keep(tree, target, using, idle_hours, git, now or time.time())
            if why is None and apply:
                git(["-C", cwd, "worktree", "remove", path])
        except (SessionError, OSError, ValueError) as err:
            why = f"could not check or remove: {err}"
        row = {"path": path, "branch": branch}
        if why:
            out["kept"].append({**row, "why": why})
        else:
            out["removed" if apply else "removable"].append(row)
    return out
