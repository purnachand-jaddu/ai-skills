#!/usr/bin/env bash
# Symlink every skill into ~/.claude/skills (and ~/.codex/skills when Codex is installed), link WORKING_RULES.md, CODING_STANDARD.md and RESEARCH.md for Claude and Codex, seed the ticket-manager and machines configs, then run setup/install.sh. --links-only skips that last step.
# Safe to re-run. Never overwrites a real (non-symlink) directory or an existing config; only appends one line per linked doc to CLAUDE.md / AGENTS.md.
set -euo pipefail
AI="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"

branch="$(git -C "$AI" branch --show-current 2>/dev/null || true)"
[ "$branch" = main ] || echo "warning: $AI is on '${branch:-a detached commit}', not main: the linked skills are that branch's" >&2

link_skills() {
  local target=$1 link dir name
  mkdir -p "$target"
  # remove links to skills that were renamed or deleted in this repo
  for link in "$target"/*; do
    if [ -L "$link" ] && [[ "$(readlink "$link")" == "$AI"/* ]] && [ ! -e "$link" ]; then
      rm "$link"; echo "removed stale link $link"
    fi
  done
  for dir in "$AI"/*/; do
    [ -f "$dir/SKILL.md" ] || continue
    name="$(basename "$dir")"; link="$target/$name"
    if [ -e "$link" ] && [ ! -L "$link" ]; then
      echo "skip $name: $link exists and is not a symlink" >&2; continue
    fi
    ln -sfn "${dir%/}" "$link"; echo "linked $link -> ${dir%/}"
  done
}
link_skills "$SKILLS_DIR"
[ ! -d "$HOME/.codex" ] || link_skills "$HOME/.codex/skills"

TM_CONFIG="$HOME/.config/ticket-manager/config.toml"
if [ ! -f "$TM_CONFIG" ]; then
  mkdir -p "$(dirname "$TM_CONFIG")"
  cp "$AI/config/ticket-manager.toml.example" "$TM_CONFIG"
  echo "created $TM_CONFIG — set base_url, workspace_id and workspace_slug"
fi

M_CONFIG="$HOME/.config/machines/config.toml"
if [ ! -f "$M_CONFIG" ]; then
  mkdir -p "$(dirname "$M_CONFIG")"
  cp "$AI/config/machines.toml.example" "$M_CONFIG"
  echo "created $M_CONFIG — list your machines"
fi

# Links a repo doc into an agent's config dir and adds its reference line to that agent's instructions file once.
link_doc() {
  local doc=$1 dir=$2 file=$3 line=$4 link="$2/$1"
  [ -d "$dir" ] || { echo "skip $doc for $dir: not installed; re-run after installing it"; return 0; }
  if [ -e "$link" ] && [ ! -L "$link" ]; then echo "skip $link: exists and is not a symlink" >&2; return 0; fi
  ln -sfn "$AI/$doc" "$link"
  touch "$dir/$file"
  grep -qxF "$line" "$dir/$file" || { printf '\n%s\n' "$line" >> "$dir/$file"; echo "added $doc to $dir/$file"; }
}
link_doc WORKING_RULES.md "$HOME/.claude" CLAUDE.md "@WORKING_RULES.md"
link_doc WORKING_RULES.md "$HOME/.codex" AGENTS.md "Follow the working rules in ~/.codex/WORKING_RULES.md; read them at the start of every session."
link_doc CODING_STANDARD.md "$HOME/.claude" CLAUDE.md "@CODING_STANDARD.md"
link_doc CODING_STANDARD.md "$HOME/.codex" AGENTS.md "Follow the coding standard in ~/.codex/CODING_STANDARD.md; read it before you write code."
link_doc RESEARCH.md "$HOME/.claude" CLAUDE.md "Before you state facts that change over time (prices, versions, licences), check a claim, compare options or settle feasibility, read ~/.claude/RESEARCH.md and follow it."
link_doc RESEARCH.md "$HOME/.codex" AGENTS.md "Before you state facts that change over time (prices, versions, licences), check a claim, compare options or settle feasibility, read ~/.codex/RESEARCH.md and follow it."
grep -qx '## 16. Autonomous Mode (T3 Threads)' "$HOME/.claude/CLAUDE.md" 2>/dev/null &&
  echo "warning: ~/.claude/CLAUDE.md still holds pasted working rules: delete them, WORKING_RULES.md is imported" >&2

[ "${1:-}" != --links-only ] || exit 0

# third-party plugins, skills and tools (setup/third-party.json)
"$AI/setup/install.sh"
