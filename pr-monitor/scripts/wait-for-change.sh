#!/usr/bin/env bash
# wait-for-change.sh <mr-number-or-url> [max-seconds]: polls a GitLab MR without a model until it changed since the last mr-snapshot.sh run
# (new head, new human note, a pipeline that finished, conflicts, merged or closed) or max-seconds (default 3600) pass; prints one JSON line why.
# Run it in the background: its exit wakes the monitor, so a quiet MR costs no model turns. bash 3.2 compatible (macOS) and Linux.
set -uo pipefail
STATE_DIR=${PR_MONITOR_DIR:-$HOME/.pr-monitor}
POLL=${WAIT_POLL_SECONDS:-60}
MAX_ERRORS=${WAIT_MAX_ERRORS:-5}
max=${2:-3600}

say() { printf '%s\n' "$1"; }
# One glab call bounded at 20 s, retried once, as in mr-snapshot.sh.
call() {
  local out
  for _ in 1 2; do
    if command -v timeout >/dev/null; then out=$(timeout 20 glab "$@" 2>/dev/null); else out=$(glab "$@" 2>/dev/null); fi && { printf '%s\n' "$out"; return 0; }
  done
  return 1
}

[[ $# -ge 1 ]] || { say '{"wake":"error","error":"usage: wait-for-change.sh <mr-number-or-url> [max-seconds]"}'; exit 2; }
# The MR through the API only (older glab has no `mr view -F json`): a URL names its host and project, a number means the current repo's (:id).
host=
if [[ $1 =~ ^https?://([^/]+)/(.+)/-/merge_requests/([0-9]+) ]]; then
  host=${BASH_REMATCH[1]}; project=$(jq -rn --arg p "${BASH_REMATCH[2]}" '$p | @uri'); ref=${BASH_REMATCH[3]}
else
  project=:id; ref=$1
fi
api() { call api ${host:+--hostname "$host"} "$1"; }
mr=$(api "projects/$project/merge_requests/$ref") || { say '{"wake":"error","error":"reading the MR failed twice (20s limit each)"}'; exit 1; }
pid=$(jq -r .project_id <<<"$mr"); iid=$(jq -r .iid <<<"$mr")
state="$STATE_DIR/$pid-$iid.json"; lock="$STATE_DIR/$pid-$iid.wait.pid"; alive="$STATE_DIR/$pid-$iid.waiting"
[[ -f $state ]] || { say '{"wake":"error","error":"no state file; run mr-snapshot.sh first"}'; exit 1; }
# One waiter per MR, the newest: an older one (a racing start, or an orphan of a restarted helper) exits with "replaced".
owns_lock() { [[ $(cat "$lock" 2>/dev/null) == "$$" ]]; }
if [[ -f $lock ]]; then
  old=$(cat "$lock")
  ps -p "$old" -o command= 2>/dev/null | grep -q wait-for-change && kill "$old" 2>/dev/null
fi
echo $$ > "$lock"
trap 'owns_lock && rm -f "$lock"' EXIT
trap 'say "{\"wake\":\"replaced\"}"; exit 0' TERM

# All discussion pages (100/page): past 100 discussions a single page truncates silently. A malformed
# page, a repeated full page (rows shifted under the fetch) or 21 full pages fail the poll as an error
# instead of reporting a truncated count as fact. On partial overlap the later copy wins.
fetch_discussions() {
  local all='[]' page=1 chunk overlap
  while :; do
    chunk=$(api "projects/$pid/merge_requests/$iid/discussions?per_page=100&page=$page") || return 1
    jq -e 'type == "array" and all(.[]; .id != null)' <<<"$chunk" >/dev/null || return 1
    if [[ $(jq 'length' <<<"$chunk") -eq 100 ]]; then
      # Merged over stdin, never --argjson: a page can exceed a single argv string (128 KB on Linux).
      overlap=$(printf '%s\n%s\n' "$chunk" "$all" | jq -s '.[0] as $new | .[1] as $old | [$new[].id | select(. as $id | $old | any(.id == $id))] | length') || return 1
      [[ $overlap -eq 100 ]] && return 1
    fi
    all=$(printf '%s\n%s\n' "$chunk" "$all" | jq -s '.[0] + .[1] | unique_by(.id)') || return 1
    [[ $(jq 'length' <<<"$chunk") -lt 100 ]] && break
    page=$((page + 1)); (( page > 21 )) && return 1
  done
  printf '%s\n' "$all"
}
# Conflicts as true/false when the forge says either, "unknown" when it says nothing: absent is not false.
conflicts_of() { jq -r 'if has("has_conflicts") and .has_conflicts != null then (.has_conflicts | tostring) else "unknown" end' <<<"$1"; }

# Older state files lack mr_state, has_conflicts and unresolved_threads: the first poll stands in for them.
# A stored null is a recorded "unknown" baseline, not a missing one: only an absent key bootstraps.
base_state=$(jq -r '.mr_state // empty' "$state")
base_conflicts=$(jq -r 'if has("has_conflicts") then (if .has_conflicts == null then "unknown" else (.has_conflicts | tostring) end) else empty end' "$state")
base_unresolved=$(jq -r '.unresolved_threads // empty' "$state")
deadline=$(( $(date +%s) + max )); errors=0
while :; do
  owns_lock || { say '{"wake":"replaced"}'; exit 0; }
  # stale-watches.sh reads this file's age, so a monitor that is waiting isn't taken for a dead loop.
  touch "$alive"
  if m=$(api "projects/$pid/merge_requests/$iid") && d=$(fetch_discussions); then
    errors=0
    # Same note filter as mr-snapshot.sh's last_note_id.
    note=$(jq '[.[]? | select(.notes[0].system | not) | .notes[] | .id] | max // 0' <<<"$d")
    # Same filter as mr-snapshot.sh's threads.unresolved: a resolved thread can be what an undraft waits on.
    unresolved=$(jq '[.[]? | select(.notes[0].system | not) | select(.notes[0].resolvable and (.notes | all(.resolved // false) | not))] | length' <<<"$d")
    [[ -z $base_unresolved ]] && base_unresolved=$unresolved
    [[ -z $base_state ]] && base_state=$(jq -r .state <<<"$m")
    [[ -z $base_conflicts ]] && base_conflicts=$(conflicts_of "$m")
    changed=$(jq -c --argjson n "$note" --argjson u "$unresolved" --argjson bu "$base_unresolved" --slurpfile s "$state" --arg bs "$base_state" --arg bc "$base_conflicts" '
      $s[0] as $p | (.head_pipeline // .pipeline // {}) as $pl |
      [ (select(.sha != $p.sha) | "sha"),
        (select($n > ($p.last_note_id // 0)) | "new_note"),
        (select($u != $bu) | "threads"),
        # A pipeline counts once it finishes: running and pending in between would wake the monitor for nothing.
        (select((($pl.id // null) != ($p.pipeline_id // null) or ($pl.status // null) != ($p.pipeline_status // null))
                and (($pl.status // "running") | IN("created", "waiting_for_resource", "preparing", "pending", "running") | not)) | "pipeline"),
        (select(.state != $bs) | "state"),
        # A forge that says nothing is no news: the snapshot may have settled it with merge-tree, so waking would loop.
        (select(.has_conflicts != null and (.has_conflicts | tostring) != $bc) | "conflicts") ]' <<<"$m")
    if [[ $changed != "[]" ]]; then say "{\"wake\":\"change\",\"changed\":$changed}"; exit 0; fi
  else
    errors=$(( errors + 1 ))
    (( errors >= MAX_ERRORS )) && { say "{\"wake\":\"error\",\"error\":\"glab failed on $errors polls in a row\"}"; exit 1; }
  fi
  left=$(( deadline - $(date +%s) ))
  (( left <= 0 )) && { say '{"wake":"deadline"}'; exit 0; }
  # In the background so the TERM trap runs at once, not after the sleep.
  sleep $(( left < POLL ? left : POLL )) & wait $!
done
