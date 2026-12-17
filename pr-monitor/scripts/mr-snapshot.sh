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

# Review threads: unresolved resolvable ones, and every human note with its id so new ones can be told apart.
# Threads decide the verdict, so a failed call is an error, never zero threads. All pages (100/page): an MR
# past 100 discussions would otherwise truncate silently, and past 20 pages fails loudly instead.
discussions='[]'; page=1
while :; do
  chunk=$(call api "projects/$pid/merge_requests/$iid/discussions?per_page=100&page=$page") || { print -r -- '{"error":"discussions call failed twice (20s limit each); thread counts unknown, retry"}'; exit 1; }
  discussions=$(jq -nc --argjson a "$discussions" --argjson b "$chunk" '$a + $b')
  [[ $(jq 'length' <<<"$chunk") -lt 100 ]] && break
  page=$((page + 1))
  (( page > 20 )) && { print -r -- '{"error":"discussions exceed 20 pages (2000); thread counts unknown, retry"}'; exit 1; }
done
discussions=$(jq -c 'unique_by(.id)' <<<"$discussions")
threads=$(jq '[.[]? | select(.notes[0].system | not) | {id, resolvable: .notes[0].resolvable, resolved: (.notes | all(.resolved // false)), path: .notes[0].position.new_path, line: .notes[0].position.new_line, notes: [.notes[] | {id, author: .author.username, created_at, body: (.body | .[0:600])}]}]' <<<"$discussions")

# Head pipeline, its failed jobs and test summary. Bridge (trigger) jobs point at a child pipeline where the
# leaf test jobs run, so follow up to five of them one level and merge the leaf jobs in by id.
pipeline=$(jq '.head_pipeline // .pipeline // {}' <<<"$mr")
pipe_id=$(jq -r '.id // empty' <<<"$pipeline")
jobs='[]'; tests='null'
if [[ -n $pipe_id ]]; then
  jobs=$(api "projects/$pid/pipelines/$pipe_id/jobs?per_page=100&include_retried=false" | jq '[.[]? | {id, name, stage, status, allow_failure, web_url, coverage, downstream: (.downstream_pipeline.id // null)}]')
  for bid in ${(f)"$(jq -r '[.[] | select(.downstream != null) | .downstream] | unique | .[0:5][]' <<<"$jobs")"}; do
    child=$(api "projects/$pid/pipelines/$bid/jobs?per_page=100&include_retried=false" | jq '[.[]? | {id, name, stage, status, allow_failure, web_url, coverage, downstream: (.downstream_pipeline.id // null)}]')
    jobs=$(jq -nc --argjson a "$jobs" --argjson b "$child" '($a + $b) | unique_by(.id)')
  done
  tests=$(api "projects/$pid/pipelines/$pipe_id/test_report_summary" | jq '.total? // null')
fi

# CI failure attribution: a failing test name also seen failing (last 72h, cached in ci-seen-failures.tsv)
# on other MRs marks the job shared_with those iids. A label for triage, never a verdict; stacked MRs can
# share a bug, so a monitor still reads the failure. Traces are fetched once per job id, at most 15 per run.
seen_file="$STATE_DIR/ci-seen-failures.tsv"; touch "$seen_file"
cutoff=$(( $(date +%s) - 72 * 3600 ))
awk -F'\t' -v c="$cutoff" '$4 >= c' "$seen_file" | sort -u > "$seen_file.tmp" && mv "$seen_file.tmp" "$seen_file"
jobtests_file="$STATE_DIR/.jobtests.tmp.$$"; : > "$jobtests_file"; traced=0
for jid in ${(f)"$(jq -r '[.[] | select(.status == "failed") | .id] | .[]' <<<"$jobs")"}; do
  rows=$(awk -F'\t' -v j="$jid" '$3 == j {print $1}' "$seen_file" | sort -u)
  if [[ -z "$rows" ]] && (( traced < 15 )); then
    traced=$((traced + 1))
    rows=$(api "projects/$pid/jobs/$jid/trace" | head -c 2000000 | grep -oE 'FAIL:.*Test[A-Za-z0-9_]+' | grep -oE 'Test[A-Za-z0-9_]+' | sort -u)
    for t in ${(f)rows}; do printf '%s\t%s\t%s\t%s\n' "$t" "$iid" "$jid" "$(date +%s)" >> "$seen_file"; done
  fi
  for t in ${(f)rows}; do printf '%s\t%s\n' "$jid" "$t" >> "$jobtests_file"; done
