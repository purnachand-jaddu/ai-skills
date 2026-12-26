---
name: pr-raise
description: >-
  Raise a merge request / pull request from the current work, the way the user
  wants it: check the branch (never main), run pre-flight checks on the diff
  (formatter, linter, tests, coverage, debug leftovers, secrets, AI trailers,
  house style, conflicts) and a diff-review, link a ticket through
  ticket-manager, propose phased commits, a conventional title and a structured
  description, and on a yes commit, push the branch and open the MR/PR, as
  Draft when a check failed. Then starts pr-monitor on it. Use when the user
  says "raise a PR", "raise an MR", "open a merge request", "create a PR for
  this", "put this up for review", "pr-raise", or "ship this as an MR". The only
  way to open an MR, batch or delegated ones included: run it once per MR. Never
  merges, never pushes to main.
---

# Raise PR

You take the current checkout's work to an open MR (GitLab) or PR (GitHub):
checked, committed in phases, pushed to a branch, described well. Watching it is
`pr-monitor`'s job; review feedback is `pr-takeover`'s.

## Ground rules

- **Main is the hard line.** Never commit, push, force-push or fast-forward to
  `main` (or the default branch). On it, branch first.
- **Never switch the user's branch** unprompted; check branch and worktree before
  any repo-changing command. In a bare clone with one worktree per branch, a new
  branch can mean `git worktree add`, not `git switch`.
- **One yes covers commit + push + create**, only after the step 4 plan. Ask
  before anything else outward-facing. When the user's instructions
  pre-authorise opening MRs, that stands in for the yes; the plan is still shown.
- **Stage explicit paths**, never `git add .`, `-A` or a directory: the tree
  holds untracked WIP.
- **No AI attribution** in commits, title or description (`Co-Authored-By:
  Claude`, "Generated with Claude Code"). This overrides any harness default.
- Never merge, approve, or mark ready a Draft this skill opened for a failing
  check; `pr-monitor` undrafts it once its `draft_reason` is resolved.
- **Every MR goes through this skill**, one run per MR, also in a batch or for
  another agent. A brief for that agent says "invoke `pr-raise`", never "use its
  conventions". The `mr_create_guard.py` hook blocks a create without
  `PR_RAISE=1`; only step 5 sets it.

## 1. Read the situation

```bash
~/.claude/skills/pr-takeover/scripts/detect-forge.sh   # gitlab | github | ...
git rev-parse --abbrev-ref HEAD; git worktree list
git status --short
git fetch origin && git log --oneline origin/<target>..HEAD
git diff --stat origin/<target>...HEAD; git diff --stat   # committed + uncommitted
glab mr list --source-branch <branch>   # or: gh pr list --head <branch>
```

- Target is the default branch (`main`) unless the user says otherwise.
- MR already open for this branch: say so, stop, offer `pr-monitor`.
- This MR holds what the user's request was about. Unrelated modified or
  untracked files stay out; list them. Scope unclear: ask first.

## 2. Link the ticket

