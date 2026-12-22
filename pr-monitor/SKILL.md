---
name: pr-monitor
description: >-
  Watch an open merge request / pull request and keep it from being merged
  while it has real problems: new review comments and unresolved threads, CI
  pipeline status and failed jobs, unit test results, code coverage against the
  target branch, merge conflicts, and a diff-review of each new head
  (repo checks, cleanliness, and the adversarial review lenses). Each
  signal is verified before it counts; when a valid issue is found the MR/PR is
  marked Draft so it cannot be merged (and ready again once resolved), and the
  user gets a short report. Keeps
  the linked ticket's status in step through ticket-manager (in-progress,
  in-review, done on merge to main). Started automatically by pr-raise and
  pr-takeover. Watches run in their own helper agent beside the user's
  session (session-manager), messaging the session only on events; batches a
  reviewer's comments and offers a pr-takeover handoff. Merges the target in on
  its own when it conflicts simply or overlaps the MR (a merge commit, no force push),
  and retargets a stacked MR whose parent merged; on request, syncs
  the branch with main (rebase, conflicts, stacked MRs) and cleans up after a merge.
  Use when the user says "monitor this PR", "watch MR 858", "keep an eye on the
  PR", "pr-monitor", "tell me if CI or review comments need attention", "rebase
  with main", "pull changes from main", "fix the merge conflicts", "first MR is
  merged, update the second", "this is merged, remove the worktree", or runs it
  to poll an MR. Never merges, resolves threads or replies; pushes only a
  feature branch: a merge of the target, or a sync when asked.
---

# Monitor PR

You gate a merge request (GitLab) or pull request (GitHub): report what changed,
judge whether each signal is a real problem, and if any is, mark it **Draft** so
nobody merges it by accident; once what you drafted it for is resolved, mark it
ready again. Fixing is `pr-takeover`'s job.

## Where it runs

- **One check** ("check MR 881 now"): here, in the calling session.
- **A watch** ("monitor this PR", or started by `pr-raise` / `pr-takeover`): in a
  **monitor helper**, so polling never fills the user's session. Load
  `session-manager` and `start` one:
  - name `mr-<iid>-monitor`, role `monitor`, agent `claude-haiku` (Haiku: a
    watch is mostly polling; each new head's review still runs on `claude` in
    diff-review's reviewer), labels
    `pair.feature=mr-<iid>`, cwd the repo checkout (a trusted folder, or the
    first message never arrives);
  - first message: `/pr-monitor <mr-url> — monitor tick: you are the monitor helper; run a check now, then wait for the next change; report events to <session-manager self()>; answer user questions on what from the code, forward why to the caller`;
  - one monitor per MR: if `status(mr-<iid>)` shows `mr-<iid>-monitor` live,
    reuse it and say so;
  - first run "Catch-up" below, so an MR that merged while nothing watched it
    is closed out;
  - run Catch-up again on every event from a monitor and when you resume after
    a restart, and "Close-out" as soon as you learn an MR of yours merged or
    closed, from any source;
  - on a `reviewed` event, update the description's review line (where it
    reports diff-review's verdict: the repo description skill's review row, or
    the Testing line on the review) to that head in the same turn (a yes first,
    unless editing the description is pre-authorised);
  - after each push to the MR, re-read the whole description, not only that
    line, and rewrite what the push made untrue in the same turn (same yes rule);
  - whenever you mention an MR that is Draft, say why and who moves next, in
    the "Draft line" form (Report);
  - a `mr-<iid> question from the user:` message is not an event: answer the
    user from what you know of why the code changed (didn't write it: say so,
    and point to the MR description or its author), and always send it back with
    `$SM delegate` as `mr-<iid> answer: <text>`, so the user sees it in the
    thread where they asked;
  - it is a child of the calling session and ends with it.
