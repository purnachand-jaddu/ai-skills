#!/usr/bin/env bash
# conflict-sweep.sh <gitlab-username> [...]: lists open MRs by those authors that GitLab reports as
# conflicted — the ones pr-monitor is not watching. Inside a git checkout each candidate is confirmed
# with git merge-tree against the MR's base/head SHAs (the forge flag is recomputed lazily and can lag).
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
api() { call api "$1"; }

[[ $# -ge 1 ]] || { say "usage: conflict-sweep.sh <gitlab-username> [...]" >&2; exit 2; }
found=0

for user in "$@"; do
  mrs='[]'; page=1
  while :; do
    chunk=$(api "projects/:id/merge_requests?state=opened&author_username=$user&per_page=100&page=$page") || { say "conflict-sweep: listing $user failed twice" >&2; exit 2; }
    mrs=$(jq -nc --argjson a "$mrs" --argjson b "$chunk" '$a + $b') || { say "conflict-sweep: unparseable listing for $user" >&2; exit 2; }
    [[ $(jq 'length' <<<"$chunk") -lt 100 ]] && break
    page=$((page + 1)); (( page > 10 )) && { say "conflict-sweep: $user has over 1000 open MRs; refine by project" >&2; exit 2; }
  done
  cands=$(jq -c '[.[] | select(.has_conflicts == true) | {iid, title, base_sha: .diff_refs.base_sha, head_sha: .diff_refs.head_sha}] | unique_by(.iid)' <<<"$mrs")
  while read -r iid base head; do
    [[ -n $iid ]] || continue
    title=$(jq -r --argjson i "$iid" '.[] | select(.iid == $i) | .title' <<<"$cands")
    if git rev-parse --git-dir >/dev/null 2>&1; then
      verdict=unconfirmed
      if git fetch -q origin "$head" "$base" 2>/dev/null; then
        git merge-tree --write-tree "$base" "$head" >/dev/null 2>&1; rc=$?
        [[ $rc -eq 0 ]] && verdict=clean
        [[ $rc -eq 1 ]] && verdict=conflict
      fi
      case $verdict in
        conflict) say "CONFLICT !$iid $title"; found=1 ;;
        clean) say "clean (forge flag stale) !$iid $title" ;;
        *) say "UNCONFIRMED !$iid $title (forge reports conflicts; merge-tree could not confirm)"; found=1 ;;
      esac
    else
      say "REPORTED !$iid $title (run inside a checkout to confirm with merge-tree)"; found=1
    fi
  done <<<"$(jq -r '.[] | "\(.iid) \(.base_sha) \(.head_sha)"' <<<"$cands")"
done

exit "$found"
