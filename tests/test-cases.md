# Trigger test cases

Judged by hand from the descriptions of harness-audit, portable-harness, consistent-code-review and tune-skill (not run in a live agent).

| # | Message | Expected skill | Pass condition | Hand result |
| --- | --- | --- | --- | --- |
| 1 | "My CLAUDE.md is 400 lines now, help me cut it down" | harness-audit | report flags check 3; nothing edited before approval | pass |
| 2 | "Which of my MCP servers am I actually using?" | harness-audit | lists servers with call counts from sessions | pass |
| 3 | "Audit my agent setup in this repo" | harness-audit | report has a Score x/6 and a "Not checked" section | pass |
| 4 | "Claude keeps making the same mistakes and I can't tell which rule is missing" | harness-audit | mines sessions before proposing any rule | pass (close to portable-harness's "keeps ignoring conventions") |
| 5 | "Feels like the agent got dumber since I added all those rules" | harness-audit | runs inventory before giving any opinion | pass |
| 6 | "Set up agent rules for this repo" | portable-harness | harness-audit does not trigger | pass |
| 7 | "My CLAUDE.md is 900 lines and Claude still gets env vars wrong" | portable-harness | harness-audit does not trigger (named area) | pass, closest call: "too long" matches both; the "named problem area" Not-for decides it |
| 8 | "Review this PR for bugs" | consistent-code-review | harness-audit does not trigger | pass |
| 9 | "My recruiter-lens skill fires on the wrong requests" | tune-skill | harness-audit does not trigger | pass |
| 10 | "Audit my site's SEO" | searchfit-seo:seo-audit | shares "audit"; harness-audit does not trigger | pass |

## Boundary pairs

| Message | Should trigger | Why |
| --- | --- | --- |
| "My CLAUDE.md is a mess, what should go?" | harness-audit | existing setup, judge and remove |
| "Write me a CLAUDE.md for this project" | portable-harness | nothing to audit, writes setup |
| "Which of my rules actually do anything?" | harness-audit | verdict on existing rules |
| "Claude keeps hitting the real Stripe API in tests" | portable-harness | named area with a ready guardrail recipe |
| Spanning: "Clean up my harness, then add the guardrails it's missing" | harness-audit → portable-harness | audit first; `action: handoff` findings go over in the HARNESS-AUDIT HANDOFF block |

## Script tests (run)

- `inventory.py` on a fixture repo (140-line CLAUDE.md, 1 hook, 3 MCP servers, 1 rules file): totals correct.
- `mine_sessions.py` on 4 fixture sessions: a correction repeated 3× across 3 sessions is marked `repeated`; a 2× one is not; tool counts correct; a missing sessions folder returns a skip note with exit 0.
- `inventory.py` scope (`tests/test_inventory.py`, 5 more cases): an out-of-scope linked folder, linked files and a linked rules folder are listed as skipped and never opened (their targets are FIFOs, so a read would hang the test); `--allow` adds a root; a global install linked from `~/.agents/skills` is counted. All five fail or hang on the previous commit.
- `inventory.py` edge cases from review (`tests/test_inventory.py`, 7 cases): skill folders named `build`, `dist`, `bin`, `target`, `vendor` count; `node_modules` in a skill is skipped; a linked `.claude/skills` folder and a linked `SKILL.md` count with `linked_to`; a broken link is skipped and reported; two links to one skill count twice; a link inside `.claude` is marked. Three of these fail on 86d1bef and one errors.
- `inventory.py` symlinks (`tests/test_inventory.py`, 4 cases): a skill linked from `.agents/skills/` the way `npx skills add` installs it counts as 1 with `linked_to`; a plain skill has no `linked_to`; a symlinked rules folder is read; a symlink loop is visited once. The linked-skill case fails on 0.1.0 and passes on 0.1.1.

## Scoring cases (run, tests/test_score.py)

- Empty inventory with mining skipped: 0/6 (6 inconclusive), check 4 reason "no MCP servers or skills to assess".
- The arm-pz/caffeinity-skills run of 2026-11-13 (one skill, no instruction files or rules, one session, a `handoff` under check 4): 0/6 (5 inconclusive), not the 5/6 it reported under 0.1.0.
- Tools present, mining skipped, no finding: check 4 inconclusive ("tool usage not checked"); a static `merge` finding still fails it.
- Full harness, 12 sessions, no findings: 6/6. A `trial-remove` costs no point. A findings file can add an inconclusive reason but not clear a derived one.

- Secret masking: API key, GitHub token and email in correction text appear as `[masked]` in both examples and shared terms; zero raw secrets in output.
