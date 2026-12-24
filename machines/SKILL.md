---
name: machines
description: >-
  Use when something has to happen on one of the user's own machines, or a
  machine has to be connected: "run this on my Mac", "which of my machines
  can…", "copy the build to the Mac", "is my Mac online", "add a machine",
  "connect my server to T3", "link both ways", "create this project on the
  server", "I don't see the machine in the app", "the environment is missing on
  my phone", "T3 broke after the update", or "machines". Connects over
  Tailscale SSH or T3 Code. To try a build across machines (install, check,
  restore), use `device-test`. For configuring Tailscale itself (ACLs, exit
  nodes, Serve, Funnel), use the `tailscale` skill.
---

# Machines

You work on the user's own machines from the one you are on. What each machine is
for lives in a config file; whether it is online right now you look up live, every
time. How you reach it is a **connection**: Tailscale SSH or T3 Code.

## Config

`~/.config/machines/config.toml`, one `[machines.<magicdns-host>]` table per
machine (`config/machines.toml.example` in this repo shows the keys: `os`,
`arch`, `login`, `role`, `installed`, `notes`). Stable facts only. Never IPs,
online state or last-seen times (those come from `tailscale status --json`),
and never a password, key or token. Machine facts live only there, never in
this skill or anywhere else in the repo.

- Missing: copy the example there and ask the user for their machines.
- A machine without `login` or `role`: ask the user for both before using it.
  Don't guess a login from a name or another machine.
- Learned something stable (a login that works, a tool's path, a policy
  refusal): update its table and say so in the report.

## Ground rules

- **Ask before changing anything installed** on a machine: a daemon, a launchd
  plist, a service, a package, a system setting. Say what changes, where the
  backup goes, and the restore command. Running a build you copied to a temp
  dir, or reading anything, needs no yes.
- **Sudo only through `request_secret`** with `delivery: "file"`, fed to `sudo -S`
  on the remote over ssh's stdin ([how](connections/tailscale.md)). Never ask for a
  password in chat, never copy the file to the remote, never put the password in
  argv, env or a log. No `request_secret` (not in T3): give the user the exact command to
  run in their own terminal.
- **Leave the machine as it was**, apart from what the user asked for. An install,
  a fix or a connection they requested stays; what you changed only to get there
  (a test build, a swapped service, a copied file) is restored or removed.
  Anything left changed goes in the report.
- **Ask everything at once, before starting**: missing logins, the yes for each
  change, the sudo secret. A deadline is no reason to skip any of them.
- **Waiting on the user** (sign in, click, power on): say what you're waiting for,
  then check for its effect yourself every minute or so, for up to 30 minutes.
  They shouldn't have to come back and say "check now". Ask only for what you
  can't see, such as their phone's screen.
- Phones and tablets are not run targets.

## 1. Pick the machine

Match the job against each machine's `os`, `arch` and `role` in the config, then check it
live:

```bash
tailscale status --json | python3 -c '
import json, sys
for p in (json.load(sys.stdin).get("Peer") or {}).values():
    print(p["DNSName"].split(".")[0], p["OS"], "online" if p["Online"] else "offline since " + p.get("LastSeen", "?"))'
```

Key on the first label of `DNSName` (the MagicDNS name, e.g.
`example-mac-1`); `HostName` is the machine's own name and often differs.
Offline: say since when, offer another machine with the same role, or wait for
the user. Never pick a machine the user didn't mean without saying so.

The machine you are on is `Self`, not a `Peer`: if it is the one they mean, run the
job here with no connection.

## 2. Choose the connection

Every connection answers the same operations. Read the file of the one you use, and the other when a step needs it:

| Operation | `tailscale`: a shell there, over SSH | `t3`: an agent there, in T3 Code |
|---|---|---|
| Set up | the `tailscale` skill, and a `login` in the config | server, link, pairing, sign-in, project |
| Check | ping, then `ssh … whoami` | the link answers and the project is there |
| Run | the exact command; you read its output | a task; the agent there decides the commands and reports |
| Copy files | `scp` | not offered: use `tailscale`, or a pushed branch for code |
| Sudo | `request_secret`, fed over ssh | not offered: use `tailscale` |
| Details | [connections/tailscale.md](connections/tailscale.md) | [connections/t3.md](connections/t3.md) |

- A known command, a build to copy, a measurement: `tailscale`, the default.
- Work that needs an agent beside the files (fix it there, investigate there), or
  the user wants the machine in their T3 app: `t3`.
- The user named one: use it. An operation it doesn't offer: say so and use the
  other for that step. Never switch silently because one failed.
- **Check** must pass before you run or copy anything. If it fails, Set up is next.

A new way to connect is a new file in `connections/` with these operations and a
column here; the rest of this skill stays as it is.

## 3. Change something installed (after the user's yes)

1. Back up to a new `/var/tmp/machines-<YYYYMMDD-HHMMSS>/` on the machine:
   `mkdir` without `-p`, so a rerun never copies the changed files over the
   originals, then `cp -p`.
2. Make the change; check the thing still works (health check, `launchctl
   print`, `systemctl status`).
3. When done, restore from the backup and check again, unless this change is what
   the user asked for. Then report the restore command, or for a new package the
   one that removes it.

## 4. Report

```
Machine: <magicdns-host> (<login>, <OS arch>), over <connection>
Ran: <what>, results in <file>
Changed: <what> — restored | left changed: <what, backup path, restore command>
Left behind: <files> | nothing
Config: <machine updated> | unchanged
```

## Failure modes

- **A connection fails**: its file lists each refusal and what to do.
- **A change broke the service**: restore from the backup at once, then report.

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
