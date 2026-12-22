---
name: device-test
description: >-
  Use when a build has to be tried on real machines: "build the package and
  install it on my Windows", "I'll install it myself, just copy it over", "test
  this on all my devices", "e2e on the Mac, Linux and Windows boxes", "put the
  old version back", "is the new build running there?", or "device-test".
  Covers installers, desktop apps, agents and CLIs on macOS, Linux and Windows
  machines the user owns. For a one-off command on a machine, use `machines`;
  for judging whether a merge request works, use `pr-verifier`.
---

# Device test

One build, tried on each of the user's machines, with each machine put back
afterwards. `machines` does the reaching, copying, sudo and consent; load it
first. A repo with its own verify or release skill decides how to build and what
to test: read that next.

## 1. Plan the machines

Check every machine at once and show one table before building:

| Machine | OS / arch | Online | Installed now | Who installs | Who tries it |
|---|---|---|---|---|---|

- Default to every machine whose OS the change touches. Offline ones stay in the
  table and are retried before the report.
- "I'll install it myself" means the user installs there; "I'll click through it"
  means you install and they try it. Otherwise you do both. Replacing what is there
  needs the user's yes, which covers the machines and the build it named.
- An install that is enrolled, signed in or in daily use: say so in the question,
  and offer a throwaway VM or a separate install path when the repo has one.

## 2. Build

Build each OS and arch once, on the user's own machines, not paid CI unless they
ask. Give every build a version no release has, so step 4 can tell the builds
apart: `1.4.2-test.<short sha>`, or an unused plain `X.Y.Z` where the format allows
only numbers (MSI). Record each file's sha256. An updater change needs two builds, a
test one that updates to a higher one, from a test feed, never the production one.

## 3. Install, the user's machines first

1. Save the way back: the installed version, its installer or package, and a copy
   of its config and data. Check that the way back works: an installer may refuse
   a downgrade, and an uninstall may unenroll. No way back means ask first.
2. Copy the build and compare its sha256 there.
3. Machines the user installs on or tries go **first**, so their part and your work
   on the others overlap. Tell them the file's full path or the window to open,
   what to click, and what they should see.
4. Poll that machine every minute, for up to 30 minutes, for the effect of their
   step (new version running, setting saved), and carry on by yourself when it
   appears. Ask only for what you can't observe: "did the dialog look right?"

## 4. Prove the new build is what runs

An installer that exits 0 proves nothing. On each machine check all three:

- the **running** process's executable path, and the version that file reports;
- its start time is after the install;
- no other copy: earlier test binaries on `PATH`, a second service, or an old
  process still holding the port.

Then run the repo's scenario and keep the output, log or screenshot. A failure is
diagnosed on that machine before you reinstall anything.

## 5. Put it back

Restore the saved version, remove test builds and files, and repeat step 4's check
for the old version. Put back config or data only where the test build changed it: keep
a copy of the current one first, and ask when the user has used the app since step 3,
because the saved copy would erase that. Skip only where the user said to leave
the new build. Do this after a failed test too, and on a machine the user is
trying only once they have finished there.

## 6. Report

```
Build 1.4.2-test.1a2b3c, from fix/tray-crash
| Machine | Installed by | Running version | Scenario | Left as |
| mac     | agent        | 1.4.2-test ok   | pass     | restored to 1.4.1 |
| win     | you          | 1.4.2-test ok   | FAIL: tray icon missing (log: …) | restored to 1.4.1 |
| linux   | -            | not run: offline (tried 14:05, 14:40) | - | untouched |
```

"Not run" is never a pass. Say which machine needs what from the user, if any.

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
