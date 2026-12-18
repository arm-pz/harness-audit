# harness-audit

An agent skill that audits and prunes the harness you already have: CLAUDE.md / AGENTS.md, rules files, hooks, MCP servers and skills. It reads your past Claude Code sessions to find corrections you keep repeating, checks which rules and tools earn their place, and returns a ranked report with diffs. Nothing changes until you pick which findings to apply.

The best harnesses are small, evidence-based and constantly pruned. This skill does the pruning.

Install: `npx skills add arm-pz/harness-audit --skill harness-audit`

Ask it things like:

- "My CLAUDE.md is 400 lines now, help me cut it down."
- "Which of my MCP servers am I actually using?"
- "Claude keeps making the same mistakes and I can't tell which rule is missing."
- "Feels like the agent got dumber since I added all those rules."

## What you get

| Check | What it flags | Typical fix |
|---|---|---|
| Missed corrections | The same correction 3+ times across 2+ sessions with no rule for it | One-line rule, or a hook if it's mechanical |
| Unproven rules | Duplicates, contradictions, rules about things that no longer exist, rules restating default behaviour | Delete, or trial-remove and re-audit |
| File size | A main instruction file over ~100 lines, or an always-loaded evergreen budget over 8,000 tokens | Keep a short root map; path-scope rules; load skills on demand |
| Tool load | MCP servers never called, skills invoked in under 1% of sessions, a flat catalog of more than 15 always-loaded skills | Remove, collapse a rare cluster into one index/catalog skill, or load only where used |
| Unenforced prose | MUST/NEVER rules nothing checks | The smallest hook, lint rule or test that does |
| Drift | Paths, commands and packages named in docs that don't exist | Corrected line |

The report ends with a score out of 6, what was kept on purpose, and what wasn't checked. A check that did not run is skipped. Skipped is not a pass, and it does not earn a point.

Two scripts do the deterministic work. `inventory.py` lists the harness and estimates always-loaded (evergreen) tokens as `ceil(chars/4)` for the root instruction file, always-applied rules, skill names and descriptions, and MCP server entries. `mine_sessions.py` clusters correction-style messages, counts tool calls from `~/.claude/projects/`, and counts which skill each `Skill` tool call invoked. Secrets in session text (API keys, tokens, JWTs, passwords, emails) are masked before anything is printed. MCP env values are left out of the token estimate and the report. Both scripts, and the shared `common.py` they import, use the Python standard library only.

Evergreen skill tokens count the name and description of every skill the model sees on every turn. A skill becomes on demand when an always-loaded index lists it (`skills`, `children` or `catalog` in frontmatter, or a markdown link to its `SKILL.md`). Those children drop out of the evergreen total, which is the saving a hierarchical catalog is for. The budget is 8,000 tokens (16,000 is high impact). A flat catalog of more than 15 always-loaded skills is a finding, as is an always-loaded skill invoked in under 1% of mined sessions or never invoked. Two or more of those rare skills should collapse into one index/catalog skill loaded on demand.

## Not for

Writing a new setup, rules, map sections or guardrails for a named problem area (`portable-harness`, which this skill hands findings to in a fixed block), reviewing application code (`consistent-code-review`), or fixing a skill's trigger description (`tune-skill`).

## Install

```
npx skills add arm-pz/harness-audit --skill harness-audit
```

Also on ClawHub: https://clawhub.ai/arm-pz/skills/harness-audit

Or copy `skills/harness-audit/` into your agent's skills directory (`.claude/skills/`, `.agents/skills/`, `.cursor/skills/` or `.qoder/skills/`). With Claude Code plugins, `.claude-plugin/plugin.json` makes the repo installable as a plugin.

## Structure

```
harness-audit/
├── README.md
├── LICENSE
├── CHANGELOG.md
├── .claude-plugin/
│   └── plugin.json
├── skills/
│   └── harness-audit/
│       ├── SKILL.md
│       ├── references/
│       │   └── checks.md         # thresholds, evidence and fix per check
│       └── scripts/
│           ├── common.py         # token estimate, catalog, invocation rate
│           ├── inventory.py
│           └── mine_sessions.py
└── tests/
    ├── evals.json
    ├── test_harness_audit.py     # unittest suite for the scripts
    └── test-cases.md
```

## Credits

The six practices come from u/Marmelab's r/ClaudeAI post "How to build a harness that actually improves your agent", a review of 57 publications on coding-agent harnesses. The evergreen budget, the under-1% invocation rate and the 15-skill catalog threshold follow Perplexity Frontier Research, 17 Dec 2026, ["The emerging computer architecture of intelligence"](https://www.perplexity.ai/hub/blog/intelligence-architecture).

## Test results

Version 0.2.0: `python -m unittest tests.test_harness_audit` covers inventory totals, evergreen token categories and the 8,000/16,000 boundaries, flat catalogs and index children, skill-invocation rates (including the 1% and 10-session edges), unreadable files reported as skipped rather than pass, repeated-correction clustering, and secret masking. Trigger cases are judged by hand from the descriptions, not run in a live agent.

## Known limits

Correction detection works on wording ("no, don't…", "actually…", "you forgot…"), so it misses corrections phrased as plain new instructions and can catch ordinary messages that start the same way. The agent reads each cluster before calling it a finding. The scripts haven't yet been run on real transcripts, Windows paths, or user-level config, so check one run on your machine first.

Evergreen tokens are `ceil(chars/4)`, an estimate rather than a model tokenizer. A child skill drops out of that estimate only when an always-loaded index points at it. A runtime that still injects every `SKILL.md` description will not see the saving until it actually loads children on invocation. Env values on MCP servers are omitted on purpose: they are credentials, and they are not the tool schema the model sees.
