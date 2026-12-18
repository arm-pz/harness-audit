# The six checks

Each check has a pass condition, what counts as evidence, and the fix to propose. Whether a check passes, fails or is INCONCLUSIVE is decided by the one rule under Scoring.

## 1. Missed corrections → `add-rule` or `enforce`

Source: `sessions.json` clusters.

- Needs at least 2 usable sessions (`usable_sessions` in `sessions.json`: files with at least one user or assistant record; empty or non-transcript files are counted under `unusable_files` and never as sessions). With fewer, this check did not run: report it as INCONCLUSIVE, not as a pass.
- A cluster with **3+ corrections across 2+ sessions** is a missing rule.
- If the correction is mechanical (formatting, a forbidden command, a file that must not be touched, tests not run), propose a hook or linter rule, not prose.
- If it is judgement (naming, architecture preference), propose one line in the right instruction file, worded as the instruction plus its reason.
- If it is a whole area the agent keeps getting wrong (env vars, auth, migrations) and needs more than a line, use `action: handoff` to `portable-harness` for a map section.
- Check first that no existing rule already covers it. If one does and the correction still recurs, that rule is being ignored → move it to check 5.

## 2. Unproven rules → `trial-remove` or `delete`

Source: instruction files + `sessions.json`.

- `delete`: the rule duplicates another rule, contradicts another rule, refers to a file, command, library or tool that no longer exists, or restates default model behaviour ("write clean code", "be careful").
- `trial-remove`: no correction in the mined sessions relates to it and it is not a hard constraint (security, data loss, compliance). Propose removing it for a set period and re-running the audit.
- Keep, and list under "Kept on purpose", any rule guarding against an irreversible action even without session evidence.

## 3. Instruction file size and evergreen token budget → `merge` or move

Source: `inventory.json` line counts and `evergreen`. Report this finding as `[check: evergreen-budget]` when the token budget is what failed. A line-count finding stays `[check: file-size]`.

- Main instruction file (CLAUDE.md or AGENTS.md at the root) over **~100 lines** is a finding. Over 200 is high impact.
- Evergreen tokens are `ceil(chars/4)` across four always-loaded categories, reported separately and as `evergreen.total_tokens`:
  - **Root instruction files Claude Code loads.** Which ones depends on its **Project instructions** setting, reported as `evergreen.instruction_profile` (from `~/.claude/settings.json` `pluginConfigs`, or `--instruction-files=` to override). By default (`claude-md-or-agents-md`) that is `CLAUDE.md`, `CLAUDE.local.md` and `.claude/CLAUDE.md` at the project root, or, when none of those three exists, `AGENTS.md` and `.claude/AGENTS.md` instead. `claude-md-and-agents-md` reads both sets, `claude-md` never reads AGENTS.md, and `managed-only` reads none of the project or user files and no rules. `~/.claude/CLAUDE.md` counts when user config is in scope, and so does every file pulled in with `@path` imports (in scope, at most four hops, outside code). A file loaded twice, such as an AGENTS.md that CLAUDE.md imports, counts once. Nested instruction files load only when the agent works in that folder and are excluded. Only the project root is checked: a CLAUDE.md in a parent folder also stops AGENTS.md from loading, so say so when the project sits inside another repo. GEMINI.md, `.cursorrules`, `.windsurfrules` and `copilot-instructions.md` are never loaded by Claude Code unless imported, so they are excluded as `not-loaded-by-claude-code`.
  - **Always-applied rule files.** The whole file counts. A rule with `paths` or `globs`, or with `alwaysApply: false`, is conditional and excluded. `alwaysApply: true` stays evergreen even when it also has globs.
  - **Always-loaded skill names and descriptions.** Only the frontmatter `name` and `description`. The skill body is loaded on invocation and does not count. A skill with `disable-model-invocation: true` is excluded.
  - **MCP servers: not measured.** The model sees each server's tool names, descriptions and schemas, which only the running server reports; the config entry (command, args, url) is never shown to it. `categories.mcp_servers` gives the server count with `status: not-measured`. Name MCP under "Not checked" for the budget, and judge MCP load under check 4.
- The budget is **8,000** tokens, this skill's own choice: Perplexity reported cutting over 10,000 evergreen tokens, not a budget. A total over 8,000 is a finding (`action: merge`). A total over **16,000** is high impact. Exactly 8,000 is inside the budget. Cite each category's tokens and the total against the budget.
- The fix is the same shape as the line-count fix: keep the root file as a map (project purpose, commands, where things live, pointers to topic files loaded only when relevant), path-scope rules that do not have to be on every turn, and move rarely used skills out of the skills folder behind one index skill, since Claude Code lists every installed skill.
- Flag nested instruction files that repeat the root file.
- A file that might be always loaded but could not be read is listed under `evergreen.unreadable`, and the total of the rest is reported with `total_is_partial: true`. If that partial total is already over 8,000 the budget fails; otherwise `evergreen.status` is `inconclusive`. Inconclusive is not a pass. Check 3 does not earn its point.

## 4. Tool and skill load → `remove-tool` or `merge`

Source: `inventory.json` MCP servers, skills and `skill_catalog`; `sessions.json` tool counts and `skill_invocations`.