done
jobtests_json=$(sort -t$'\t' -k1,1n "$jobtests_file" | jq -R -s 'split("\n") | map(select(length > 0) | split("\t")) | group_by(.[0]) | map({(.[0][0]): map(.[1])}) | add // {}')
seen_json=$(sort -t$'\t' -k1,1 "$seen_file" | jq -R -s 'split("\n") | map(select(length > 0) | split("\t")) | group_by(.[0]) | map({(.[0][0]): (map(.[1] | tonumber) | unique)}) | add // {}')
rm -f "$jobtests_file"

# Coverage on the target branch's last successful pipeline, the baseline a drop is measured against.
base_cov=$(api "projects/$pid/pipelines?ref=$target&status=success&per_page=1" | jq -r '.[0].coverage // empty')

# What changed since the previous snapshot of this MR.
state="$STATE_DIR/$pid-$iid.json"
prev=$( [[ -f $state ]] && cat "$state" || echo '{}' )
last_note=$(jq -r '.last_note_id // 0' <<<"$prev")
snapshot=$(jq -n --argjson mr "$mr" --argjson threads "$threads" --argjson pipeline "$pipeline" --argjson jobs "$jobs" --argjson tests "$tests" \
  --argjson jobtests "$jobtests_json" --argjson seen "$seen_json" \
  --arg base_cov "$base_cov" --argjson prev "$prev" --argjson last_note "$last_note" '
  {
    mr: {iid: $mr.iid, project_id: $mr.project_id, title: $mr.title, url: $mr.web_url, state: $mr.state, draft: ($mr.draft // $mr.work_in_progress // false),
         sha: $mr.sha, source_branch: $mr.source_branch, target_branch: $mr.target_branch,
         merge_status: ($mr.detailed_merge_status // $mr.merge_status), has_conflicts: (if $mr | has("has_conflicts") then $mr.has_conflicts else null end)},
    threads: {unresolved: [$threads[] | select(.resolvable and (.resolved | not))], new_notes: [$threads[] | .notes[] | select(.id > $last_note)]},
    pipeline: {id: $pipeline.id, status: $pipeline.status, sha: $pipeline.sha, url: $pipeline.web_url, coverage: ($pipeline.coverage | if . == "" then null else . end), target_coverage: ($base_cov | if . == "" then null else . end),
               failed_jobs: [$jobs[] | select(.status == "failed") | (($jobtests[(.id | tostring)] // []) as $jt | . + {tests: $jt, shared_with: ([$jt[]? as $t | $seen[$t][]? | select(. != $mr.iid)] | unique)})],
               running_jobs: [$jobs[] | select(.status == "running" or .status == "pending") | .name],
               tests: $tests},
    changed_since_last: {
      first_run: ($prev == {}),
      sha: ($prev.sha != $mr.sha),
      pipeline: (($prev.pipeline_id // null) != $pipeline.id or ($prev.pipeline_status // null) != $pipeline.status),
      new_note_count: ([$threads[] | .notes[] | select(.id > $last_note)] | length)
    }
  }')
jq -n --argjson s "$snapshot" --argjson threads "$threads" '{sha: $s.mr.sha, mr_state: $s.mr.state, has_conflicts: $s.mr.has_conflicts, unresolved_threads: ($s.threads.unresolved | length), pipeline_id: $s.pipeline.id, pipeline_status: $s.pipeline.status,
  last_note_id: ([$threads[] | .notes[] | .id] | max // 0), draft_reason: null, checked_at: (now | todate)}' > "$state.tmp"
# Keep fields the skill writes (draft_reason, review, ticket) across runs; fresh snapshot fields win.
jq -s '.[1] + .[0] + {draft_reason: (.[1].draft_reason // null)}' "$state.tmp" <(print -r -- "$prev") > "$state" && rm -f "$state.tmp"
print -r -- "$snapshot"
