---
name: ui-variants
description: >-
  Use when the user wants to see a visual change before it is built or kept:
  "create couple of variations", "give me a mock-up", "I didn't like the width,
  make it more compact", "follow this style", "take reference from <app>",
  "screenshot it in light and dark so I can judge", "show me how it looks on
  Windows and Linux", or "ui-variants". Covers web pages, documents and native
  desktop UI (tray, notifications, windows), and mobile screens in a
  simulator or emulator. Not for building a design system
  or a page from scratch with no choice to make (`frontend-design`).
---

# UI variants

Build two or three variants of one visual change, show them side by side in
every state that matters, and keep only the one the user picks. The user
judges from screenshots, not descriptions.

## 1. Pin what varies

One line before building: what changes between the variants, and what stays
fixed.

```
Varies: width and padding. Fixed: wording, icon, position, colours.
```

- **Change only what was asked.** "More compact" varies size and spacing; the
  wording, icon and layout stay as they are unless the user named them. A
  variant that needs a wording change says so as its own line, with the old
  and new text.
- A reference ("like Granola", a screenshot): name the two or three traits
  taken from it.
- **2 variants by default, 3 when asked**, plus the current one as the
  baseline. Each one is a real choice, not a nudge of a few pixels.

## 2. Build them where they will run

- **Web pages and documents:** static HTML mock-ups, one file per variant in a
  scratch folder (not the repo), using the page's own CSS and tokens.
- **Native desktop UI** (tray, notifications, windows): real code on the
  feature branch, with the variant picked at run time (an env var or a
  variant file only the test build reads), so one build per platform shows
  them all. An app started by launchd, a login item or a Run key doesn't see
  a shell env var: relaunch it per variant (`open --env` on macOS, or the
  binary directly), or use the file. `device-test`
  builds, installs it and puts the old version back. An HTML mock-up can't
  show a native widget, so it never stands in for one.
- **Mobile screens:** real code in a simulator or emulator, through T3's
  device tools (`device_open`, `device_screenshot`).

## 3. Screenshot every state

For each variant, in **light and dark**, at the **real position and size**
(the corner it appears in, at the window size people use, not a cropped
element):

- **HTML mock-ups:** `html_preview` with `appearance` light and dark, at the
  page's width and at `width: 390`. A live page: `preview_*`
  (`preview_set_appearance`, `preview_resize`, `preview_snapshot save=true`),
  closing the tab you opened; `ego-browser` only outside T3.
- **Native, macOS:** in the logged-in GUI session (Screen Recording
  permission), `screencapture -x <file>`; the theme with `osascript -e 'tell
  app "System Events" to tell appearance preferences to set dark mode to
  true'` (`false` for light). Note the user's theme first and put it back.
- **Native, Linux and Windows desktops:** an SSH session can't see the user's
  desktop. Ask the user to take them, naming each file, the variant to set and
  the theme, or skip that platform and say so.
- **Mobile:** switch light and dark with the bound `agent-device` command
  from `device_open` (check its `help` for an appearance setting), or in the
  device's Settings app, then `device_screenshot`.
- Include the states the change touches: long text, the empty state, two
  stacked at once.

Name the files `<variant>-<platform>-<light|dark>.png`.

## 4. Show and wait

One comparison, variants as columns and states as rows, with the baseline
first:

- **T3:** one page through `html_preview`, then `html_render`: the HTML
  mock-ups themselves side by side, or the PNGs by absolute path.
- **Elsewhere:** the folder of PNGs and its path.

Under it, one line per variant (what it changes, its trade-off) and your pick:

```
A 320 px, same layout: safest. B 280 px, × replaces Dismiss: recommended,
clearly smaller and still readable. C pill: smallest, breaks on long text.
➡️ B
```

Then wait. Nothing is applied before the pick.

## 5. Apply the pick, remove the rest

- Apply the picked variant in the real code; drop the variant switch and the
  others' code.
- Delete the scratch mock-ups and screenshots of the variants not picked; keep
  the picked one's screenshots for the MR description (before and after).
- Theme switched on a machine: check it is back to what the user had.
- "Mix A's width with B's icon": that is a new variant. Build and screenshot
  it before applying.

## Common mistakes

| Mistake | Instead |
|---|---|
| Light mode only | Light and dark, every variant. |
| One platform | Every platform in scope. |
| A cropped element | The real position and size. |
| Rewording while resizing | Keep what wasn't asked; flag a needed change. |
| Applying the recommendation | Wait for the pick. |
| Variants left in the repo | Remove the ones not picked. |

## When the output misses

If the user is unhappy with what this skill produced, load the `skill-improve` skill.
