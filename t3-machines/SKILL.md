---
name: t3-machines
description: >-
  Use when a machine, server user or project should be usable from T3 Code, or
  stopped being: "connect my server to T3", "add this machine to T3 over
  Tailscale", "link both ways", "create this project on the server", "I don't
  see the machine in the app", "the environment is missing on my phone", "T3
  broke after the update", or "t3-machines". Not for running a command on a
  machine (`machines`) or configuring Tailscale itself (`tailscale`).
---

# T3 machines

Make a machine and its projects usable from the user's T3 app, over Tailscale.

**Done means the user can start a chat there from the app.** `reachable` in a CLI
or API is not that. These are separate, and each can be missing while the rest work:

| Layer | Gives | Check |
|---|---|---|
| Server, on the tailnet | something to connect to | `t3 status`; the Serve URL answers from the other machine |
| Agent link, one per direction | agents on A can work on B | `t3 environment list` on A |
| App pairing, one per device | B shows in that app's pickers | the user sees it in the app |
| Provider sign-in, per OS user | a chat there runs | a one-line test thread completes |
| Project, per machine | something to pick | its name under that machine in the app |

"I don't see it" is nearly always the third or fourth row. Go down the table and
fix the first row that fails.

Use Tailscale. T3 Connect (`t3 connect`, `t3 up --connect`, and plain
`t3 up --yes` on a new machine) is only for a user who asks for it. Flags change
between versions: read `t3 <command> --help` there before using one from here.

## 1. Server

Run it as the login that owns the projects, never root, on loopback only. A second
OS user needs their own `t3` install, server and sign-ins; `t3` missing there:
install it the way T3's current docs say.

```bash
t3 service install
t3 up --no-lan                       # loopback only; restarts running agent turns
loginctl enable-linger "$USER"       # Linux: survives logout
tailscale serve status               # is 443 free, or another user's?
t3 pair --tailscale                  # publishes it with Tailscale Serve, prints a QR
```

Linger and Serve may need sudo: get it as `machines` says, or give the user the one
`ssh -t` command. Don't reach for
`tailscale set --operator`: it gives that login all of Tailscale, not only Serve.

- A restart (`t3 up`, `t3 service restart`, `t3 update`) stops every running agent turn
  on that machine, maybe your own. Check for running threads and ask first; do it last.
- Links refused though the server answers: update an old server, since early versions had
  links off by default, then look at `t3 policy show`. Don't hand-edit `settings.json`: one bad
  key and the server runs on defaults (`failed to parse settings.json` in its log).
- The app's discovery looks at the default HTTPS port, 443. A second OS user on the
  same host needs another one: add `--tailscale-serve-port 8443` to every `t3 pair`
  here, and add it in the app by its full URL, since it won't be discovered.

## 2. Links for agents

A link lets agents on one machine act on the other, and each direction is its own.
Make the ones the user asked for. "Connect" or "link" between two of their own
logins means both; if the other login may be another person's, link only towards it
and ask before giving it access back.

Use `t3_environment_link` on the machine you are on. For a direction or port it
can't do, mint a code on B and feed it to A through a pipe, so it stays out of the
chat and of process lists:

```bash
# on A; --from - reads "<url> <code>" lines
ssh B 't3 auth pairing create --ttl 10m --json' |
  jq -r '"https://<B>.<tailnet>.ts.net:<port> \(.credential)"' |
  t3 environment link --from - --access full-access
```

For the other direction, run the same from B. Links expire: report the date.

## 3. Pair the app

An agent link doesn't add the machine to the app's own list. Each device (desktop,
phone) pairs once. The user runs this in their terminal and scans the QR, or enters
the URL and code under **Settings → Environments → Add environment**:

```bash
ssh -t B t3 pair --tailscale --ttl 15m
```

A phone must be on the tailnet. Don't guess where a button is: read the app's
current screen if you can, or ask for a screenshot.

## 4. Sign in and add projects

- Provider sign-in belongs to that OS user: `ssh -t B claude auth login`, run by the
  user. A machine with no signed-in provider can be hidden from the pickers.
- `t3 project add <path>` on B, after cloning there. The same repo on two machines is
  two projects; that is expected.
- Start a one-line test thread on B in that project (`t3_thread_launch` with its
  `environmentId`), and settle it with `t3_thread_organize` once it answers.

## 5. After `t3 update`

An update can move the port or the listen address, which leaves Serve pointing at
nothing or opens the server to the network. Compare before and after:

```bash
ss -ltnp                       # macOS: lsof -nP -iTCP -sTCP:LISTEN; find the port Serve points at
tailscale serve status
```

Listening on `0.0.0.0` when it was loopback: `t3 up --no-lan`. Port changed: point
Serve at the new one, `tailscale serve --bg --https=<port> http://127.0.0.1:<new>`.

## Report

One row per table layer and direction, with what you saw, then the one thing the user
should look for: "In a new chat, pick <machine>, then <project>". Until they confirm,
say "waiting for you to see it in the app", never "done".

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