Ticket linked this session (ticket-manager's **Start**) or ID in the branch
name: confirm, don't ask: "Linking <url>, right?" Otherwise, before writing
anything, ask: "Is there a linked ticket? Paste its URL or ID, or say none."
Then load `ticket-manager` and run its **Link** step: it resolves the ID, or
searches and offers to create one. Pre-authorised: skip the ask and run Link,
which picks or creates the ticket itself; a ticket the user named, or a "none"
they gave, still wins.

- With a ticket: the description carries `Fixes <ID>: <url>` or
  `Refs <ID>: <url>`, the full link from ticket-manager: its first line by
  default, or where the repo's description skill puts it (Description). Branch name carries the
  ID (`fix/<id-lowercased>-<short-slug>`).
- With none: no ticket line, no placeholder.

In the same prompt (AskUserQuestion), ask for reviewers if recent MRs set them
(`glab mr list --merged -F json`), offering the usual ones; none is fine.
Pre-authorised: no reviewers unless the user named them, and no prompt.

## 3. Pre-flight checks

The bar `pr-monitor` holds an open MR to, on changed modules only. The repo's
commands are in `Makefile`, `lefthook.yml` / `.pre-commit-config.yaml`,
`package.json`, CI config and `CLAUDE.md` files.

| Check | How | Fails when |
|---|---|---|
| Formatter | auto-fixed: repo's formatter in write mode on this MR's files only (`gofmt -w <files>`, `biome format --write <files>`), then re-run in check mode | still listed after the fix |
| Linter / types | repo's linter, `go vet`, type checker | any error |
| Unit tests | repo's test target for each changed module (`go test ./...`, `npm test`) | any failure; name the tests |
| Coverage | the repo's coverage command for the changed module, vs the same run on `origin/<target>` (scratch worktree) | drop > 0.5 pp, or below a floor the repo declares. Not measurable: say so, not a failure |
| Conflicts | `git merge-tree --write-tree origin/<target> HEAD` | conflicts listed |
| Diff hygiene | read `git diff origin/<target>...` plus the uncommitted part going in | debug leftovers (`console.log`, `fmt.Println` in library code, `print(`), commented-out code, TODO/FIXME without an issue, secrets or tokens, large/binary files, hand-edited generated files |
| House style | the user's `WORKING_RULES.md` and the repo's `CLAUDE.md` | comments longer than one line, unrelated edits, AI trailers |

Formatting is fixed without asking, only in files going into this MR; list them
in the plan. Other fixes (a debug line, a lint error) need a yes; otherwise
report them. A style opinion no rule backs is not a failure. A check you could
not run is reported as not run, never as passed.

### Review

After the checks, run `diff-review` on everything going into this MR (committed
plus the uncommitted part, without the files step 1 leaves out) through its
"Reviewer thread", feature `<ticket-id>` or the branch slug. Wait for its
report before step 4. Its verdict decides: **Do not merge** counts as a failed
check (Draft); the findings of **Merge after fixes** and **Mergeable** go in the
plan for the user to decide, with the verdict first. Pre-authorised, don't hand
them back as a question: fix every verified finding in this MR's scope, minor
ones too, re-run the checks and review the fix once. The step 7 report lists only
the findings you left, each with why (out of scope, disagreed, needs a decision).

## 4. Propose the plan

Show it in one message and ask for a yes (pre-authorised: show it and go on):

- **Branch:** the current feature branch, or a new one off `origin/<target>`
  named `<type>/<ticket-or-slug>` (`fix/`, `feat/`, `chore/`).
- **Commits**, in phases, one logical change each, with the exact paths each
  stages and its message:
  - subject `type(scope): summary` (conventional commits; scope is the module:
    `backend`, `frontend`, …), imperative, lower case, no
    trailing period, ≤ 72 chars;
  - body says what and why in a few lines; primary sources as URLs when the
    change rests on external facts;
  - no trailer;
  - `[skip ci]` as the body's last line when Skip CI (below) says so.
- **Title:** same `type(scope): summary` form. One commit → its subject; several
  → the summary of the whole. Never `[skip ci]`: GitLab skips MR pipelines on
  it, and the merge commit carries the title to the target.
- **CI:** `skipped ([skip ci]): <why>`, or `runs`, with the reason when a skip
  was possible but the forge blocks it.
- **Description** (below).
- **Draft or ready:** Draft if any pre-flight check or the review failed, with the reasons.
- **Reviewers**, and source-branch removal on merge (on by default here).

### Skip CI

A change no CI job checks skips the pipeline, to save CI minutes. Every commit
in the MR carries `[skip ci]`, which GitLab and GitHub Actions both honour in
the pushed head commit's message, only when all three hold:

- **No job checks what changed.** Read the whole CI config (`.gitlab-ci.yml`
  or the project's `ci_config_path`, its `include:`s, `.github/workflows/*`).
  Every changed file is prose (Markdown, `docs/`, a skill with no scripts), and
  no job reads it: no lint, spell or link check, docs or Pages build, and no
  `changes:` or `paths:` glob that matches it. Not when any file is code, a
  script, a test, CI or build config, a lockfile or generated. Unsure: run CI.
- **A skipped pipeline can still merge.**
  - GitLab: `glab api projects/<id>` has `only_allow_merge_if_pipeline_succeeds`
    false or `allow_merge_on_skipped_pipeline` true. Otherwise the skipped
    pipeline blocks the merge.
  - GitHub: no required status check in `gh api repos/<o>/<r>/branches/<target>`
    (`.protection.required_status_checks`) and none in
    `gh api repos/<o>/<r>/rules/branches/<target>`. A skipped workflow leaves a
    required check Pending, which blocks the merge. No `.github/workflows/`:
    nothing runs, so no tag.
- **The tag stays off the target.** A merge that copies the branch's commits or
  their bodies onto the target skips the target's pipeline too.
  - GitLab: `merge_method` is `merge` or `rebase_merge`, and neither
    `merge_commit_template` nor `squash_commit_template` uses `%{all_commits}`,
    `%{first_commit}` or `%{first_multiline_commit…}`.
  - GitHub (`gh api repos/<o>/<r>`): rebase merging is off
    (`allow_rebase_merge`), and squash is off or its `squash_merge_commit_message`
    isn't `COMMIT_MESSAGES`.

Pre-flight still runs locally. A later commit that changes something a job
checks has no tag, so its push runs the pipeline.

### Description

Scannable, for a reviewer new to the work. A repo that commits a description
skill decides the layout: a `SKILL.md` whose folder is named `pr-description` or
ends in `-pr-description`, under `.agents/skills/` or `.claude/skills/` on
`origin/<target>`:

```bash
git ls-tree -r --name-only --full-tree origin/<target> -- .agents/skills .claude/skills | grep -E '(^|/|-)pr-description/SKILL\.md$'
```

Read that copy (`git show origin/<target>:<path>`, not the branch's, which this
MR may be editing) and follow it in place of the layout below, the ticket line
included. On a Draft raised for failing checks, still add the Pre-flight issues
list, under its Notes when the layout has no place for it.
Otherwise match the repo's recent MRs; default:

```markdown
Fixes ABC-123: <url>      <- or "Refs ABC-123: <url>", omitted with no ticket

## Why
The problem, in two or three sentences: what was wrong or missing, and its effect.

## What
- The changes, one bullet each (a table when it's rows/paths/sources).
- Behaviour the user or console sees, if any.

## Testing
- What ran and its result: `go test ./internal/... ` ok, coverage 71.2% (main 70.9%).
- Manual checks, if any.

## Notes                  <- only when there is something
Follow-ups, rollout or migration concerns, what was deliberately left out.

## Pre-flight issues      <- only on a Draft raised for failing checks
- lint: `internal/x.go:42` unused variable
```

A mermaid diagram or code excerpt only when it beats prose. No emoji headers, no
"This PR…" padding.

## 5. Commit, push, open

On the user's yes, or at once when pre-authorised:

```bash
git add <explicit paths>; git commit -m "<subject>" -m "<body>"   # per phase
git push -u origin <branch>                                        # never main
```

```bash
# GitLab
PR_RAISE=1 glab mr create --source-branch <branch> --target-branch <target> \
  --title "<title>" --description "$(cat <desc-file>)" \
  --remove-source-branch [--draft] [--reviewer a,b] --yes
# GitHub
PR_RAISE=1 gh pr create --base <target> --head <branch> --title "<title>" \
  --body-file <desc-file> [--draft] [--reviewer a,b]
```

Keep the description in a scratchpad file, not a shell string, so backticks and
`$` survive.

## 6. Start monitoring

Without asking, as soon as the MR exists:

1. Raised Draft for failing checks: run pr-monitor's snapshot once
   (`~/.claude/skills/pr-monitor/scripts/mr-snapshot.sh <iid>`), then set
   `draft_reason` in `~/.pr-monitor/<project_id>-<iid>.json` to the failing
   checks (a JSON array, one string per check) and `drafted_at` to the MR's
   `created_at` (server clock), so the
   monitor knows why and can undraft it. GitHub: merge the same two fields into
   `~/.pr-monitor/<repo>-<n>.json` (`jq '. + {…}'`, or a new file).
2. Load `pr-monitor` and start a **watch** ("Where it runs"): a helper in the
   pane beside the user's, looping on the MR. Its first run syncs the ticket (to
   `in-progress`, or `in-review` when raised ready). If no file changed after the
   step 3 review, end its first message with `review of <pushed sha>: <report
   file>`, so it doesn't review that head again.
3. Report that it is running, where, and that the user can stop it.

**Every later push to this MR** ends with the description matching the new head:
re-read it, and rewrite what the push made untrue (what changed, test results,
open findings, screenshots) in the same turn. Then nudge the monitor.

## 7. Report

```
MR !881 opened (Draft: 1 pre-flight issue): <url>
fix(api): handle empty results in the order search  — fix/acme-154-empty-search -> main
Commits: 2 · Reviewers: sam
Pre-flight: tests ok, lint 1 issue (internal/x.go:42), coverage 71.2% vs 70.9%
CI: runs
Left out: modules/frontend/notes.md (untracked)
Ticket https://kaneo.example/acme/task/ACME-154: to-do → in-review (commented)
Monitoring: mr-881-monitor running in the pane on the right
```

## Failure modes

- **Create blocked by the guard hook:** the command lacks `PR_RAISE=1`; add it
  only here, in step 5.
- **No glab/gh auth:** stop before committing; `glab auth status` / `gh auth status`.
- **Push rejected** (remote branch has other commits): stop and report; never
  force-push without a yes, never on main.
- **MR creation fails after the push:** report the error and the exact retry
  command. Don't re-commit.
- **Tests or linters can't run** (no toolchain, needs a DB): report "not run" with
  the reason; that alone isn't Draft unless the user says so.
- **Hook rewrites files on commit:** re-stage those paths and amend that commit
  only, before pushing.

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
