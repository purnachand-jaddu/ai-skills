#!/bin/zsh
# mr-snapshot.sh [mr-number-or-url]: prints one JSON digest of a GitLab MR (review threads, pipeline, failed jobs, tests, coverage, conflicts) and what changed since the last run.
set -euo pipefail
STATE_DIR=${PR_MONITOR_DIR:-$HOME/.pr-monitor}
mkdir -p "$STATE_DIR"

# One glab call, retried once; a stalled call gives up after 20s instead of hanging the check.
call() { local out; for _ in 1 2; do out=$(timeout 20 glab "$@" 2>/dev/null) && { print -r -- "$out"; return 0; }; done; return 1; }
# The MR: an explicit number or URL, else the one for the current branch.
mr=$(call mr view ${1:-} -F json) || { print -r -- '{"error":"glab mr view failed twice (20s limit each); pass a number or URL, or retry"}'; exit 1; }
pid=$(jq -r .project_id <<<"$mr"); iid=$(jq -r .iid <<<"$mr"); target=$(jq -r .target_branch <<<"$mr")
api() { call api "$1" || print -r -- 'null'; }
disc_err() { print -r -- "{\"error\":\"$1; thread counts unknown, retry\"}"; exit 1; }

# Conflicts: the forge's word when it gives one; when it is silent and we are inside a checkout, merge-tree decides, else null.
mr_sha=$(jq -r '.sha // empty' <<<"$mr")
conflicts_state=$(jq -c '.has_conflicts' <<<"$mr")
if [[ $conflicts_state == "null" && -n $mr_sha ]] && git rev-parse --git-dir >/dev/null 2>&1; then
  target_sha=$(api "projects/$pid/repository/branches/$(jq -rn --arg b "$target" '$b | @uri')" | jq -r '.commit.id // empty')
  if [[ -n $target_sha ]] && timeout 20 git fetch -q origin "$mr_sha" "$target_sha" 2>/dev/null; then
    rc=0; git merge-tree --write-tree "$target_sha" "$mr_sha" >/dev/null 2>&1 || rc=$?
    case $rc in 0) conflicts_state=false;; 1) conflicts_state=true;; esac
  fi
fi

# Review threads: unresolved resolvable ones, and every human note with its id so new ones can be told apart.
# Threads decide the verdict, so a failed or malformed page is an error, never zero threads. All pages
# (100/page): past 100 discussions one page truncates silently; a repeated full page means rows shifted
# under the fetch, so it errors instead of guessing; past the 21st full page it gives up loudly.
discussions='[]'; page=1
while :; do
  chunk=$(call api "projects/$pid/merge_requests/$iid/discussions?per_page=100&page=$page") || disc_err "discussions call failed twice (20s limit each)"
  jq -e 'type == "array" and all(.[]; .id != null)' <<<"$chunk" >/dev/null || disc_err "malformed discussions page $page"
  if [[ $(jq 'length' <<<"$chunk") -eq 100 ]]; then
    # Merged over stdin, never --argjson: a page can exceed a single argv string (128 KB on Linux).
    overlap=$(printf '%s\n%s\n' "$chunk" "$discussions" | jq -s '.[0] as $new | .[1] as $old | [$new[].id | select(. as $id | $old | any(.id == $id))] | length')
    [[ $overlap -eq 100 ]] && disc_err "discussions page $page repeated the previous page"
  fi
  # On partial overlap the later copy wins: a discussion that gained a reply between pages keeps the newer one.
  discussions=$(printf '%s\n%s\n' "$chunk" "$discussions" | jq -s '.[0] + .[1] | unique_by(.id)')
  [[ $(jq 'length' <<<"$chunk") -lt 100 ]] && break
  page=$((page + 1))
  (( page > 21 )) && disc_err "discussions exceed 21 pages (2100)"
done
threads=$(jq '[.[]? | select(.notes[0].system | not) | {id, resolvable: .notes[0].resolvable, resolved: (.notes | all(.resolved // false)), path: .notes[0].position.new_path, line: .notes[0].position.new_line, notes: [.notes[] | {id, author: .author.username, created_at, body: (.body | .[0:600])}]}] | sort_by(.notes[0].id)' <<<"$discussions")

