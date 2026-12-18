# Changelog

## 0.2.0 (2026-12-18)
- Evergreen token budget on check 3. `inventory.py` reports `ceil(chars/4)` for the root instruction file, always-applied rules, always-loaded skill names and descriptions, and MCP server entries, per category and as a total. Over 8,000 tokens is a finding; over 16,000 is high impact.
- Skill-invocation rate on check 4. `mine_sessions.py` counts `Skill` tool calls and the skill each call named. Always-loaded skills invoked in under 1% of mined sessions, or never invoked, are flagged. With fewer than 10 sessions the action is `trial-remove`. Two or more rare skills get a recommendation to collapse into one index/catalog skill loaded on demand.
- Flat-catalog check on check 4. More than 15 always-loaded skills is a finding. An index (`skills` / `children` / `catalog` frontmatter, or a markdown link to a child `SKILL.md`) keeps those children on demand so their descriptions leave the evergreen total.
- A measurement that did not run is `skipped`. Skipped is not a pass and does not earn a point.
- Tests are an automated unittest suite covering the three checks, their boundaries, and the 0.1.0 inventory, clustering and masking cases.

## 0.1.0 (2026-11-05)
- Initial release from u/Marmelab's six harness practices: inventory and session-mining scripts, six checks with scoring, report plus approval-gated diffs; 10 test cases.
- Tuned against portable-harness: harness-audit judges and removes, portable-harness writes setup; findings needing new setup go over in a HARNESS-AUDIT HANDOFF block.
- Session examples and cluster terms are masked for common secret shapes.
- Tests: script tests pass on fixtures; 10 trigger cases reviewed-only.
