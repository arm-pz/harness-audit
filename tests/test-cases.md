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
| 11 | "Which of my always-loaded skills are almost never invoked?" | harness-audit | mines sessions and flags the skill-invocation rate | pass (judged from the description) |
| 12 | "Is my evergreen context over its token budget?" | harness-audit | inventory reports evergreen tokens against the budget | pass (judged from the description) |

## Boundary pairs

| Message | Should trigger | Why |
| --- | --- | --- |
| "My CLAUDE.md is a mess, what should go?" | harness-audit | existing setup, judge and remove |
| "Write me a CLAUDE.md for this project" | portable-harness | nothing to audit, writes setup |
| "Which of my rules actually do anything?" | harness-audit | verdict on existing rules |
| "Claude keeps hitting the real Stripe API in tests" | portable-harness | named area with a ready guardrail recipe |
| Spanning: "Clean up my harness, then add the guardrails it's missing" | harness-audit → portable-harness | audit first; `action: handoff` findings go over in the HARNESS-AUDIT HANDOFF block |

## Script tests (run)

Automated as `python -m unittest tests.test_harness_audit`.

- `inventory.py` on a fixture repo (140-line CLAUDE.md, 1 hook, 3 MCP servers, 1 rules file): totals correct.
- Evergreen tokens are `ceil(chars/4)`, summed from the root instruction file, always-applied rules, skill names and descriptions (not bodies), and MCP entries (not env values). Nested instruction files, path-scoped rules, on-demand child skills and `disable-model-invocation` skills are excluded. Over 8,000 tokens fails; over 16,000 is high impact; an unreadable always-loaded file is `skipped`, not pass.
- Flat catalog: 15 peer skills pass; 16 fail with an index/catalog recommendation. An index that points at its children keeps those children out of the always-loaded count. A reference cycle does not hide both skills.
- `mine_sessions.py` counts `Skill` calls by skill name alongside tool counts. Always-loaded skills at 0 invocations, or under 1% of sessions, are flagged; exactly 1% is not. Fewer than 10 sessions downgrades the action to `trial-remove`. Two or more rare skills recommend one index/catalog skill loaded on demand. No transcripts: status `skipped`, rare list empty.
- `mine_sessions.py` on fixture sessions: a correction repeated 3× across 3 sessions is marked `repeated`; a 2× one is not; a missing sessions folder returns a skip note with exit 0.
- Secret masking: an API key in correction text appears as `[masked]`; rule text and MCP env values are counted or omitted without being printed.