- **When you are the monitor helper** (your first message says so): every
  tick, waiter exit and nudge is a check, never an echo to ignore: run the
  snapshot first, and end the turn by starting the waiter (see "Watching over
  time") unless the MR merged or closed. A turn that ends with no waiter
  running ends the watch until the heartbeat resends the tick. On
  your first run, set `watched_by` in the state file to `{name, thread, caller,
  cwd, url}` (your name, your `$SM self` address on t3 and none elsewhere, the
  caller's address from your first message, the repo checkout, the MR URL); on t3, also call
  `watch_pull_request` with the MR URL, and
  `unwatch_pull_request` when you stop the loop. Runs are silent in your pane; send the caller (session-manager `report_command`) only
  these events, one line each, prefixed `mr-<iid> event:`, plus forwarded user
  questions (below)
  - drafted (with the reasons), undrafted (`mr-<iid> event: undrafted
    (<why>)`), or stays Draft only for what doesn't draft (a Should fix, a
    flake), once per head and set of reason kinds (`stays_draft_sent: {sha,
    kinds}`, kinds sorted from `should_fix`, `flake`, `no_drafted_at`,
    `drafted_by_hand`; a plain sha string is the older head-only form):
    `mr-<iid> event: stays Draft (<what>)`; see "Undrafting". Each of
    these but undrafted ends with the "Draft line" (Report);
  - a new head reviewed, unless the review drafted it (the drafted event says
    so): `mr-<iid> event: reviewed <sha>: <verdict>. Fixed: <titles> · Open:
    <titles>. Update the description's review line (<file>)`, Fixed being the
    last review's findings, matched by issue rather than wording, that this one
    no longer has;
  - a review batch settled (see "Peer review comments");
  - ticket moved;
  - the target merged in and pushed ("Merging in the target"), with the new
    head and what each hunk kept; or behind with overlap but not merged, and why;
  - conflicts that aren't simple: offer a sync;
  - parent MR merged: retargeted and the target merged in, or why not
    ("Stacked on a merged parent");
  - merged or closed (the final one); the caller runs "Close-out". Then set
    `final_event_at` in the state file, `unwatch_pull_request`, stop the
    loop, and on t3 settle your own thread as the turn's last call:
    `t3_thread_organize` (`settle`, no `threadId`; it applies when your turn
    ends). Cancelled or refused (a message arriving mid-turn cancels the call
    in flight): call it once more. The caller also settles and forgets you on
    this event (Close-out).
    A later tick with `final_event_at` set and the MR still merged or
    closed: send nothing, schedule nothing, settle again (a message
    un-settles the thread). A new watch's first tick on such an MR sends one
    `mr-<iid> event: already merged (<when>)` (or closed), then
    `unwatch_pull_request` and settles. Reopened (open now), or a new
    watch on an open MR whose state file has `closed_out` (the heartbeat
    skips those): delete `final_event_at` and `closed_out`, call
    `watch_pull_request` again and run the check;
  - stuck: auth failure, API errors on two runs in a row, or a blocked dialog.
  The calling session relays them; you never ask the user directly.
- **A `mr-<iid> nudge` from the caller** (a push; the caller sends it with
  `$SM delegate`, which on t3 queues behind a running turn; never steer into
  it, that cancels the monitor's call in flight): run a check now and start the
  new head's review without waiting for its pipeline. A review report it names
  for that sha counts as the review; read it instead of starting a reviewer. The
  same goes for one named in your first message (`review of <sha>: <file>`).
- **A question from the user in your thread:** answer "what" (what changed,
  which commit, CI status) from the code, the MR and your reports. Send "why"
  (intent, design) to the caller, who raised or took over the MR: `mr-<iid>
  question from the user: <question> (<file>, <commit>, <diff stat>)` through
  `report_command` (on t3 `t3 thread send <caller>`); tell the user it was
  forwarded, and never guess the author's reasons. A `mr-<iid> answer:` from
  the caller: show it to the user, forward nothing. Either way end the turn
  by starting the waiter again (it replaces the running one), or the watch
  ends. With `final_event_at` set the caller has let you go: don't forward;
  tell the user to ask in the caller's thread (`watched_by.caller`), then settle.

## Ground rules

- **The automatic writes are Draft, undrafting what this skill drafted, the
  ticket, and retargeting a stacked MR whose parent merged.** Drafting on a valid
  issue, "Undrafting", ticket-manager's status moves and comments, and that
  retarget are pre-authorised. Everything
  else outward-facing needs a yes: comments, replying to or resolving threads,
  retrying jobs, editing the description, labels, reviewers. When the user's
  instructions pre-authorise a retry, retry a failed job once per head
  (step 2, CI pipeline row).
- **Never** merge or approve, or push except a requested
  sync ("Syncing with main") or a merge commit of the target
  ("Merging in the target"). Never push to `main` or the target branch.
- **Undraft only what this skill or `pr-raise` drafted** (`draft_reason` set),
  and only as "Undrafting" says. An MR drafted by hand stays Draft until the
  user undrafts it or asks you to.
- **Verify before you count.** A comment, red job or coverage dip is a signal,
  not a verdict: read the code, the log, the numbers. Only a verified problem
  drafts the MR. Still unsure after reading (is the comment right, is the red
  job a flake): count it valid and say you weren't sure. A wrong Draft is
  undone; a missed one can merge.
- Read-only on the working tree unless asked for fixes: run checks in the
  existing checkout or a scratch worktree, never switch the user's branch.

## 1. Snapshot

GitLab (from the repo, or pass a number/URL):

```bash
~/.claude/skills/pr-monitor/scripts/mr-snapshot.sh [<iid>|<url>]
```

It prints one JSON digest: MR state (draft, conflicts, merge status, sha),
unresolved threads and new notes, head pipeline status, failed and running jobs,
unit-test summary, coverage and target coverage. Discussions are fetched on all
pages (100/page, deduped by id; a repeated or malformed page, or 21 full pages,
errors instead of truncating). When the forge does not say, `mr.has_conflicts`
comes from `git merge-tree` inside a checkout, else it is `null`, never `false`. Each failed job carries `tests` (failing test names
from its trace, cached per project and job id in
`~/.pr-monitor/ci-seen-failures-<project>.tsv`; the target branch's latest
pipeline seeds iid `0`, so `shared_with: [0]` means main already fails it) and
`shared_with` (other MR iids whose jobs failed the same test in the last 72h,
by real job finish time): a triage label for a likely flake or already-broken
main, never a verdict on its own. It knows only MRs snapshotted on this machine
and the target branch, so an empty `shared_with` means unknown, not unique.
Failed bridge jobs are followed into their child pipelines;
`pipeline.jobs_incomplete` says a jobs fetch failed or a page was full, so the
list may miss jobs, and `pipeline.attribution_capped` that the 15-trace limit
left some jobs unlabelled until the next run. State lives in
`~/.pr-monitor/<project>-<iid>.json` (`PR_MONITOR_DIR` overrides);
`changed_since_last` says what is new. On GitHub, keep the same fields
(`draft_reason`, `review`, `watched_by`) in `~/.pr-monitor/<repo>-<n>.json`.

GitHub equivalents:

```bash
gh pr view <n> --json number,title,url,isDraft,state,mergeable,mergeStateStatus,headRefOid,reviewDecision,statusCheckRollup
gh pr checks <n>
gh api repos/{owner}/{repo}/pulls/<n>/comments      # inline review comments
gh api repos/{owner}/{repo}/issues/<n>/comments     # conversation comments
gh api graphql -f query='...reviewThreads{nodes{isResolved comments{nodes{body path line}}}}...'
```

## 2. Triage each signal

| Signal | Where | Counts as a valid issue when |
|---|---|---|
| **Review comments** | unresolved threads, new notes | Read the code at that path/line on the current head. Valid if true and unaddressed: a bug, a security or data-loss risk, a broken contract, a missing test the reviewer asked for, a request the author agreed to. Not valid: a nit the repo's rules don't back, an answered question, a comment on changed code, or a wrong claim (say why). |
| **CI pipeline** | `pipeline.status`, `failed_jobs` | A failed job with `allow_failure: false` on the head sha; read the log tail (`glab ci trace <job-id>` / `gh run view --log-failed`). A job whose `shared_with` is non-empty is likely a flake or broken main — still read its log before calling it one. A flake (network, runner, timeout with no code cause) is reported, not drafted; retry only with a yes, or when pre-authorised and the state file's `retried` (`{<job name>: <sha>}`) has no entry for that job on this head; retry only that job (`glab ci retry <job-id>`, `gh run rerun --job <job-id>`, never `--failed`) and record it; a second failure of that job on the same head is a valid issue (Draft), not retried. An old sha's pipeline doesn't count; wait for the current one. |
| **Unit tests** | `pipeline.tests` (GitLab test report), job logs | Any failed or errored test on the head sha. Name the tests. |
| **Coverage** | `pipeline.coverage` vs `pipeline.target_coverage` | Drop of more than 0.5 percentage points against the target, or below a floor the repo declares (Makefile, CI config, `CLAUDE.md`). None reported is not an issue; say it isn't measured. |
| **Merge conflicts** | `mr.has_conflicts`, `merge_status` | Conflicts with the target branch. |
| **Code review** | the MR diff, via `diff-review` in a fresh reviewer | Only when the head sha differs from `review.reviewed_sha` in the state file; see "Reviewing a new head". The report's verdict decides: **Do not merge** is a valid issue (Draft); **Merge after fixes** and **Mergeable** are reported, not drafted. |

Merge status alone (`not_approved`, waiting for review) is information, not an
issue.

### Reviewing a new head

Each new head gets a **fresh reviewer**: no bias from earlier reviews, and the
monitor's context stays small:

1. Run `diff-review` on `<sha>` against `origin/<target>`, through its
   "Reviewer thread": feature `mr-<iid>`, hidden, report file
   `~/.pr-monitor/<project>-<iid>-diff-<n>.md`. It starts the reviewer, verifies
   the findings and cleans up. A report whose Checks line lacks the repo review
   skills entry (diff-review step 2) is not a review of that head: don't record
   it or count it toward "Undrafting" until that step has run.
2. Record `review: {reviewed_sha, verdict, findings, file}` (the verdict line
   after verification, one-line titles) in the state file, so the next run on
   the same head repeats nothing. A `review` with no `verdict` (older state)
   counts as not reviewed.

One reviewer at a time: if the head moves during a review, let it finish, then
review the newest head, skipping those between.

A **one check** runs `diff-review` in the calling session directly; it has no
earlier reviews to be biased by.

## Peer review comments

A reviewer usually leaves several comments at once. Judge each, but tell the user
once:

1. **Triage each new note on arrival** (step 2's review row). A verified valid
   one drafts the MR at once: Draft doesn't wait.
2. **Hold the report until the batch settles:** no new note for 10 minutes, or
   the notes came as one submitted review (same author, same `created_at`
   minute). While open, check again in about 10 minutes; keep it in the state
   file as `review_batch: {since, authors, note_ids}`.
3. **When it settles,** write the verified list to
   `~/.pr-monitor/<project>-<iid>-review-<n>.md`: one line per comment with
   author, path:line, verdict (valid / not counted, with the reason) and the
   head sha checked. Then report once:

   ```
   mr-881 event: @sam left 6 comments: 4 valid, 2 not counted. Take over? ~/.pr-monitor/123-881-review-1.md
   ```

4. **Handoff.** On a yes, the **calling session** (not the monitor) loads
   `pr-takeover` with that file: it has the feature context and becomes the only
   agent pushing to the branch. The monitor keeps watching; it doesn't fix, reply
   or resolve.

## 3. Act

- **Conflicts with the target:** first try "Merging in the target". Pushed:
  the conflict is no longer an issue. Not simple: it is a valid issue, as below.
- **Any valid issue and the MR is not Draft:** mark it Draft, then record why.
  - GitLab: `glab mr update <iid> --draft`
  - GitHub: `gh pr ready <n> --undo`
  - Write the reasons into the state file's `draft_reason` (a JSON array, one
    string per issue) and `drafted_at`, so the next run knows this skill drafted
    it and why. `drafted_at` is that draft change's `created_at` copied
    verbatim, never the local clock:
    - GitLab: `glab api "projects/<pid>/merge_requests/<iid>/notes?sort=desc&order_by=created_at&per_page=100"`,
      the first system note "marked this merge request as **draft**";
    - GitHub: `gh api repos/{owner}/{repo}/issues/<n>/timeline --paginate`,
      the last `convert_to_draft` event.
- **Already Draft with `draft_reason`:** add this run's new valid issues to
  it, then check "Undrafting". Drafted by hand (no `draft_reason`): leave it.
- **Not Draft at the snapshot but `draft_reason` set:** someone undrafted it; move it to
  `undrafted: {at, sha, by: "user"}`, so a later hand Draft isn't taken for yours.
- **Undrafting.** Mark it ready yourself (`glab mr update <iid> --ready`,
  `gh pr ready <n>`) when all of these hold on the current head:
  - this run found no valid issue, and every `draft_reason` issue is verified
    resolved;
  - the latest `diff-review` is of this head (`review.reviewed_sha`) and its
    verdict is **Mergeable**;
  - the head pipeline passed, or the repo has no CI, or `[skip ci]` in the
    head's message skipped it and the MR's whole diff still meets pr-raise's
    Skip CI rules; none is running;
  - no conflicts, no unresolved valid thread, no review batch still open.

  Two things look like blockers and aren't:
  - an unresolved thread whose point you checked is fixed on this head: it is no
    longer valid, whoever has to click Resolve. One only answered, not fixed, still
    blocks until its author agrees: `next: confirm the answer (reviewer)`;
  - a job the CI config skips on Drafts: it can never pass here. Run its command
    locally on this head; passing counts, and the undrafted event names it.

  Just before, check two things:
  - Re-snapshot: same head (`review.reviewed_sha`), no new notes or threads,
    same pipeline status, no conflicts. Anything new: triage it and skip the
    undraft this run.
  - The latest draft change is yours: read it as when drafting (the
    snapshot drops system notes) and compare as instants, not strings. Made
    after `drafted_at`: the user drafted it by hand; move
    `draft_reason` to `undrafted: {at, sha, by: "user"}`, leave it Draft and
    send `stays Draft (drafted by hand at <time>)`. No `drafted_at` (older
    state): don't undraft; send `stays Draft (no drafted_at; undraft by hand)`
    once per head and reason kinds (`stays_draft_sent`). A string
    `draft_reason` (older state) is one issue per line.

  Then move `draft_reason` to `undrafted: {at, sha, why}` in the state file and
  send `mr-<iid> event: undrafted (<why>)`. Only a Should fix or a flake left:
  stay Draft and send `stays Draft`, once per head and reason kinds.
- **No valid issues:** change nothing.

## 4. Sync the ticket

Every run, after acting (so a new Draft is reflected), load `ticket-manager` and
run its **Sync** step with the MR's state: open/Draft, ready, merged (and into
which branch), or closed. It reads the ticket from the description or the state
file and records what it did there. A tracker failure is reported, never a reason
to skip the rest of the run.

## 5. Report

Lead with the verdict, then only what changed or needs action:

```
MR !858 — drafted (2 valid issues)
- CI: backend-unit failed on 1a2b3c — TestJoinOrg_… (assertion, not a flake): <job url>
- Review: @reviewer on repository.go:142 — rename can collide on retry; verified, unaddressed
Not counted: 1 nit (naming), coverage not reported by this pipeline
Ticket https://kaneo.example/acme/task/ACME-154: in-review → in-progress (commented)
```

**Draft line.** Every report, event or answer about a Draft MR ends with it:

```
Draft because <each open reason>; next: <action> (<agent | you | reviewer | CI>)
Draft because backend-unit fails on 1a2b3c; next: push the fix (agent)
Draft because @sam opened it as Draft; next: mark it ready when you want it merged (you)
```

Exactly one `next`, the step that has to happen first. "Waiting on CI" names the
job. A Draft nobody recorded a reason for: read who made it Draft and say so.

When the state file has a `verify` entry (from `pr-verifier`), add one line:
`Verify: <verdict> (<verified_sha>)`, with `, stale: head moved` when
`verified_sha` isn't the head. It is shown, never acted on: it doesn't draft,
undraft or count as a valid issue, and the monitor never runs pr-verifier
itself.

## Merging in the target

The one push a run makes on its own, by the monitor helper or a one-off check.
**When:** the MR conflicts with its target, or it is behind and overlaps it:
the target changed, since the merge base, a file the MR also changes
(`git diff --name-only $(git merge-base origin/<target> origin/<branch>)` against
each side), or the forge says it needs a rebase, or **the target already fixed
what is red here**: a job fails on this head for a cause outside the MR's diff (a
vulnerability, a broken test, a CI file), and a target commit since the merge
base fixes it. Name that commit in the event, and in step 3 run the failed job's
command on the merged tree: still failing means abandon.
Behind with no overlap and nothing red to fix changes nothing a reviewer sees;
only report it, once, past 50 commits behind.
**Not when** a pipeline on the current head is still running, this target head
was already merged in or declined (`target_synced` in the state file), or the
MR is approved and a push resets approvals (GitLab `projects/<id>/approvals`
`reset_approvals_on_push`; GitHub branch protection `dismiss_stale_reviews`):
report "behind with overlap" and let the user decide. Nor when the repo requires
linear history or rebases (`CLAUDE.md`, `CONTRIBUTING`, MR settings).

