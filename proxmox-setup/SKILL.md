---
name: proxmox-setup
description: >-
  Set up and look after a Proxmox VE host. Setup: a least-privilege user,
  resource pool, role and API token for disposable test VMs, a KVM check, and
  reaching a host only visible through a jump machine. Daily work: list what
  runs in each container and VM, label them, find why the host is slow, and
  clean up dead tunnels. Use whenever someone needs a Proxmox API token, has a
  Proxmox host and password but no token, wants agents or a test harness to
  clone VMs, connects a tool to a bare-metal Proxmox server, or asks "what is
  running on my Proxmox", "which container is this service in", "why is the
  Proxmox so slow", or "remove the old tunnels", even if they never say "API
  token".
---

# Proxmox setup

Setup turns a root login into a narrow API token, so automation never holds the root password again. The token can only touch VMs in one pool.

## What you need

- Where the API is: `https://<host>:8006`. It may be reachable only from another machine; see step 1.
- The root password, entered through the harness's secure secret prompt and delivered as a file. Never ask for it in chat: chat is stored, and this password owns the whole host.
- Python 3 on this machine. `scripts/proxmox_setup.py` uses only the standard library.

## Set up automation

**1. Reach the API.** If this machine cannot reach port 8006, tunnel through a machine that can, and use `https://127.0.0.1:18006` from then on:

```bash
ssh -N -L 127.0.0.1:18006:<proxmox-ip>:8006 root@<jump-host>
```

A container on the host is a good jump machine: its default gateway is often the host. The host itself does not need to join the VPN.

**2. Check, changing nothing.** The first run shows the certificate fingerprint and stops, before any password:

```bash
python3 scripts/proxmox_setup.py check --url <url>
```

The certificate is self-signed, so the fingerprint is the only proof this is their host. Show it, and have the user compare it with the node's **System > Certificates**. Only after their yes, use it with the password file from the secret prompt, here and in every later command:

```bash
python3 scripts/proxmox_setup.py check --url <url> --fingerprint <sha256> --password-file <file>
```

It prints the version, nodes, whether KVM is available, and the storages that hold VM disks. Show the user the storages.

**3. Apply.** Confirm the storage with the user, because clones will use its space.

```bash
python3 scripts/proxmox_setup.py apply --url <url> --password-file <file> \
  --fingerprint <sha256> --storage <storage> --token-out ~/.config/proxmox/verifier.token
```

It creates what is missing and leaves the rest: user `verifier@pve`, pool `verifier`, role `VerifierRole`, the grants, and a token. Rerunning is safe. The token value appears once and goes to `--token-out` with mode 600; it is never printed, so do not `cat` it into the conversation.

If the token already exists its value cannot be read back, and the script stops. Use `--rotate` only after checking nothing still depends on the old one.

**4. Finish.** The script has already proved the token works by calling the API with it. Tell the user:

- the token ID, the token file path, and the node name
- that templates must join the pool before they can be cloned: `python3 scripts/proxmox_setup.py add-vm --url <url> --fingerprint <sha256> --password-file <file> --vmid <id>`. This needs the root login, because the token cannot change the pool, so keep the password file until templates are added

## Template

`scripts/build_template.py` turns an Ubuntu cloud image into a desktop template and proves the session starts before freezing it. It needs the root login and the guest's address, gateway and bridge. Do not use the user name `admin`: Ubuntu already has that group, so cloud-init cannot create the user. If it stops midway, the half-built VM stays: show it to the user, and
rerun only after they have it deleted, or with another `--vmid`.

## Daily operations

The automation token sees only its pool, so it can't answer "what is running on my
host". The API with the root login lists the guests. What runs inside a container needs
`ssh root@<host>` and `pct exec <id> -- <command>`, with a key: if there is none, the
user runs `ssh-copy-id root@<host>` once. Never pass the password to ssh. Reading needs no further question; every change does.

**Inventory.** One row per guest: id, name, state, what it serves (listening ports,
containers, units), where it is reached from, and its disk and memory. Check inside
the guest: names and old notes go stale. Say which guests you couldn't look into.

**Labels.** Save the current tags and descriptions to a file first, so the change can
be undone. Then set tags for search and a short description with what the guest runs
and its address. Never a password or token: anyone with audit rights reads them.

**Slow host.** Measure before suggesting anything, disk first, because one guest's
writes slow every other:

1. I/O per guest over about 30 seconds (difference of `diskread` and `diskwrite`), and
   `iostat -x 5 3` on the host for how busy the disk is.
2. I/O wait, then swap activity (`vmstat 5 3`), then CPU per guest.
3. Memory last: a guest's "used" in Proxmox includes its page cache, so 90% can be
   healthy. Compare with `free -m` inside the guest.

Name the guest and process responsible, with the numbers, before proposing a fix.

**Old Cloudflare tunnels.** `cloudflared tunnel list` and `tunnel info <name>` show
connections, `cloudflared tunnel delete <name>` removes one. A tunnel is a candidate when it is down with no
connections. List candidates with their hostnames and last connection, and delete
only those the user names, checking each is still down right before. Deleting a
tunnel leaves its DNS records behind: list those too.

## When it stops

| Message | Meaning | What to do |
|---|---|---|
| `two-factor` | Root has 2FA, which password login cannot pass | Run the printed `pveum` commands in the node's **Shell** in the web UI, then paste nothing back: ask for the token through the secret prompt |
| `authentication failed` | Wrong password, or a realm other than `pam` | Retry through the secret prompt; set `--login user@realm` if needed |
| `fingerprint mismatch` | A different certificate answered | Stop and ask the user. Do not retry without the pin |
| `already has other rights`, `also held by` | The user or role is shared, so the token would get more than its pool, or others would change | Pick another `--user` or `--role` |
| `in the pve realm` | `--user` names a login such as `root@pam`, whose token would hold every right | Use a user of its own, such as `verifier@pve` |
| `pick a storage` | Several storages could hold VM disks | Ask the user which one |
| `no KVM` | Virtualization is off in the BIOS, or this is a nested host | Tell the user. VMs would be too slow to test on |

## Scope of the token

Create, clone, start, stop and delete VMs in the pool, read their guest agent, and open their console. It cannot touch containers or VMs outside the pool, users, or host settings. `screendump` is left out on purpose: it needs `Sys.Modify`, and the file lands on the host, where the API cannot fetch it. Capture screenshots from inside the guest or over the console.

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
