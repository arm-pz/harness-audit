# Changelog

## 0.2.1 (2026-12-26)
- Shortened the SKILL.md description from 1,110 to 938 characters; the limit is 1,024. Same triggers and handoffs.

## 0.2.0 (2026-12-18)
- Evergreen token budget on check 3. `inventory.py` reports `ceil(chars/4)` for what Claude Code loads on every turn: the project `CLAUDE.md`, `CLAUDE.local.md` and `.claude/CLAUDE.md` (or `AGENTS.md` and `.claude/AGENTS.md` as the Project instructions setting decides, reported as `evergreen.instruction_profile`), the user `~/.claude/CLAUDE.md`, files they pull in with `@imports` (in scope only, at most four hops), always-applied rules, and always-loaded skill names and descriptions. Per category and as a total. Over 8,000 tokens is a finding; over 16,000 is high impact. These budgets are this skill's own choice.
- AGENTS.md counts by default only when the project has no CLAUDE.md, `.claude/CLAUDE.md` or CLAUDE.local.md; the setting can read both or neither, and a file loaded twice counts once. Other agents' files (GEMINI.md, `.cursorrules` and the rest) stay out unless imported.
- MCP servers are reported as not measured, with a server count. What the model sees is each server's tool names, descriptions and schemas, which only the running server reports; the config entry is not counted.
- Skill-invocation rate on check 4. `mine_sessions.py` counts `Skill` tool calls and the skill each call named, plus `/name` slash commands for listed skills, over usable sessions only (files with a user or assistant record; empty or broken files are reported as `unusable_files`), using the same scoped, symlink-following skill list as `inventory.py`. Always-loaded project skills invoked in under 1% of mined sessions, or never invoked, are flagged. User-level skills are listed but never flagged, because only this project's sessions were mined. With fewer than 10 sessions the action is `trial-remove`. Two or more rare skills get a recommendation to collapse into one index/catalog skill, with the rest moved out of the skills folder.
- Flat-catalog check on check 4. More than 15 listed skills is a finding. Claude Code lists every installed skill the model can invoke, so an index skill that links to others does not unload them; links are reported under `skill_catalog.indexes`, and the fix is moving children out of the skills folder. Skill listing text includes `when_to_use` and is cut at 1,536 characters, as Claude Code does.
- An unreadable file no longer throws away the measurement: the partial total is reported, an overrun already measured still fails, and otherwise the check is INCONCLUSIVE.
- `score.py` derives the new states: an inconclusive budget or catalog makes check 3 or 4 inconclusive, and a measured overrun, a catalog over 15 or a rare skill at `remove-tool` fails the check even when no finding names it.
- Tests: tests/test_harness_audit.py covers the three measurements, their boundaries, Claude-only root files, imports, user-scope skills, partial totals, symlinked skills reaching the new measurements, and score derivation, alongside the 0.1.0 inventory, clustering and masking cases.

## 0.1.1 (2026-11-13)
- inventory.py follows symlinked folders, so skills installed with `npx skills add` (linked from `.agents/skills/`) are counted instead of reading 0; linked files carry `linked_to`. Symlink loops are visited once. Found by the skill's own real run on arm-pz/caffeinity-skills.
- A check with nothing to examine (check 1 under 2 sessions, no rules, no instruction files, no references) is INCONCLUSIVE and earns no point; the score shows how many were inconclusive.
- Scope: links are followed only to targets inside the project, `~/.claude`, `~/.agents` (global `npx skills add -g` installs) or an `--allow=<dir>` root. An out-of-scope target is never entered or read; it is listed under `skipped`. The whole-project walk follows the same rule.
- Check 4 is INCONCLUSIVE with no MCP servers or skills, or with usage not checked (mining skipped) and no overlap found; a skipped mine is no longer read as zero calls.
- New `scripts/score.py` computes the score and derives every inconclusive check from the inventory and sessions; SKILL.md scores with it instead of by hand.
- SKILL.md says which hook sources the inventory does not read.
- Inside skill, rule, command and agent folders only `.git` and `node_modules` are skipped, so a skill folder named `build`, `dist`, `bin`, `target` or `vendor` counts again (0.1.0's rglob counted it; the first 0.1.1 draft did not). `node_modules` inside a skill folder is now skipped.
- Loops stop when a folder is reached from inside itself, so two links to the same skill both count; broken links are listed under `skipped`; `linked_to` marks any file reached through a symlink, including one that stays inside `.claude`.
- checks.md has a single scoring rule with pass, fail and inconclusive, and says that rules in instruction files count for checks 2 and 5.
- README lists `score.py` and the test files, and describes the inconclusive score.
- Tests: tests/test_inventory.py, 16 cases: linked skill, plain skill, linked rules folder, symlink loop, folders named like build output, node_modules in a skill, a linked skills folder, a linked SKILL.md, a broken link, two links to one skill, a link inside `.claude`, and five scope cases (out-of-scope folder, files and rules folder never read, `--allow`, global install under `~/.agents`). tests/test_score.py, 7 cases, including empty inventory with mining skipped scoring 0/6 with 6 inconclusive. Symlink tests skip where the platform cannot create symlinks.

## 0.1.0 (2026-11-05)
- Initial release from u/Marmelab's six harness practices: inventory and session-mining scripts, six checks with scoring, report plus approval-gated diffs; 10 test cases.
- Tuned against portable-harness: harness-audit judges and removes, portable-harness writes setup; findings needing new setup go over in a HARNESS-AUDIT HANDOFF block.
- Session examples and cluster terms are masked for common secret shapes.
- Tests: script tests pass on fixtures; 10 trigger cases reviewed-only.
