2026-12-28: added `tm me`, `assignee_id` on `tm get` and `by_id` on `tm history`, so a caller can tell the user's own tickets and comments from others'; the assistant workflows had their own Kaneo client for this. `tm history` lists a comment once (Kaneo also reports it as activity), with its author's name, and an imported comment no longer counts as the importer's
2026-12-11: the Kaneo key is also read from ~/.config/ticket-manager/kaneo-api-key (after KANEO_API_KEY, before the keychain), and `tm reset-key` removes that file too and no longer fails without a keychain. ct118 has no keychain and had to export the variable in every shell
2026-11-24: actions the user's instructions pre-authorise stand in for a yes: Start skips the ask, Link takes a plain match or creates, defaults to Fixes and picks the module's project. ticket creation was approved every time it was asked in the T3 threads
2026-11-16: scripts are called through ~/.claude/skills/<skill>/ instead of ~/codebase/ai-skills/, so the skill works wherever the repo is cloned. The repo path only held on one machine
2026-11-06: always give the ticket's full link, not its key or title alone (asking, creating, reporting, MR description); user wanted the whole link
2026-11-06: shortened wording, no rule changed; user asked for fewer words
2026-11-06: added comment, move, health, labels, stdin descriptions and a clear no-keychain error; the agent fleet now uses tm instead of its own client
2026-11-06: fixed the crash on import before Python 3.14 (`list` method hid the builtin in annotations); tm failed on Linux VMs
