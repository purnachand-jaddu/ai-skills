#!/usr/bin/env bash
# Runs setup/sync.sh against two fake machines, each with its own HOME and clone; ssh is a stub. Touches nothing outside a temp folder.
set -uo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
G=(git -c user.name=t -c user.email=t@example.com)
failed=0
check() { # name, wanted pattern, output
  if grep -qE -- "$2" <<<"$3"; then echo "ok   $1"; else failed=1; printf 'FAIL %s: want /%s/ in:\n%s\n' "$1" "$2" "$3"; fi
}
run() { HOME=$T/here SYNC_SSH=$T/${STUB:-ssh} "$T/here/ai/setup/sync.sh" "$@" 2>&1; echo "exit $?"; }

git init -q --bare -b main "$T/o.git"
mkdir "$T/seed"; git -C "$SRC" ls-files -co --exclude-standard -z | tar -C "$SRC" --null -T - -cf - | tar -C "$T/seed" -xf -
cd "$T/seed" || exit 1
git init -q -b main; git add -A; git rm -q --cached setup/sync.sh; "${G[@]}" commit -qm "before sync.sh"; git add -A; "${G[@]}" commit -qm init; git remote add origin "$T/o.git"; git push -q origin main
for m in here far; do
  mkdir -p "$T/$m/.claude" "$T/$m/.codex"; git clone -q "$T/o.git" "$T/$m/ai"
  HOME=$T/$m "$T/$m/ai/install.sh" --links-only >/dev/null 2>&1
done
mkdir -p "$T/here/.config/machines"
cat > "$T/here/.config/machines/config.toml" <<'TOML'
[machines.far]
os = "linux"
login = "u"
[machines.gone]
os = "macOS"
login = "u"
[machines.denied]
os = "linux"
login = "u"
[machines.win]
os = "windows"
login = "u"
[machines.nologin]
os = "linux"
TOML
cat > "$T/ssh" <<STUB
#!/usr/bin/env bash
case "\$*" in
  *u@gone*) echo "ssh: connect to host gone port 22: Operation timed out" >&2; exit 255 ;;
  *u@denied*) echo "u@denied: Permission denied (publickey)." >&2; exit 255 ;;
  *u@win*) echo "windows was called" ;;
esac
HOME=$T/far bash -c "\${@: -1}"
STUB
chmod +x "$T/ssh"

out=$(run --all)
check "nothing new" '^current ' "$out"
check "other machine" '^far: current ' "$out"
check "offline" '^offline +gone' "$out"
check "login refused is not offline" '^failed +denied: ssh: .*Permission denied' "$out"
check "windows skipped" '^skipped +win: windows' "$out"
check "no login skipped" '^skipped +nologin' "$out"
check "a machine missed fails the run" '^exit 1' "$out"
check "alone, all is well" '^exit 0' "$(run)"

for f in WORKING_RULES CODING_STANDARD; do # after a reinstall on both machines
  check "$f imported once for Claude" '^1$' "$(grep -cx "@$f.md" "$T/far/.claude/CLAUDE.md")"
  check "$f named once for Codex" '^1$' "$(grep -c "~/.codex/$f.md" "$T/far/.codex/AGENTS.md")"
  check "$f readable by Claude and Codex" '^2$' "$(cat "$T"/far/.{claude,codex}/$f.md | grep -cxF "$(head -1 "$SRC/$f.md")")"
done
echo '## 16. Autonomous Mode (T3 Threads)' >> "$T/here/.claude/CLAUDE.md"
check "pasted rules flagged" 'still holds pasted working rules' "$(run)"

mkdir new-skill; printf -- '---\nname: new-skill\ndescription: x\n---\n' > new-skill/SKILL.md
git add new-skill; "${G[@]}" commit -qm new; git push -q origin main
out=$(run --all)
check "merged skill pulled" '^updated ' "$out"
check "merged skill pulled there" '^far: updated ' "$out"
for l in {here,far}/{.claude,.codex}; do check "linked in $l" yes "$([[ -f $T/$l/skills/new-skill/SKILL.md ]] && echo yes)"; done

F=$T/far/ai; git -C "$F" reset -q --hard "$(git rev-list --max-parents=0 HEAD)"; echo x >> "$F/README.md"
check "old checkout with edits is not pulled" '^far: blocked .*no sync.sh yet' "$(run --all)"; check "old checkout edit kept" x "$(tail -1 "$F/README.md")"
sed '$s/$/; exit 0/' "$T/ssh" > "$T/lossy-ssh"; chmod +x "$T/lossy-ssh"
printf '[machines.far]\nos = "linux"\nlogin = "u"\n' > "$T/far-only.toml"
check "blocked fails the run when ssh loses the exit code" '^exit 1' "$(MACHINES_CONFIG=$T/far-only.toml STUB=lossy-ssh run --all)"
git -C "$F" checkout -q README.md; check "old clean checkout is pulled" '^far: current ' "$(run --all)"
check "healthy machines pass the run" '^exit 0' "$(MACHINES_CONFIG=$T/far-only.toml STUB=lossy-ssh run --all)"

A=$T/here/ai
git -C "$A" switch -qc wip; check "on a branch" '^blocked .*is on wip' "$(run)"; git -C "$A" switch -q main
echo x >> "$A/README.md"; check "edited" '^blocked .*uncommitted edits' "$(run)"; check "edit kept" x "$(tail -1 "$A/README.md")"; git -C "$A" checkout -q README.md
"${G[@]}" -C "$A" commit -q --allow-empty -m mine; check "local commit" '^blocked .*local commits' "$(run)"; git -C "$A" reset -q --hard origin/main
mkdir another; echo x > another/f; git add another; "${G[@]}" commit -qm another; git push -q origin main
mkdir "$A/another"; echo mine > "$A/another/f"; check "untracked file in the way" '^blocked .*untracked' "$(run)"; check "untracked file kept" mine "$(cat "$A/another/f")"
exit "$failed"