It adds a merge commit and never rewrites history, so it can't clobber another
pusher: a plain push only fast-forwards, and a rejection means someone pushed.

**A conflict is simple when all of these hold** (a merge with no conflict is
always fine):
- the conflicts are with the MR's own target (not a merged parent MR);
- a few small hunks (about 10 lines a side), in source files: not lockfiles,
  generated files, migrations, or a file deleted or renamed on one side;
- each hunk keeps both intents mechanically, e.g. the MR renamed a call and the
  target changed one of its arguments: keep the new call, with the new argument;
- no hunk changes a signature, API, schema or config key, or needs a judgement
  about which behaviour wins.

Anything else: Draft and offer "Syncing with main", as before.

1. **Scratch worktree at the MR head**, never the user's: `git fetch origin`, then
   `git worktree add --detach <tmp> origin/<branch>`. Note that sha.
2. **Merge** `git merge --no-ff origin/<target>`; resolve each hunk, keeping both
   intents. Any hunk turns out not simple: `git merge --abort`, remove the
   worktree, fall back.
3. **Verify.** Build and test the changed modules; then `diff-review` the merge
   commit (`git diff HEAD^1 HEAD`, the conflict files). A failure or a Fix
   before merge: abandon and fall back, reporting why.
4. **Push** `git push origin HEAD:refs/heads/<branch>`: a plain push, no force.
   Rejected: someone pushed since step 1; abandon and let the next run look again.