# Head pipeline, its failed jobs and test summary. Trigger jobs live on the bridges endpoint, not jobs;
# the leaf jobs run one level down in the child pipelines of failed bridges. jobs_incomplete says a
# fetch failed or a page was full, so the failed-job list may be missing jobs.
pipeline=$(jq '.head_pipeline // .pipeline // {}' <<<"$mr")
pipe_id=$(jq -r '.id // empty' <<<"$pipeline")
job_shape='[.[]? | {id, name, stage, status, allow_failure, web_url, coverage, finished_at: (.finished_at // .started_at // null)}]'
fetch_jobs() { # <pipeline id>: sets jobs_out and incomplete_out
  local raw child
  jobs_out='[]'; incomplete_out=false
  raw=$(api "projects/$pid/pipelines/$1/jobs?per_page=100&include_retried=false")
  if [[ $raw == "null" || $(jq 'length' <<<"$raw") -eq 100 ]]; then incomplete_out=true; fi
  jobs_out=$(jq "$job_shape" <<<"$raw")
  raw=$(api "projects/$pid/pipelines/$1/bridges?per_page=100")
  if [[ $raw == "null" || $(jq 'length' <<<"$raw") -eq 100 ]]; then incomplete_out=true; fi
  for child in ${(f)"$(jq -r '[.[]? | select(.downstream_pipeline != null and (.status == "failed" or .downstream_pipeline.status == "failed")) | .downstream_pipeline.id] | unique | .[]' <<<"$raw")"}; do
    raw=$(api "projects/$pid/pipelines/$child/jobs?per_page=100&include_retried=false")
    if [[ $raw == "null" || $(jq 'length' <<<"$raw") -eq 100 ]]; then incomplete_out=true; fi
    jobs_out=$(printf '%s\n%s\n' "$jobs_out" "$(jq "$job_shape" <<<"$raw")" | jq -s 'add | unique_by(.id)')
  done
}
jobs='[]'; tests='null'; jobs_incomplete=false
if [[ -n $pipe_id ]]; then
  fetch_jobs "$pipe_id"; jobs=$jobs_out; jobs_incomplete=$incomplete_out
  tests=$(api "projects/$pid/pipelines/$pipe_id/test_report_summary" | jq '.total? // null')
fi

# CI failure attribution: a failing test name also seen failing (real job finish time, last 72h, cached
# per project in ci-seen-failures-<pid>.tsv; the target branch's latest pipeline seeds iid 0 = main)
# marks the job shared_with those iids. A label for triage, never a verdict; stacked MRs can share a
# bug, so a monitor still reads the failure. Each job's trace is fetched at most once ever (recorded in
# ci-traced-jobs-<pid>.tsv, empty results included), at most 15 fetches per run; a trace that cannot be
# fetched stays unattributed and is retried next run. Cache writes are serialized with a lock directory.
seen_file="$STATE_DIR/ci-seen-failures-$pid.tsv"; traced_file="$STATE_DIR/ci-traced-jobs-$pid.tsv"
touch "$seen_file" "$traced_file"
ci_lock="$STATE_DIR/.ci-cache-$pid.lock"; locked=0; tries=0
while ! mkdir "$ci_lock" 2>/dev/null; do
  tries=$((tries + 1)); (( tries >= 50 )) && break; sleep 0.1
