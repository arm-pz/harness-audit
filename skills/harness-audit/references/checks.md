# The six checks

Each check has a pass condition, what counts as evidence, and the fix to propose. A check passes when it produces no finding above `trial-remove`.

## 1. Missed corrections → `add-rule` or `enforce`

Source: `sessions.json` clusters.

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
  - **Root instruction file.** Project-root instruction files, plus `~/.claude/CLAUDE.md` when user config is in scope. Nested instruction files are conditional and are listed under `evergreen.excluded`, not in the total.
  - **Always-applied rule files.** The whole file counts. A rule with `paths` or `globs`, or with `alwaysApply: false`, is conditional and excluded. `alwaysApply: true` stays evergreen even when it also has globs.
  - **Always-loaded skill names and descriptions.** Only the frontmatter `name` and `description`. The skill body is loaded on invocation and does not count. A skill with `disable-model-invocation: true` is excluded.
  - **MCP server entries.** Name, command, args, url and type. Env values are credentials, not model context: they are neither counted nor printed.
- The budget is **8,000** tokens. A total over 8,000 is a finding (`action: merge`). A total over **16,000** is high impact. Exactly 8,000 is inside the budget. Cite each category's tokens and the total against the budget.
- The fix is the same shape as the line-count fix: keep the root file as a map (project purpose, commands, where things live, pointers to topic files loaded only when relevant), path-scope rules that do not have to be on every turn, and move skill descriptions behind an index loaded on demand.
- Flag nested instruction files that repeat the root file.
- `evergreen.status` of `skipped` means a file that might be always loaded could not be read, so the budget was not measured. Skipped is not a pass. Check 3 does not earn its point.

## 4. Tool and skill load → `remove-tool` or `merge`

Source: `inventory.json` MCP servers, skills and `skill_catalog`; `sessions.json` tool counts and `skill_invocations`.

- An MCP server whose tools were never called in the mined sessions is a candidate for removal or for loading only in the projects that use it.
- Two tools or skills that do the same job: propose keeping the one used more.
- A skill whose description overlaps another's: hand off to `tune-skill` rather than rewriting it here.
- **Skill-invocation rate** (`[check: skill-invocation-rate]`). `mine_sessions.py` counts each Claude Code `Skill` tool call and the skill it named (`input.skill`, else `input.name` / `input.skill_name`, else a leading `/skill` command). `plugin:name` and a different capitalisation count as that catalog skill. Always-loaded skills with **0 invocations**, or invoked in **under 1%** of mined sessions (`sessions_hit / sessions < 0.01`; exactly 1% stays), are a finding. The rate is sessions that called the skill, not call count, so five calls in one session are still one session. On-demand children and `disable-model-invocation` skills are not always loaded and are not flagged for being rare.
  - **10 or more** sessions: `action: remove-tool`.
  - **Fewer than 10** sessions: `action: trial-remove`. The sample is too small for the same downgrade the MCP rule uses.
  - **Two or more** rare always-loaded skills are a cluster. Recommend collapsing them into one index/catalog skill whose children load on demand. Use `skill_invocations.cluster_recommendation` and name the skills.
- **Flat catalog** (`[check: flat-catalog]`). More than **15** always-loaded skills is a finding (`action: merge`). Fifteen is the median catalog size after Perplexity split a flat list of 41. A flat peer list gets the recommendation to group them under index/catalog skills that point at child skills loaded on demand, so only the index name and description stay evergreen. The same threshold applies when an index exists but more than 15 skills are still always loaded: move more under the index.
  - A child is on demand only when an always-loaded skill lists it under frontmatter `skills`, `children` or `catalog`, or links to its `SKILL.md`. Nesting alone does not hide a description. A cycle with no always-loaded entry point stays evergreen, so two skills that only point at each other cannot hide both descriptions. A skill the model cannot invoke does not hide the skills it names.
- `skill_invocations.status` or `skill_catalog.status` of `skipped` means that part did not run (no transcripts, or a skill file could not be read). Skipped is not a pass. Check 4 does not earn its point. Do not treat "never invoked" as a finding when no sessions were mined; absence of transcripts is not evidence the skill is unused.
- If fewer than ~10 sessions were mined, downgrade every `remove-tool` to `trial-remove`; the sample is too small. The invocation-rate rule above is that downgrade, applied to skills as well as MCP servers.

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

A check earns a point only when it ran and produced no finding at `delete`, `enforce`, `add-rule`, `merge` or `remove-tool` level. `trial-remove` findings do not cost a point. A `handoff` finding costs the point of the check that raised it.

A check did not run when its measurement was skipped: no sessions for check 1 and for check 4's skill-invocation rate; an unreadable always-loaded file for the evergreen budget; an unreadable skill file for the flat catalog. Skipped is not a pass and earns no point. Report the score as x/6, list skipped checks under Not checked, and never round a skipped check up to a pass.
