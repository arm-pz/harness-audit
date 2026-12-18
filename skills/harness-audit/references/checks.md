# The six checks

Each check has a pass condition, what counts as evidence, and the fix to propose. Whether a check passes, fails or is INCONCLUSIVE is decided by the one rule under Scoring.

## 1. Missed corrections → `add-rule` or `enforce`

Source: `sessions.json` clusters.

- Needs at least 2 mined sessions. With fewer, this check did not run: report it as INCONCLUSIVE, not as a pass.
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

## 3. Instruction file size → `merge` or move

Source: `inventory.json` line counts.

- Main instruction file (CLAUDE.md or AGENTS.md at the root) over **~100 lines** is a finding. Over 200 is high impact.
- The fix is to keep the main file as a map: project purpose, commands, where things live, and pointers to topic files (`docs/`, `.claude/rules/`) loaded only when relevant.
- Flag nested instruction files that repeat the root file.

## 4. Tool and skill load → `remove-tool`

Source: `inventory.json` MCP servers and skills, `sessions.json` tool counts.

- With no MCP servers and no skills in the inventory, this check is INCONCLUSIVE.
- An MCP server whose tools were never called in the mined sessions is a candidate for removal or for loading only in the projects that use it. Only with 2+ mined sessions: if mining was skipped, usage was not checked, which is not the same as zero calls, so raise no usage finding.
- Two tools or skills that do the same job: propose keeping the one used more.
- A skill whose description overlaps another's: hand off to `tune-skill` rather than rewriting it here.
- If fewer than ~10 sessions were mined, downgrade every `remove-tool` to `trial-remove`; the sample is too small.
- Static overlap (two tools or skills doing the same job, overlapping descriptions) can be judged without sessions. If usage was not checked and no overlap is found, the check is INCONCLUSIVE, not a pass.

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
  - check 3: no instruction files;
  - check 4: no MCP servers and no skills, or usage not checked (fewer than 2 sessions) and no static overlap found;
  - check 6: no instruction files, or none of them names a path, command, package or env var to verify.
- **Pass:** neither of the above.

The score is the number of passing checks: report it as `x/6 (n inconclusive)`, never rounded up, and list each inconclusive check under "Not checked" with its reason.

Compute the score with `scripts/score.py` rather than by hand: it derives these conditions from `inventory.json` and `sessions.json`, and a findings file can add an inconclusive reason (check 6 with only generated paths named, say) but never clear one it derived.