done
[[ $tries -lt 50 ]] && locked=1
# A run that dies must not leave the lock behind for every later run.
trap 'if [[ $locked -eq 1 ]]; then rmdir "$ci_lock" 2>/dev/null; fi' EXIT
now=$(date +%s); cutoff=$((now - 72 * 3600))
tmp_seen=$(mktemp "$STATE_DIR/.seen.XXXXXX"); awk -F'\t' -v c="$cutoff" '$4 >= c' "$seen_file" > "$tmp_seen" && mv "$tmp_seen" "$seen_file"
tmp_tr=$(mktemp "$STATE_DIR/.traced.XXXXXX"); awk -F'\t' -v c="$cutoff" '$2 >= c' "$traced_file" > "$tmp_tr" && mv "$tmp_tr" "$traced_file"
jobtests_file=$(mktemp "$STATE_DIR/.jobtests.XXXXXX"); : > "$jobtests_file"; traced=0; capped=false
attribute_job() { # <job_id> <iid to record> <failure epoch>
  local jid=$1 rec_iid=$2 epoch=$3 rows trace t fresh=0
  rows=$(awk -F'\t' -v j="$jid" '$3 == j {print $1}' "$seen_file" | sort -u)
  if [[ -z "$rows" ]] && ! awk -F'\t' -v j="$jid" '$1 == j {found=1} END {exit !found}' "$traced_file"; then
    if (( traced < 15 )); then
      traced=$((traced + 1)); fresh=1
      trace=$(api "projects/$pid/jobs/$jid/trace")
      if [[ "$trace" != "null" ]]; then
        rows=$(print -r -- "$trace" | { grep -oE -- '--- FAIL: Test[A-Za-z0-9_]+|FAIL: Test[A-Za-z0-9_]+' || true; } | grep -oE 'Test[A-Za-z0-9_]+' | sort -u || true)
        printf '%s\t%s\n' "$jid" "$now" >> "$traced_file"
      fi
    else
      capped=true
    fi
  fi
  for t in ${(f)rows}; do
    [[ -n $t ]] || continue
    # Plain ifs: a false && as the last command would fail the function and abort under errexit.
    if [[ $fresh -eq 1 ]]; then printf '%s\t%s\t%s\t%s\n' "$t" "$rec_iid" "$jid" "$epoch" >> "$seen_file"; fi
    if [[ $rec_iid -eq $iid ]]; then printf '%s\t%s\n' "$jid" "$t" >> "$jobtests_file"; fi
  done
}
job_epoch() { # <jobs-json> <job_id>: the job's real finish time, or now when the forge omits it
  local epoch
  epoch=$(jq -r --argjson id "$1" '[.[] | select(.id == $id) | .finished_at][0] | if . then (try fromdateiso8601 catch null) else null end' <<<"$2")
  [[ $epoch == "null" || -z $epoch ]] && epoch=$now
  print -r -- "$epoch"
}
for jid in ${(f)"$(jq -r '[.[] | select(.status == "failed") | .id] | .[]' <<<"$jobs")"}; do
  attribute_job "$jid" "$iid" "$(job_epoch "$jid" "$jobs")"
done
main_marker="$STATE_DIR/ci-main-$pid.pipeline"
main_pipe=$(api "projects/$pid/pipelines?ref=$(jq -rn --arg b "$target" '$b | @uri')&scope=finished&per_page=1" | jq -r '.[0].id // empty')
if [[ -n $main_pipe && $main_pipe != $pipe_id && $(cat "$main_marker" 2>/dev/null) != $main_pipe ]]; then
  fetch_jobs "$main_pipe"; main_jobs=$jobs_out
  for jid in ${(f)"$(jq -r '[.[] | select(.status == "failed") | .id] | .[]' <<<"$main_jobs")"}; do
    attribute_job "$jid" 0 "$(job_epoch "$jid" "$main_jobs")"
  done
  # Only a fully read pipeline is marked done; otherwise the next run picks up the rest.
  if [[ $incomplete_out == false && $capped == false ]]; then print -r -- "$main_pipe" > "$main_marker"; fi
fi
if [[ $locked -eq 1 ]]; then rmdir "$ci_lock" 2>/dev/null || true; locked=0; fi
jobtests_json=$(sort -t$'\t' -k1,1n "$jobtests_file" | jq -R -s 'split("\n") | map(select(length > 0) | split("\t")) | group_by(.[0]) | map({(.[0][0]): map(.[1])}) | add // {}')
seen_json=$(sort -t$'\t' -k1,1 "$seen_file" | jq -R -s 'split("\n") | map(select(length > 0) | split("\t")) | group_by(.[0]) | map({(.[0][0]): (map(.[1] | tonumber) | unique)}) | add // {}')
rm -f "$jobtests_file"

