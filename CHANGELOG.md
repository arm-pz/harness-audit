# Changelog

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