5. **Clean up** the worktree, record `target_synced` (the target sha), then send
   the event: the new head, each file and what it kept, test results. Tell the caller to `git pull --ff-only` in the
   branch's worktree before its next commit. The next run reviews the new head.

### Stacked on a merged parent

When the MR's target, now or at the last run (`target` in the state file), is
the source branch of an MR that merged (not closed):
1. **Retarget** to the parent's target, unless the forge already did:
   `glab mr update <iid> --target-branch <parent target>`,
   `gh pr edit <n> --base <parent target>`.
2. **Merge in the new target** ("Merging in the target"), overlap or not: until
   then the diff also shows the parent's commits. Same guards, same fallback.
   After a squash merge, lines the parent added and this MR edited conflict;
   that isn't simple, so it falls back to "Syncing with main" step 3.
3. Record `target`, then send one event: retargeted, merged in (new head), or why not.

## Syncing with main

Only when the user asks or says yes to an offer. A run that finds conflicts that
aren't simple, or a merged parent it couldn't merge in, offers it and never syncs on its own. **The calling session does
the sync, not the monitor helper**, so one agent pushes to the branch, in the
user's worktree.

1. **Check first.** Find the branch's worktree (`git worktree list`). Uncommitted
   changes there: stop and ask. The branch is `main` or the default branch: stop.