# Coverage on the target branch's last successful pipeline, the baseline a drop is measured against.
base_cov=$(api "projects/$pid/pipelines?ref=$target&status=success&per_page=1" | jq -r '.[0].coverage // empty')

# What changed since the previous snapshot of this MR.
state="$STATE_DIR/$pid-$iid.json"
prev=$( [[ -f $state ]] && cat "$state" || echo '{}' )
last_note=$(jq -r '.last_note_id // 0' <<<"$prev")
# Anything that grows with the MR goes in through a file descriptor: Linux caps one argument at 128 KB.
snapshot=$(jq -n --slurpfile mr <(print -r -- "$mr") --argjson pipeline "$pipeline" --argjson tests "$tests" \
  --slurpfile jobtests <(print -r -- "$jobtests_json") --slurpfile seen <(print -r -- "$seen_json") \
  --slurpfile threads <(print -r -- "$threads") --slurpfile jobs <(print -r -- "$jobs") \
  --argjson incomplete "$jobs_incomplete" --argjson cf "$conflicts_state" --argjson capped "$capped" \
  --arg base_cov "$base_cov" --argjson prev "$prev" --argjson last_note "$last_note" '
  $mr[0] as $mr | $jobtests[0] as $jobtests | $seen[0] as $seen | $threads[0] as $threads | $jobs[0] as $jobs | {
    mr: {iid: $mr.iid, project_id: $mr.project_id, title: $mr.title, url: $mr.web_url, state: $mr.state, draft: ($mr.draft // $mr.work_in_progress // false),
         sha: $mr.sha, source_branch: $mr.source_branch, target_branch: $mr.target_branch,
         merge_status: ($mr.detailed_merge_status // $mr.merge_status), has_conflicts: $cf},
    threads: {unresolved: [$threads[] | select(.resolvable and (.resolved | not))], new_notes: [$threads[] | .notes[] | select(.id > $last_note)]},
    pipeline: {id: $pipeline.id, status: $pipeline.status, sha: $pipeline.sha, url: $pipeline.web_url, coverage: ($pipeline.coverage | if . == "" then null else . end), target_coverage: ($base_cov | if . == "" then null else . end),
               failed_jobs: [$jobs[] | select(.status == "failed") | (($jobtests[(.id | tostring)] // []) as $jt | . + {tests: $jt, shared_with: ([$jt[]? as $t | $seen[$t][]? | select(. != $mr.iid)] | unique)})],
               running_jobs: [$jobs[] | select(.status == "running" or .status == "pending") | .name],
               jobs_incomplete: $incomplete, attribution_capped: $capped,
               tests: $tests},
    changed_since_last: {
      first_run: ($prev == {}),
      sha: ($prev.sha != $mr.sha),
      pipeline: (($prev.pipeline_id // null) != $pipeline.id or ($prev.pipeline_status // null) != $pipeline.status),
      new_note_count: ([$threads[] | .notes[] | select(.id > $last_note)] | length)
    }
  }')
jq -n --slurpfile s <(print -r -- "$snapshot") --slurpfile threads <(print -r -- "$threads") '$s[0] as $s | $threads[0] as $threads | {sha: $s.mr.sha, mr_state: $s.mr.state, has_conflicts: $s.mr.has_conflicts, unresolved_threads: ($s.threads.unresolved | length), pipeline_id: $s.pipeline.id, pipeline_status: $s.pipeline.status,
  last_note_id: ([$threads[] | .notes[] | .id] | max // 0), draft_reason: null, checked_at: (now | todate)}' > "$state.tmp"
# Keep fields the skill writes (draft_reason, review, ticket) across runs; fresh snapshot fields win.
jq -s '.[1] + .[0] + {draft_reason: (.[1].draft_reason // null)}' "$state.tmp" <(print -r -- "$prev") > "$state" && rm -f "$state.tmp"
print -r -- "$snapshot"
