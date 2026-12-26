---
name: feature-grill
description: >-
  Use when the user asks to build, add or change a feature, before the first
  edit: "build X", "add a command that…", "I want X to…", "can you add…", "can
  we make it…", "lets make these changes", "set this a goal and work on it",
  "create me a plan for this", "grill me", or "feature-grill". Also when a
  feature grows out of a diagnosis ("fix it so that…"). Not for questions,
  "what are my options" research, bug diagnosis, a numeric goal with no
  feature choice (`perf-goal`), a one-line change with no
  choice in it, or a delegated child or helper session (it lists its open
  decisions in its report instead).
---

# Feature grill

Before building a feature, interview the user until every decision that is
theirs is settled, then build without guessing. Adapted from the `grilling`
and `grill-with-docs` skills (github.com/mattpocock/skills), tuned to what this
user has had to correct after the fact.

- **For features, this replaces `superpowers:brainstorming` and `grilling`:**
  don't load them as well.
- **In a T3 thread it is the exception to autonomous mode (WORKING_RULES.md §16):**
  "decide reversible choices yourself" does not cover the branches below; put
  them to the user.
- **Git, MR and ticket steps are not grill questions.** They follow §14, or
  §16 in a T3 thread.

## 1. Facts first: look up everything you can

Finding facts is your job, never the user's. Before the first round, read:

- the code the feature touches, its callers, and its tests;
- the existing **source of truth** for any data, config or list the feature
  needs: a config table, an upstream rule set, env, a manifest, a make target,
  an existing script, flag, key, skill or thread;
- the repo's and module's CLAUDE.md for decisions already made;
- when the user describes the flow they want, the current flow, so you can
  say where it differs;
- anything external (package versions, prices, API behaviour) through
  ~/.claude/RESEARCH.md; which machines are online through `machines`.

Do the lookups in this session; for broad research, offer `pair-programming`
once (§14). A lookup still running blocks only the questions that depend on
it: ask the rest now.

## 2. Open with the restatement

One message, in this order:

1. **What I understood:** the feature in two or three sentences.
2. **What I found:** the facts from step 1 that shape it, with paths, and
   where the current code differs from what they described.
3. **Round 1:** the questions (step 3).

## 3. Rounds over a decision tree

Each decision branches into the ones that hang off it. The **frontier** is
every open decision whose prerequisites are settled. Ask the whole frontier in
one round, then wait. A question that depends on another question still open
in this round waits for the next round.

Format every round like this, so the user can answer "1 yes, 2 B, 3 go with
yours":

```
**1. <title>.** <the question, with the options as A / B / C when there are any>
➡️ <your recommendation and the one-line reason>

**2. <title>.** …
```

- Word each question so "yes" takes your recommendation. Never ask without one.
- Plain words: name the thing ("a new `alerts` table"), not your shorthand.
- When a choice turns on cost or speed, back the recommendation with a quick
  measurement, or offer to benchmark both before they decide.
- At most 7 questions a round; the rest wait for the next round.
- An answer often adds a requirement ("yes, and also…"). Grow the tree with it.
- "Decide yourself", "go with your recommendations": take them, list them as
  decided, and move on.
- "Research 3" or "defer 3": start the lookup or note it as out of scope, and
  keep going with the rest.

## 4. The branches to walk

Walk each one. Ask only where the code, the docs or the user's words don't
already answer it, and where a wrong guess would mean rework. Ranked by how
often skipping it cost this user a rework:

1. **Source of truth and reuse.** Where each value, list or rule comes from;
   what existing script, flag, key, table, skill or tool it extends. Propose
   reuse from what step 1 found; never hard-code what a config already holds,
   and put a list that will grow in data, not code.
2. **Scope and packaging.** One case or every case of its kind; what is left
   out; which repos and modules change (and which must not); one MR, stacked,
   or a separate ticket for later.
3. **Names.** Commands, flags, functions, files, folders, statuses and
   user-facing terms. Propose them; ask what a term means when it could mean
   two things ("sandbox": a VM or a container?).
4. **Platforms.** macOS, Linux and Windows (and package formats): which are in
   scope, one implementation or per platform, and on which real machines it is
   tested (`device-test`). Recommend one code path with no per-platform
   branches; a branch the platform forces is a question.
5. **Who uses it and where it runs.** Audience and their access; host or VM,
   cloud or local, global or per project, public or private; which of the
   user's machines run it (the `machines` config has Linux and Windows ones,
   so a macOS-only keychain or tool is a question, not a default).
6. **What the user sees.** Which surface (menu, small window, full window),
   wording, placement, size, click, dismiss, grouping, what is already shown
   elsewhere and should not repeat, and the empty, slow and failed states (§8).
   For anything visual, ask for a reference app, or offer variants through
   `ui-variants` before building.
7. **The success check.** A measurable target with its number (size, memory,
   time) and the test that proves it: which kind (golden, CSV corpus, module,
   e2e), written failing first. Working toward the number is `perf-goal`.
8. **Config and precedence.** Env, file, flag: which wins, and what two
   conflicting inputs do.
9. **Rollout.** Live change or behind a flag: recommend live, and name
   CODING_STANDARD's flag rule when an existing flow changes, so the user
   decides (they have turned down flags nothing needed). Replace the old path
   or keep it as a fallback (recommend one path, not a mix); what happens to
   installs already out there; migrations and schema (§13).
10. **Layout and structure.** Where the code lives, layers, interfaces, tables:
    propose the shape before writing it.
11. **Failure modes, security, cost.** Walk §7, §11 and §15; ask only about
    the ones that apply. Any step that deletes or overwrites data is always a
    question.
12. **What the user does themselves.** Secrets (`request_secret` in T3, else
    the user enters them), prod changes, installs they want to click through.

Never ask: facts you can look up, what the repo's conventions already settle
(changelog, docs table, test location: just follow them), or whether to
continue.

## 5. Done, then build

The grill ends when the frontier is empty and the user says go. Send the
**brief** first, as one message:

```
**Building:** <one line>
**Decided:** <numbered decisions, each one line>
**Out of scope:** <list>
**Done when:** <the success checks>
```

Then carry it forward:

- **Ticket** (load `ticket-manager`): a ticket created now gets the brief as
  its description, with *Done when* as its acceptance criteria (`pr-verifier`
  reads them); a ticket that already exists gets the brief as a `$TM comment`.
- **Standing constraints** ("no docker", "go-re2 for speed"): offer them as
  one-liners in the repo's or module's CLAUDE.md, in the same MR, so later
  sessions keep them.
- **Glossary and ADRs:** when the repo has a `GLOSSARY.md` or `docs/adr/`, load
  `domain-modeling` and record resolved terms and qualifying decisions there.

While building, a new decision that is the user's (a branch above that nobody
answered): stop, ask it as a short round, and carry on with the parts that
don't depend on it. Never settle it in a footnote.

## Red flags

| Thought | Instead |
|---|---|
| "I'll go ahead unless you redirect me" | Ask the round and wait. |
| "Assumptions: done tickets hidden…" | A user-visible default is a question with a recommendation. |
| "Which file holds the config?" (to the user) | Look it up. |
| One question per message over many turns | The whole frontier in one round. |
| "Is macOS fine?" | Ask about every platform in scope. |
| "Shall I commit and raise the PR?" | Not a grill question: §14, or §16 in T3. |

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
