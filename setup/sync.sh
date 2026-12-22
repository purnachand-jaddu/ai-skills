#!/usr/bin/env bash
# Makes merged skills live: fast-forwards this checkout to origin's default branch and relinks; --all repeats it on every online machine in the machines config.
# Never switches a branch, stashes or merges: a checkout that isn't clean on the default branch is reported and left alone.
set -uo pipefail
AI="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
CONFIG="${MACHINES_CONFIG:-$HOME/.config/machines/config.toml}"
SSH="${SYNC_SSH:-ssh}"
fail=0

say() { printf '%-10s %s\n' "$1" "$2"; }

sync_here() {
  local main branch before after
  git -C "$AI" fetch --quiet origin || { say failed "fetch in $AI"; return 1; }
  main=$(git -C "$AI" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)
  branch=$(git -C "$AI" branch --show-current)
  if [[ $branch != "${main#origin/}" ]]; then
    say blocked "$AI is on ${branch:-a detached commit}, not ${main#origin/}: the live skills are that branch's"; return 1
  fi
  if [[ -n $(git -C "$AI" status --porcelain --untracked-files=no) ]]; then
    say blocked "$AI has uncommitted edits"; git -C "$AI" status --short --untracked-files=no; return 1
  fi
  if [[ $(git -C "$AI" rev-list --count "$main..HEAD") != 0 ]]; then
    say blocked "$AI has local commits not in $main"; git -C "$AI" log --oneline "$main..HEAD"; return 1
  fi
  before=$(git -C "$AI" rev-parse --short HEAD)
  git -C "$AI" merge --quiet --ff-only "$main" 2>/dev/null ||
    { say blocked "$AI can't fast-forward to $main: untracked files in the way"; git -C "$AI" status --short; return 1; }
  after=$(git -C "$AI" rev-parse --short HEAD)
  "$AI/install.sh" --links-only >/dev/null || { say failed "relinking from $AI"; return 1; }
  [[ $before == "$after" ]] && say current "$after" || say updated "$before -> $after"
}

# One "name<TAB>login<TAB>why it is skipped" line per machine; "-" as the login when there is none.
machines() {
  python3 - "$CONFIG" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    for name, m in tomllib.load(f).get("machines", {}).items():
        os_name = m.get("os", "").lower()
        if os_name not in ("macos", "linux"):
            print(name, "-", os_name or "no os in the config", sep="\t")
        elif not m.get("login"):
            print(name, "-", "no login in the config", sep="\t")
        else:
            print(name, m["login"], "", sep="\t")
PY
}

sync_here || fail=1
[[ ${1:-} == --all ]] || exit "$fail"
[[ -f $CONFIG ]] || { say failed "no $CONFIG, so no other machines"; exit 1; }
self=$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].split(".")[0])' 2>/dev/null || hostname -s)
list=$(machines) || { say failed "can't read $CONFIG"; exit 1; }
while IFS=$'\t' read -r name login skip; do
  [[ -z $name || $name == "$self" ]] && continue
  [[ -n $skip ]] && { say skipped "$name: $skip"; continue; }
  # The repo is wherever that machine's setup link points; -n keeps ssh off this loop's stdin.
  out=$("$SSH" -n -o BatchMode=yes -o ConnectTimeout=10 "$login@$name" \
    'd=$(readlink -f ~/.claude/skills/setup 2>/dev/null) && [ -d "$d" ] || { echo "blocked    no setup skill linked"; exit 1; }
     [ -x "$d/sync.sh" ] || { [ "$(git -C "$d" branch --show-current)" = main ] && [ -z "$(git -C "$d" status --porcelain --untracked-files=no)" ] && git -C "$d" pull --quiet --ff-only >/dev/null 2>&1; }; [ -x "$d/sync.sh" ] || { echo "blocked    checkout has no sync.sh yet: pull it there by hand (not on main, edited, or offline from git)"; exit 1; }
     "$d/sync.sh"' 2>&1)
  code=$?
  if [[ $code == 255 ]]; then
    fail=1
    case $out in
      *"timed out"*|*"not resolve"*|*"No route"*|*"is down"*) say offline "$name: retry when it is back" ;;
      *) say failed "$name: ssh: ${out##*$'\n'}" ;;
    esac
  else sed "s/^/$name: /" <<<"$out"
    # Some machines' ssh reports 0 for every command, so the printed result decides.
    [[ $code == 0 ]] && grep -qE '^(current|updated) ' <<<"$out" || fail=1
  fi
done <<<"$list"
exit "$fail"
