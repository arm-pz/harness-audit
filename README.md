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
| File size | A main instruction file over ~100 lines, or an always-loaded evergreen budget over 8,000 tokens | Keep a short root map; path-scope rules; move rarely used skills out of the skills folder |
| Tool load | MCP servers never called, skills invoked in under 1% of sessions, a flat catalog of more than 15 always-loaded skills | Remove, collapse a rare cluster into one index/catalog skill, or load only where used |
| Unenforced prose | MUST/NEVER rules nothing checks | The smallest hook, lint rule or test that does |
| Drift | Paths, commands and packages named in docs that don't exist | Corrected line |

The report ends with a score out of 6 that counts only checks with something to examine (`x/6 (n inconclusive)`, computed by `score.py`), what was kept on purpose, and what wasn't checked. Inconclusive is not a pass, and it does not earn a point.

Three scripts do the deterministic work, with a shared `common.py`. `inventory.py` lists the harness, following symlinks only within the project, `~/.claude` and `~/.agents`, and estimates the always-loaded (evergreen) tokens Claude Code reads on every turn as `ceil(chars/4)`: the root CLAUDE.md files (or AGENTS.md, under Claude Code's Project instructions setting) and their `@imports`, always-applied rules, and skill names and descriptions. `mine_sessions.py` clusters correction-style messages, counts tool calls from `~/.claude/projects/`, and counts which skill each `Skill` tool call invoked. `score.py` turns findings and these measurements into the score. Secrets in session text (API keys, tokens, JWTs, passwords, emails) are masked before anything is printed. All use the Python standard library only.

Evergreen skill tokens count the name and description (plus `when_to_use`, cut at 1,536 characters as Claude Code does) of every installed skill the model can invoke. Claude Code lists every skill in the skills folder at startup, even one an index skill links to, so an index link saves nothing by itself. To make a group load on demand, keep one index skill and move the children out of the skills folder (for example into the index's `references/` folder, which it reads when invoked), so only the index is listed. `disable-model-invocation: true` also takes a skill off the list. The budget is 8,000 tokens (16,000 is high impact), this skill's own choice. A flat catalog of more than 15 always-loaded skills is a finding, as is an always-loaded project skill invoked in under 1% of mined sessions or never invoked. Two or more of those rare skills should collapse into one index/catalog skill loaded on demand.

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
│           ├── mine_sessions.py
│           └── score.py
└── tests/
    ├── evals.json
    ├── test-cases.md
    ├── test_harness_audit.py # evergreen, catalog, invocation rate, scoring
    ├── test_inventory.py     # symlinks, scope, edge cases
    └── test_score.py         # pass / fail / inconclusive
```

## Credits

The six practices come from u/Marmelab's r/ClaudeAI post "How to build a harness that actually improves your agent", a review of 57 publications on coding-agent harnesses. The under-1% invocation rate and the 15-skill catalog threshold follow Perplexity Frontier Research, 17 Dec 2026, ["The emerging computer architecture of intelligence"](https://www.perplexity.ai/hub/blog/intelligence-architecture), which reports a median catalog cut from 41 skills to 15, skills loaded everywhere but invoked in under 1% of sessions, and an evergreen cut of over 10,000 tokens. The 8,000 and 16,000 token budgets are this skill's own, not Perplexity's.

## Test results

Version 0.2.0: `python -m unittest discover -s tests` runs the inventory, scoring and harness-audit suites. They cover evergreen token categories and the 8,000/16,000 boundaries, Claude-only root files and `@imports`, flat catalogs, index links that hide nothing, skill-invocation rates (including the 1% and 10-session edges, and user-level skills left unjudged), partial totals when a file can't be read, symlinked skills reaching every measurement, and score derivation. Trigger cases are judged by hand from the descriptions, not run in a live agent.

Version 0.1.1: `python -m unittest discover -s tests` runs 23 tests, all passing (16 inventory, 7 scoring). The inventory tests cover symlinked skills, scope limits and the edge cases from review; the scoring tests cover empty inventories and skipped session mining. Trigger cases are unchanged from 0.1.0.

Version 0.1.0: script tests pass on fixture repos and sessions (inventory totals, repeated-correction clustering, skip on missing sessions, secret masking); 10 trigger cases judged by hand from the descriptions, not run in a live agent.

## Known limits

Correction detection works on wording ("no, don't…", "actually…", "you forgot…"), so it misses corrections phrased as plain new instructions and can catch ordinary messages that start the same way. The agent reads each cluster before calling it a finding. The scripts haven't yet been run on real transcripts, Windows paths, or user-level config, so check one run on your machine first.

Evergreen tokens are `ceil(chars/4)`, an estimate rather than a model tokenizer. MCP tool schemas are not measured: they come from the running server.
