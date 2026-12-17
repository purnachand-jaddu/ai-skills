#!/usr/bin/env bash
# conflict-sweep.sh <gitlab-username> [...]: lists open MRs by those authors that GitLab reports as
# conflicted — the ones pr-monitor is not watching. Inside a git checkout each candidate is confirmed
# with git merge-tree of the target branch tip into the MR head (GitLab's diff_refs.base_sha is the
# merge base, and merging an ancestor into head always succeeds, so it proves nothing).
# CONFLICT_SWEEP_PROJECT=<id-or-path> overrides the current repo's project.
# Exit 1 if any conflict is confirmed (or reported but unconfirmable), 0 if none, 2 if a listing failed.
set -uo pipefail

say() { printf '%s\n' "$*"; }
call() {
  local out
  for _ in 1 2; do
    if command -v timeout >/dev/null; then out=$(timeout 20 glab "$@" 2>/dev/null); else out=$(glab "$@" 2>/dev/null); fi && { printf '%s\n' "$out"; return 0; }
  done
  return 1
}
proj=${CONFLICT_SWEEP_PROJECT:-:id}
api() { call api "projects/$proj/$1"; }

[[ $# -ge 1 ]] || { say "usage: conflict-sweep.sh <gitlab-username> [...]" >&2; exit 2; }
# projects/:id only expands inside a checkout; outside one, name the project instead of failing obscurely.
if [[ $proj == ":id" ]] && ! git rev-parse --git-dir >/dev/null 2>&1; then
  say "conflict-sweep: projects/:id needs a git checkout; set CONFLICT_SWEEP_PROJECT" >&2; exit 2
fi
found=0

for user in "$@"; do
  mrs='[]'; page=1
  while :; do
    chunk=$(api "merge_requests?state=opened&author_username=$user&per_page=100&page=$page") || { say "conflict-sweep: listing $user failed twice" >&2; exit 2; }
    jq -e 'type == "array"' <<<"$chunk" >/dev/null || { say "conflict-sweep: malformed listing for $user" >&2; exit 2; }
    mrs=$(printf '%s\n%s\n' "$mrs" "$chunk" | jq -s 'add')
    [[ $(jq 'length' <<<"$chunk") -lt 100 ]] && break
    page=$((page + 1)); (( page > 11 )) && { say "conflict-sweep: $user has over 1000 open MRs; refine by project" >&2; exit 2; }
  done
  # The list endpoint carries no diff_refs; the head sha is .sha (diff_refs.base_sha would be the merge base).
  cands=$(jq -c '[.[] | select(.has_conflicts == true) | {iid, title, target_branch, head_sha: .sha}] | unique_by(.iid)' <<<"$mrs")
  while read -r iid target_branch head; do
    [[ -n $iid ]] || continue
    title=$(jq -r --argjson i "$iid" '.[] | select(.iid == $i) | .title' <<<"$cands")
    verdict=unconfirmed
    if git rev-parse --git-dir >/dev/null 2>&1 && [[ -n $head && -n $target_branch && $head != "null" ]]; then
      target_sha=$(api "repository/branches/$(jq -rn --arg b "$target_branch" '$b | @uri')" | jq -r '.commit.id // empty')
      if [[ -n $target_sha ]] && git fetch -q origin "$head" "$target_sha" 2>/dev/null; then
        git merge-tree --write-tree "$target_sha" "$head" >/dev/null 2>&1; rc=$?
        [[ $rc -eq 0 ]] && verdict=clean
        [[ $rc -eq 1 ]] && verdict=conflict
      fi
      case $verdict in
        conflict) say "CONFLICT !$iid $title"; found=1 ;;
        clean) say "clean (forge flag stale) !$iid $title" ;;
        *) say "UNCONFIRMED !$iid $title (forge reports conflicts; merge-tree could not confirm)"; found=1 ;;
      esac
    elif git rev-parse --git-dir >/dev/null 2>&1; then
      say "UNCONFIRMED !$iid $title (missing head sha or target branch)"; found=1
    else
      say "REPORTED !$iid $title (run inside a checkout to confirm with merge-tree)"; found=1
    fi
  done <<<"$(jq -r '.[] | "\(.iid) \(.target_branch) \(.head_sha)"' <<<"$cands")"
done

exit "$found"