2. **Update.** `git fetch origin`, then what the user asked for: "rebase" →
   `git rebase origin/<target>`; "pull", "merge", "sync" or "fix the conflicts" →
   `git merge origin/<target>`; unsaid → merge once the branch is pushed, since a
   rebase then needs a force-push; rebase when it isn't, or when the repo requires
   linear history.
3. **Stacked MR whose parent merged.** Only this MR's commits move:
   `git rebase --onto origin/main <old-parent-tip> <branch>`, then retarget it
   (`glab mr update <iid> --target-branch main`, `gh pr edit <n> --base main`).
4. **Conflicts.** Read both sides and keep both intents. Never `-X ours/theirs` or
   a whole-file pick to get past one. If the two can't both hold, abort
   (`git rebase --abort`) and ask, showing the hunk.
5. **Verify.** Build and test the changed modules. If a conflict changed code, run
   `diff-review` on the result before pushing.
6. **Push the feature branch.** After a rebase `git push --force-with-lease origin
   <branch>`; after a merge a plain push. Never to `main`. Rejected: fetch and
   look; someone else pushed, so don't override it.
7. **Report** the new head, conflicts resolved and test results. The next monitor
   run reviews the new head on its own.

**After a merge,** Close-out removes the worktrees and branches that pass its
check; anything that fails it stays, and removing it needs a yes. A stacked child
MR's monitor handles it ("Stacked on a merged parent"); with no monitor on it, offer step 3.

