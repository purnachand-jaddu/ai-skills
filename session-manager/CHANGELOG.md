2026-12-28: `sm workflow` starts, lists, answers, resumes and cancels T3 Code workflow runs, checking an answer against the open question first, and t3 is also found on the PATH. The assistant's inbox and listener each called the t3 CLI in their own way; one Linux host has no ~/.t3/bin
2026-12-22: `sm clean-worktrees` lists or removes worktrees that hold nothing (clean, merged, idle 24 h, no process inside, no ignored file lost beyond dependencies and caches), keeping branches. The ceiling warning named worktrees but nothing cleaned them, and the user approved removing clean merged ones all 5 times they were asked
2026-12-05: a `claude-haiku` agent (Claude Code on claude-haiku-5-5) for helpers that mostly poll and run scripts; pr-monitor's watch uses it. Every helper ran on Opus, including a monitor whose ticks were 31% of a month's spend
2026-11-22: a `<subject> question from the user:` message is recognised as a relayed question to answer, not an instruction; pr-monitor forwards user questions with that prefix
2026-11-16: scripts are called through ~/.claude/skills/<skill>/ instead of ~/codebase/ai-skills/, so the skill works wherever the repo is cloned. The repo path only held on one machine
2026-11-11: on t3 a reviewer settles its own thread after reporting; archive only one that didn't
2026-11-08: on t3, a finished monitor is settled rather than archived, and a thread can settle itself; user wanted monitor threads to settle when their MR merges
2026-11-06: shortened wording, no rule changed; user asked for fewer words
2026-11-06: on t3, archive a finished helper's thread before forgetting it; user saw finished reviewers pile up in the sidebar