- With no MCP servers and no skills in the inventory, this check is INCONCLUSIVE.
- An MCP server whose tools were never called in the mined sessions is a candidate for removal or for loading only in the projects that use it. Only with 2+ mined sessions: if mining was skipped, usage was not checked, which is not the same as zero calls, so raise no usage finding.
- Two tools or skills that do the same job: propose keeping the one used more.
- A skill whose description overlaps another's: hand off to `tune-skill` rather than rewriting it here.
- Static overlap (two tools or skills doing the same job, overlapping descriptions) can be judged without sessions. If usage was not checked and no overlap is found, the check is INCONCLUSIVE, not a pass.
- **Skill-invocation rate** (`[check: skill-invocation-rate]`). `mine_sessions.py` counts each Claude Code `Skill` tool call and the skill it named (`input.skill`, else `input.name` / `input.skill_name`, else a leading `/skill` command), plus each `/name` the user typed that matches a listed skill (built-in commands such as `/clear` are ignored). The denominator is usable sessions, never raw file count; with none, the rate is `inconclusive`. Use beyond these two signals, such as Claude reading a skill file directly, is not seen, so report the metric as observed invocations. `plugin:name` and a different capitalisation count as that catalog skill. Always-loaded project skills with **0 invocations**, or invoked in **under 1%** of mined sessions (`sessions_hit / sessions < 0.01`; exactly 1% stays), are a finding. The rate is sessions that called the skill, not call count, so five calls in one session are still one session. `disable-model-invocation` skills are not listed and are not flagged for being rare. Every other installed skill is listed, including one an index links to. User-level skills (`~/.claude/skills`) load in every project but only this project's sessions were mined, so a low rate here is no evidence: they are listed under `user_skills_not_judged`, never flagged.
  - **10 or more** sessions: `action: remove-tool`.
  - **Fewer than 10** sessions: `action: trial-remove`. The sample is too small for the same downgrade the MCP rule uses.
  - **Two or more** rare always-loaded skills are a cluster. Recommend collapsing them into one index/catalog skill: keep the index in the skills folder and move the rest out of it (for example into the index's `references/` folder), so only the index is listed. Use `skill_invocations.cluster_recommendation` and name the skills.
- **Flat catalog** (`[check: flat-catalog]`). More than **15** always-loaded skills is a finding (`action: merge`). Fifteen is the median session catalog Perplexity reached after cutting a flat list of 41. Claude Code lists the name and description of every installed skill the model can invoke (description plus `when_to_use`, cut at 1,536 characters), so the count is every such skill in the skills folder. The fix is an index/catalog skill with the children out of the skills folder (for example into the index's `references/` folder, which it reads when invoked), so only the index is listed, or `disable-model-invocation: true` for skills only run by hand.
  - An index skill that lists others under frontmatter `skills`, `children` or `catalog`, or links to their `SKILL.md`, does not unload them while they stay installed. `skill_catalog.indexes` reports those links so the report can name which children still need moving.
- `skill_invocations.status` of `inconclusive` means no transcripts were mined; `skill_catalog.status` of `inconclusive` means a skill file could not be read and the readable count is still 15 or fewer. Inconclusive is not a pass. Check 4 does not earn its point. Do not treat "never invoked" as a finding when no sessions were mined; absence of transcripts is not evidence the skill is unused.

## 5. Prose with no enforcement → `enforce`

Source: instruction files + `inventory.json` hooks, plus the repo's lint, test and pre-commit config.

- Any rule using MUST, NEVER, ALWAYS, or about security, secrets, formatting, tests, file boundaries or commands is a candidate.
- If nothing executable checks it (hook, linter rule, CI step, pre-commit, test), propose the smallest script that does. Prefer extending existing tooling over a new hook.
- If the check needed is a new-errors-only type check, opt-in live-service tests or a deploy gate, use `action: handoff` to `portable-harness`, which owns those three recipes.
- Once enforced, propose shortening the prose rule to one line pointing at the check.

## 6. Drift → `delete` or update

Source: instruction files vs the repo.

- Paths, scripts, commands, env vars, package names and folder structures named in instruction files must exist. Verify with the filesystem or package manifest; do not guess.
- Each stale reference is a finding with the corrected line as its diff.
- Recommend a recurring re-audit if drift findings exceed three.

## Scoring

Each check ends in exactly one state:

- **Fail:** it raised a finding at `delete`, `enforce`, `add-rule`, `merge`, `remove-tool` or `handoff` level. A `trial-remove` finding does not fail it.
- **Inconclusive:** no failing finding, but it had nothing to examine:
  - check 1: fewer than 2 sessions mined;
  - checks 2 and 5: no rules anywhere, meaning no instruction files (CLAUDE.md, AGENTS.md and the others the inventory lists, whose lines are rules too) and no `.claude/rules` files;
  - check 3: no instruction files and no always-loaded context, or the evergreen budget is `inconclusive` (a file could not be read and the readable total is within budget);
  - check 4: no MCP servers and no skills, the flat-catalog count is `inconclusive`, or usage not checked (fewer than 2 sessions) and no static overlap found;
  - check 6: no instruction files, or none of them names a path, command, package or env var to verify.
- **Pass:** neither of the above. Inconclusive is not a pass.

The score is the number of passing checks: report it as `x/6 (n inconclusive)`, never rounded up, and list each inconclusive check under "Not checked" with its reason.

Compute the score with `scripts/score.py` rather than by hand: it derives these conditions from `inventory.json` and `sessions.json`, and a findings file can add an inconclusive reason (check 6 with only generated paths named, say) but never clear one it derived.

Measured failures count without a finding: an evergreen total over 8,000, more than 15 always-loaded skills, or a rare skill at `remove-tool` fails its check in `score.py` even if the findings file leaves it out.