## Watching over time

A watch is the monitor helper in its own pane (see "Where it runs"), woken by
a script, not a timer: between checks no model runs. At the end of each check,
start the waiter as a background command (Bash `run_in_background`, timeout
the wait plus 300 s):

```bash
~/.claude/skills/pr-monitor/scripts/wait-for-change.sh <iid|url> [seconds]
```

It polls the MR every 60 s (`WAIT_POLL_SECONDS`) against the state file the
snapshot just wrote, and exits with one JSON line, which wakes you:

- `{"wake":"change","changed":[...]}`: a new head, a new human note, a
  thread resolved or reopened, a pipeline that finished, conflicts, or merged
  or closed; run a check;
- `{"wake":"deadline"}`: nothing changed in `seconds`; run a check anyway (a
  failed job in a still-running pipeline, a Draft toggled by hand);
- `{"wake":"replaced"}`: a newer waiter for this MR took over (each start
  replaces the running one, an orphan of a restarted helper included); end
  the turn, the newer one will wake you;
- `{"wake":"error",...}`: glab failed on 5 polls in a row, or couldn't read
  the MR at all; run a check, and report stuck if it fails too.

The waiter reads GitLab only. On GitHub, and for the next wait after an
`error` (restarting it at once would wake you in a loop), wait with a
background `sleep 900` instead: the same timeout rules, and its exit is the
next check.

