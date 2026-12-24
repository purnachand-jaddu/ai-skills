# Connection: tailscale

A shell on the machine, by SSH over the tailnet. Every ssh and scp is
non-interactive (`$O` below), so a prompt or an asleep machine fails fast instead
of hanging.

## Check

```bash
H=<login>@<magicdns-host>; O="-o BatchMode=yes -o ConnectTimeout=10"
tailscale ping -c 1 --until-direct=false --timeout 5s <magicdns-host>   # a relayed (DERP) pong counts
ssh $O "$H" 'uname -sm; whoami'   # Windows: 'ver & whoami'
```

Both must pass before you run anything. See Failure modes for each refusal.

## Run

```bash
ssh $O "$H" '<command>'
```

- macOS logins run zsh: an unmatched glob aborts the whole command
  (`no matches found`). Use `find`, quote the glob, or wrap in `bash -c '…'`.
- A non-login shell may not have Homebrew on `PATH`: use the full paths
  under `installed`.
- Some machines' SSH reports exit code 0 for every command. When success matters, print
  it: `<command>; echo "exit=$?"`.
- A job longer than a few minutes: `nohup <cmd> > /tmp/<job>.log 2>&1 &`, then
  poll the log, so a dropped connection doesn't kill it. Tell the user the
  expected time at the start, then `<done>/<total>, <failed> failed, <time left>`
  about every 10 minutes and as soon as something fails.

## Copy files

```bash
scp $O ./build/app "$H":/tmp/                 # to the machine
scp $O "$H":/tmp/<job>.log <scratchpad>/      # results back
```

Cross-compile for the target's arch from Check (`uname -m`: `arm64` →
`GOARCH=arm64`). Put copies in `/tmp` (or `%TEMP%` on Windows), never over an
installed binary without "Change something installed" in SKILL.md. Only when scp is
refused, `tailscale file cp <file> <magicdns-host>:` sends it by Taildrop; it lands in
the receiver's Taildrop folder (Downloads on macOS) and needs the user to find it.

## Sudo

Check first: `ssh $O "$H" 'sudo -n true'`. Passes: no secret needed; run
`sudo` without `-S -p ""` and without `< "$file"`. Otherwise
call `request_secret` (label "sudo password for <login>@<host>", `delivery:
"file"`, the reason naming the commands), then:

```bash
ssh $O "$H" 'sudo -S -p "" sh -c "<cmd1> && <cmd2>"' < "$file"
```

The password goes over ssh's stdin to sudo and nowhere else. Each ssh is a new
session, so every sudo call feeds the file again; group commands to need fewer.
The command can't read stdin itself. `rm -f "$file"` once the last sudo call
is done.

Windows has no sudo, but an admin's ssh session is usually elevated already.
Check: `ssh $O "$H" 'net session >nul 2>&1 && echo elevated || echo limited'`.

- `elevated`: run the step yourself over ssh (`msiexec /i <msi> /qn /norestart
  /l*v <log>`, `sc.exe`), after the user's yes. Record it in the config's `notes`.
- `limited`, or anything else (a PowerShell default shell can't parse that line): ask the user to run it in their own admin terminal, and give the
  exact command.

## Example: time a daemon over SSH on a real Mac

Does a change to a daemon (new binary and launchd plist) keep its local
health endpoint fast while it is busy? Time it on the installed daemon, then
on the new one, on the config's macOS e2e machine. The swap replaces two
installed files, so it needs the user's yes (SKILL.md, "Change something installed"), asked up front with the
sudo secret. Names, paths and the port come from the project being tested.
A full build test across machines, with the old version put back, is
`device-test`'s job.

```bash
H=<login>@<mac>; O="-o BatchMode=yes -o ConnectTimeout=10"   # from the config, checked first
B=/var/tmp/machines-$(date +%Y%m%d-%H%M%S)   # new per run: a rerun never backs up the swapped files
P=/Library/LaunchDaemons/com.example.agent.plist; BIN=/usr/local/bin/agent

# build and copy (Copy files), from the change's checkout
GOOS=darwin GOARCH=arm64 go build -o /tmp/agent ./cmd/agent
scp $O /tmp/agent ./com.example.agent.plist "$H":/tmp/

# health 20 times during one job; "job-done" marks samples after it ended
measure() { ssh $O "$H" '
  U=http://127.0.0.1:8080
  for i in $(seq 30); do curl -sf -m2 -o /dev/null $U/health && break; sleep 1; done
  curl -s -X POST $U/job -o /dev/null & S=$!
  for i in $(seq 20); do
    curl -s -o /dev/null -m10 -w "%{time_total} %{http_code}" $U/health
    kill -0 $S 2>/dev/null && echo " busy" || echo " job-done"
    sleep 0.5
  done; wait'; }
measure > before.txt

# swap (SKILL.md, "Change something installed"): back up both files first; set -e stops before any change if that fails
ssh $O "$H" "sudo -S -p '' sh -c 'set -e; mkdir -m 700 $B; cp -p $P $BIN $B/
  launchctl bootout system $P || true
  install -m 755 /tmp/agent $BIN; install -m 644 /tmp/$(basename $P) $P
  launchctl bootstrap system $P'" < "$file"
measure > after.txt

# restore, check, clean up
ssh $O "$H" "sudo -S -p '' sh -c 'set -e; launchctl bootout system $P || true
  cp -p $B/agent $BIN; cp -p $B/$(basename $P) $P; launchctl bootstrap system $P'" < "$file"
rm -f "$file"
ssh $O "$H" 'sleep 5; curl -sf -m5 http://127.0.0.1:8080/health' &&
  ssh $O "$H" 'rm -f /tmp/agent /tmp/com.example.agent.plist'
```

Report median and max of each file (20 samples: no p95), how many samples
were `job-done` or not `200`, and whether the restore's health check passed.
Keep `$B` until the user has seen the report.

## Failure modes

- **`tailnet policy does not permit you to SSH as user`**: wrong login for
  this machine. Use the config's `login`; note the refused one in `notes`.
- **`Tailscale SSH requires an additional check`** with a URL: give the user
  the URL to approve, then retry once. Don't loop.
- **`Permission denied (publickey)`** or **`Host key verification failed`**:
  report it. Don't edit `~/.ssh/known_hosts` or add keys without a yes.
- **Ping times out but status says online**: report it; try once more after a
  minute. Don't fall back to the machine's public IP.
- **`sudo: a password is required`** after feeding the file: wrong password or
  the login isn't an admin. Ask once more through `request_secret`, then stop.
