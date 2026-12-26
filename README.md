# ai-skills

Personal agent skills, one directory each.

## Skills graph

Solid arrows load or start the skill; the dashed one is an offer you decide on.

```mermaid
flowchart TD
  subgraph interactive["Interactive: you in a session"]
    raise[pr-raise]
    takeover[pr-takeover]
    pair[pair-programming]
    monitor[pr-monitor]
    prreview[pr-review]
    verifier[pr-verifier]
    setup[setup]
    devtest[device-test]
    grill[feature-grill]
    perf[perf-goal]
    variants[ui-variants]
  end
  subgraph services["Shared services"]
    tickets[ticket-manager]
    review[diff-review]
    sessions[session-manager]
    machines[machines]
  end

  raise -->|starts watch| monitor
  takeover -->|starts watch| monitor
  monitor -.->|offers handoff| takeover
  raise -->|link ticket| tickets
  monitor -->|sync status| tickets
  monitor -->|each new head| review
  monitor -->|watch helper| sessions
  takeover -->|reviewer| review
  takeover -->|helpers| sessions
  pair -->|reviewer| review
  prreview -->|delegates| review
  pair -->|helpers| sessions
  verifier -->|verifier, checker| sessions
  verifier -->|acceptance criteria| tickets
  setup -->|list changes| raise
  devtest -->|reach, copy, sudo| machines
  grill -->|brief to ticket| tickets
  grill -->|which machines| machines
  perf -->|per-platform runs| machines
  variants -->|native test builds| devtest
```

Every skill loads `skill-improve` when its output misses. `whatsapp-backup`, `oss-explore` and `proxmox-setup` have no other links.

## Setup

```bash
./install.sh                                   # from the repo root; symlinks skills into ~/.claude/skills, then runs setup/install.sh
$EDITOR ~/.config/ticket-manager/config.toml   # base_url (with /api), workspace_id, workspace_slug
$EDITOR ~/.config/machines/config.toml         # your tailnet machines: login, role, what's installed
```

After a skills PR merges, `setup/sync.sh --all` makes it live here and on every online machine in the machines config.

`install.sh` links the skills into `~/.codex/skills` too when Codex is installed. It also links `WORKING_RULES.md` (how agents work with me) and `CODING_STANDARD.md` into `~/.claude` and `~/.codex` and adds one line that points to each: `@WORKING_RULES.md` and `@CODING_STANDARD.md` in `~/.claude/CLAUDE.md`, read-this lines in `~/.codex/AGENTS.md`. `RESEARCH.md` is linked the same way, with a read-this line in both files and no import, so it loads only when there is research to do. Edit all three here, not the links; `CLAUDE.md` itself keeps only these lines and what is true for one machine.

Third-party plugins, skills and CLI tools are listed in `setup/third-party.json`; `setup/install.sh` installs them (`--check` only reports, and lists skill folders nobody recorded). Ask the `setup` skill to add one.

Optional: `pr-monitor/launchd/install-heartbeat.sh` restarts monitor loops that died and syncs tickets on merge, every 10 minutes (GitLab MRs, monitors on T3, macOS) (`--uninstall` removes it).

In `~/.claude/settings.json`, add pr-raise's guard so no MR is opened outside it:

```json
"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
  "command": "python3 ~/.claude/skills/pr-raise/hooks/mr_create_guard.py"}]}]
```
