---
name: perf-goal
description: >-
  Use when the user sets a number to reach and wants it worked until it is met:
  "set yourself a goal: under 100 MB and don't stop until it is achieved",
  "get the image below 1 GB", "each test under 10 s", "make it faster than
  main", "compare the time with and without this change set", "get me back
  with the benchmarks, then we take a call", or "perf-goal". Covers time,
  memory, binary or image size, and CI duration. Not for a slow bug with no
  target (diagnose it first), nor web vitals (`web-perf`).
---

# Perf goal

Reach a measured number, change by change, with the same measurement before
and after each one. WORKING_RULES.md §6 as a loop: no change without a number, no
claim without the method behind it.

## 1. Pin the goal

One line before any change, from the user's words and the code:

```
Goal: <metric> of <what> < <number> <unit>, measured by <command> on <machine>
```

- No number given ("make it faster"): ask for one, with a recommendation
  (for example "faster than main by 20 %"); in a T3 thread take your
  recommendation and state it. `feature-grill` covers the rest of a new
  feature; a goal alone needs only this line.
- **Machine:** the one the code runs on, by default this one. Main and the
  branch are always measured on the same machine. A per-platform target (an
  agent's memory on Windows) is measured on each machine in scope, through
  `machines`.

## 2. Measure the same way every time

- **The repo's own benchmark first:** `go test -bench`, a `make bench` or
  size target, the CI job's own timing. Otherwise write one command and keep
  it for the whole run:
  - time: the median of 5 runs after 1 warm-up;
  - peak memory: `/usr/bin/time -l` (macOS, maximum resident set size,
    bytes); `/usr/bin/time -v` (Linux, maximum resident set size, KB; on a
    minimal image without the `time` package, poll `VmHWM` in
    `/proc/<pid>/status` every 100 ms while it runs and keep the last value);
    Windows, the same loop in PowerShell: `$peak = 0; $n = 0; $p = Start-Process -PassThru <cmd>;
    while (!$p.HasExited) { try { $p.Refresh(); $peak = [math]::Max([long]$peak, [long]$p.PeakWorkingSet64); $n++ } catch {}; Start-Sleep -m 100 }`;
    fewer than 3 samples (`$n`) means the run was too short to catch its
    peak: say so rather than report it. Same for the Linux poll;
  - size, exact, never a rounded `-h` form: `du -sk` (KiB), `stat -f %z`
    (macOS) or `stat -c %s` (Linux) for bytes, `docker image inspect --format
    '{{.Size}}'` (bytes);
  - CI duration: the job's own timings from its last runs, plus one or two new
    runs per change; repeated runs on paid runners need a yes first.
- Measure **main** first (an existing main checkout, or a scratch worktree at
  `origin/<target>` after the §14 count), then the branch's current head. Record both with the spread (min–max). A difference
  inside the spread is noise; say so instead of claiming it.
- Never move the goalposts: no smaller input, no warmer cache, no flag the
  real run doesn't use. If the measurement itself was wrong, say so, fix it,
  and measure main again.

## 3. Find the cost before changing anything

Profile where the number goes (`go test -cpuprofile`, `pprof`, `py-spy`,
`python -m cProfile`, `docker history`, `du -a | sort -h`, a memory profile).
Change the largest item first. Name it in one line: "68 % of the time is the
`key not in seen` list scan".

## 4. Loop

For each change:

1. One change, the smallest that targets the item from step 3.
2. Run the tests; a faster wrong answer doesn't count.
3. Measure with the same command.
4. Kept (it moved the number beyond noise): in a T3 thread, commit it on a
   feature branch (made off main first if HEAD is main), with the before and
   after in the body; elsewhere keep it as its own diff and list it for the
   user to commit (§14). Not kept: undo that change's hunks only, and log why.

Stop when:

- **the goal is met**: report (step 5);
- **3 changes in a row** each gain under 2 % or within noise: stop and report
  with the numbers and the next idea, for the user to decide;
- **the next change crosses a boundary**: a new dependency, a schema or API
  change, dropping a feature, a cost: ask first (§13).

## 5. Report

```
Goal: peak RSS of `agent scan` < 100 MB on ct118 (/usr/bin/time -v, median of 5)
main 182 MB (180–185) → branch 94 MB (93–96): met
| # | Change | Before | After | Kept |
|---|---|---|---|---|
| 1 | stream the file instead of reading it whole | 182 MB | 121 MB | yes (a1b2c3d) |
| 2 | sync.Pool for buffers | 121 MB | 120 MB | no: noise |
| 3 | drop the duplicate rule cache | 121 MB | 94 MB | yes (d4e5f6a) |
Tests: go test ./... ok
```

The same table goes in the MR description's Testing section.

## Common mistakes

| Mistake | Instead |
|---|---|
| One run before, one after | Median of 5, with the spread. |
| Only the branch measured | Main first, same machine, same command. |
| "Should be faster now" | The number, or "not measured". |
| Five changes, then one measurement | One change, one measurement. |
| A smaller input to hit the target | The real input; say if the goal needs a different one. |
| Stopping at the first win | Keep going until the goal or the stop rule. |

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