MRs nobody watches get no waiter, so sweep them on a schedule (e.g. in a
morning check) instead:

```bash
~/.claude/skills/pr-monitor/scripts/conflict-sweep.sh <gitlab-username> [...]
```

It lists the authors' open MRs the forge reports conflicted and, run inside a
checkout, confirms each with `git merge-tree` of the target branch tip into
the MR head (the forge flag is recomputed lazily, and its `base_sha` is the
merge base, which always merges cleanly and proves nothing). Outside a checkout,
set `CONFLICT_SWEEP_PROJECT=<id-or-path>`. Exit 1 means a confirmed (or
unconfirmable) conflict, 0 none, 2 a failed listing; a `clean` line is a stale
forge flag.

Wait: 600 s while a review batch is open (it settles after 10 quiet minutes),
otherwise the default 3600 s. A pipeline that finishes, a merge and a new
comment wake you at once, so a ready MR needs no shorter pace. When the MR is
merged or closed, sync the ticket one last time (done on a merge to main),
send the final event, start no waiter, and settle the thread (see "Where it
runs").

The waiter lives in the helper's process: if the harness ends the process or a
turn hangs on API errors, the next check is lost and the watch sends nothing.
The heartbeat below resends the tick. On t3 the
`watch_pull_request` watch survives that and wakes the thread on checks,
comments, reviews and conflicts, but not on a merge. Catch-up covers the merge.
Don't count on T3 settling a linked thread when its PR merges: that is the
user's `sidebarAutoSettleOnMerge` setting, and it may be off.

### Catch-up

List every watched MR that merged or closed and isn't closed out yet:

```bash
~/.claude/skills/pr-monitor/scripts/stale-watches.sh          # list
~/.claude/skills/pr-monitor/scripts/stale-watches.sh --sync   # list and sync their tickets
```

One JSON line per MR (GitLab only); `--sync` runs ticket-manager's **Sync** for
each ticket not already synced to the final state. Run "Close-out" for each
merged or closed line.
A line with `"loop": "stale"` is a watched MR (`watched_by` set), still open,
whose monitor hasn't checked in or polled (`<watch>.waiting`) for 30 minutes:
its loop died or hung. The
heartbeat resends the tick on its own (`--restart`); in a session, resend it
only for monitors whose `watched_by.caller` is your `$SM self`, and leave the
rest. A monitor `$SM status` no longer lists: offer the user a new watch, never
start one unasked. On "no" or when the user stops a watch, delete `watched_by`
from its state file so it isn't flagged again.

### Close-out

The calling session's job, for each MR that merged or closed, however it learned
(the final event, Catch-up, a linked PR's state, the user):

1. **Ticket:** `stale-watches.sh --sync` (done on a fixes MR merged to main).
2. **Monitor and reviewers:** every helper in `$SM status --feature mr-<iid>`:
   session-manager "Stopping on t3", except a monitor still in its final
   turn: wait for it to go idle (`$SM status`, a few minutes) instead of
   interrupting it, so its unwatch and settle aren't cut off; still working
   after that, interrupt it and say so. Then settle
   its thread (`t3_thread_organize` `settle` with its `threadId`) even if it
   settled itself, archive reviewers, and `$SM forget`. Forget force-removes the helper's worktree, so run the
   worktree check (step 4) on it first; a failed check keeps the helper.
3. **The feature's pair helper:** if no other open MR of yours uses it, end it
   (pair-programming "End a feature"; a merge needs no question). Otherwise
   keep it and say which MR still does.
4. **Worktrees and branches,** without asking, when merged (not closed): the
   helpers' and the MR branch's own. For each, after `git fetch origin
   <target> merge-requests/<iid>/head` (GitHub: `pull/<n>/head`), it is safe when
   both hold:
   - `git -C <worktree> status --porcelain` prints nothing;
   - its `HEAD` is in the target (`git merge-base --is-ancestor HEAD
     origin/<target>`) or, after a squash merge, in the MR head
     (`git merge-base --is-ancestor HEAD <head_sha>`, `head_sha` from Catch-up).

   Safe: `git worktree remove <path>`, then `git branch -D <branch>`. `-D`
   because `-d` judges against the local HEAD (wrong in a bare clone); the
   check above is the guard. Not safe: keep it and say why.
5. **Skills repo:** the merged MR changed the repo your skills are linked from:
   run its `setup/sync.sh` (`--all` for every machine), so sessions stop
   running the old text. Report any machine it lists as blocked or offline.
6. `stale-watches.sh --mark <watch>`, then one line to the user, e.g.
   `!42 merged: ACME-1 → done; monitor settled; pair helper ended; 3 worktrees removed`.

**Heartbeat**, so tickets move and dead loops restart even when no agent is
looking: a launchd job running `stale-watches.sh --sync --restart` every 10
minutes (`launchd/install-heartbeat.sh`; log `~/.pr-monitor/heartbeat.log`).
`--restart` resends the tick to `watched_by.thread` with `t3 thread send`, at
most once per 30 minutes per MR; a busy thread gets it as its next turn. A
stale monitor whose MR already merged or closed gets it too until
`final_event_at` is set, so it still sends its final event. It never starts a
monitor. Set it up only on the user's yes.

Each run is one snapshot plus triage; the state file keeps runs from repeating.
Report only what is new unless the user asks for the full picture.

## Failure modes

- **No glab/gh auth:** say so and stop; `glab auth status` / `gh auth status`.
- **API errors or a missing pipeline:** report the gap; never treat "unknown"
  as "passing" or as a valid issue.
- **Draft fails** (permissions): report the valid issues anyway and say the MR
  could not be drafted.
- **Undraft fails:** keep `draft_reason`, report the error, try again next run.
- **Rebase stops part-way and can't be finished:** `git rebase --abort`, so the
  branch is exactly as it was; report the conflict.
- **Conflict resolution abandoned** (not simple, red tests, a Fix before merge,
  a rejected push): nothing was pushed; Draft and offer the sync as before, with
  the reason.
- **Head moved during the run:** re-snapshot before drafting or undrafting, so
  you never act on findings for an old sha.
- **Monitor helper exits or is killed:** the calling session gets the exit
  notice, when there is one; say the watch stopped and offer to restart it. A
  process ended by the harness gives no notice; Catch-up finds those. State on disk means a
  restart repeats no reports.

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
