#!/usr/bin/env python3
"""Script tests for inventory.py and mine_sessions.py.

The new checks are evidence in the JSON, not a separate scorer:
evergreen token budget, skill-invocation rate, and flat skill catalogs.
A measurement that did not run is "skipped", never "pass".
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "harness-audit" / "scripts"
INVENTORY = SCRIPTS / "inventory.py"
MINE = SCRIPTS / "mine_sessions.py"
SCORE = SCRIPTS / "score.py"


def estimate_tokens(text: str) -> int:
    """Contract: ceil(chars/4). Empty text is 0 tokens."""
    if not text:
        return 0
    return (len(text) + 3) // 4


def skill_text(name: str, description: str) -> str:
    if description:
        return f"{name}\n{description}"
    return name


def run_script(script: Path, args, home: Path):
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def load_json(proc, *, expect_ok=True):
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"exit {proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return json.loads(proc.stdout)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ScriptRun:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "proj"
        self.home = Path(self.tmp.name) / "home"
        self.sessions = Path(self.tmp.name) / "sessions"
        self.root.mkdir()
        self.home.mkdir()
        self.sessions.mkdir()

    def close(self):
        self.tmp.cleanup()

    def inventory(self, *args):
        proc = run_script(INVENTORY, [str(self.root), *args], self.home)
        return proc, load_json(proc)

    def mine(self, *args):
        proc = run_script(
            MINE,
            [str(self.root), "--sessions-dir", str(self.sessions), *args],
            self.home,
        )
        return proc, load_json(proc)


class Case(unittest.TestCase):
    def setUp(self):
        self.fx = ScriptRun()

    def tearDown(self):
        self.fx.close()

    def assert_pristine(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")


class InventoryRegressionTest(Case):
    def test_totals_match_the_fixture_described_in_test_cases(self):
        write(self.fx.root / "CLAUDE.md", "line\n" * 140)
        write(
            self.fx.root / ".claude" / "settings.json",
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Bash",
                                "hooks": [{"type": "command", "command": "echo hi"}],
                            }
                        ]
                    }
                }
            ),
        )
        write(
            self.fx.root / ".mcp.json",
            json.dumps(
                {
                    "mcpServers": {
                        "a": {"command": "a"},
                        "b": {"command": "b"},
                        "c": {"command": "c"},
                    }
                }
            ),
        )
        write(self.fx.root / ".claude" / "rules" / "style.md", "be brief\n")
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertEqual(report["totals"]["instruction_lines"], 140)
        self.assertEqual(report["totals"]["hooks"], 1)
        self.assertEqual(report["totals"]["mcp_servers"], 3)
        self.assertEqual(report["totals"]["skills"], 0)
        self.assertEqual(report["totals"]["rule_lines"], 1)
        self.assertEqual(len(report["rules"]), 1)
        self.assertEqual(len(report["skills"]), 0)


class EvergreenTokenTest(Case):
    def test_empty_project_ran_and_passed_with_zero_tokens(self):
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        evergreen = report["evergreen"]
        self.assertEqual(evergreen["method"], "ceil(chars/4)")
        self.assertEqual(evergreen["budget_tokens"], 8000)
        self.assertEqual(evergreen["high_impact_tokens"], 16000)
        self.assertEqual(evergreen["status"], "pass")
        self.assertEqual(evergreen["total_tokens"], 0)
        self.assertFalse(evergreen["over_budget"])
        self.assertFalse(evergreen["high_impact"])
        self.assertEqual(report["totals"]["evergreen_tokens"], 0)
        for name in ("root_instructions", "rules", "skill_catalog"):
            self.assertEqual(evergreen["categories"][name]["tokens"], 0)
            self.assertEqual(evergreen["categories"][name]["items"], [])
        mcp = evergreen["categories"]["mcp_servers"]
        self.assertIsNone(mcp["tokens"])
        self.assertEqual(mcp["status"], "not-measured")

    def test_ceil_chars_over_4_and_category_sum(self):
        root = "abcde"  # 5 chars -> 2 tokens
        rule = "abcdefgh"  # 8 -> 2
        write(self.fx.root / "CLAUDE.md", root)
        write(self.fx.root / ".claude" / "CLAUDE.md", "abcd")  # 4 -> 1, loaded every turn
        write(self.fx.root / "GEMINI.md", "g" * 400)  # another agent's file: not counted
        write(self.fx.root / "AGENTS.md", "a" * 400)  # not counted unless imported
        write(self.fx.root / "sub" / "CLAUDE.md", "n" * 400)
        write(self.fx.root / ".github" / "copilot-instructions.md", "n" * 400)
        write(self.fx.root / ".claude" / "rules" / "always.md", rule)
        write(
            self.fx.root / ".claude" / "skills" / "alpha" / "SKILL.md",
            "---\nname: alpha\ndescription: Hi\n---\n" + ("BODY_MARKER_XYZ\n" * 50),
        )
        spec = {
            "command": "npx",
            "args": ["srv"],
            "type": "stdio",
            "env": {"API_KEY": "sk-supersecretvalue123456"},
        }
        write(
            self.fx.root / ".mcp.json",
            json.dumps({"mcpServers": {"secret-srv": spec}}),
        )
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertNotIn("sk-supersecretvalue123456", proc.stdout)
        self.assertNotIn("BODY_MARKER_XYZ", proc.stdout)
        evergreen = report["evergreen"]
        cats = evergreen["categories"]
        root_tokens = estimate_tokens(root) + estimate_tokens("abcd")
        rule_tokens = estimate_tokens(rule)
        skill_tokens = estimate_tokens(skill_text("alpha", "Hi"))
        self.assertEqual(cats["root_instructions"]["tokens"], root_tokens)
        self.assertEqual(cats["rules"]["tokens"], rule_tokens)
        self.assertEqual(cats["skill_catalog"]["tokens"], skill_tokens)
        self.assertIsNone(cats["mcp_servers"]["tokens"])
        self.assertEqual(cats["mcp_servers"]["servers"], 1)
        self.assertEqual(evergreen["total_tokens"], root_tokens + rule_tokens + skill_tokens)
        self.assertEqual(report["totals"]["evergreen_tokens"], evergreen["total_tokens"])
        self.assertEqual(evergreen["status"], "pass")
        self.assertFalse(evergreen["over_budget"])
        reasons = {item["reason"] for item in evergreen["excluded"]}
        self.assertIn("nested-instruction", reasons)
        self.assertIn("not-loaded-by-claude-code", reasons)
        paths = {item["path"] for item in cats["root_instructions"]["items"]}
        self.assertEqual(paths, {"CLAUDE.md", ".claude/CLAUDE.md"})
        self.assertNotIn("sub/CLAUDE.md", paths)
        skill_items = cats["skill_catalog"]["items"]
        self.assertEqual(len(skill_items), 1)
        self.assertEqual(skill_items[0]["name"], "alpha")
        self.assertEqual(skill_items[0]["chars"], len(skill_text("alpha", "Hi")))
        self.assertLess(skill_items[0]["chars"], 50)

    def test_one_character_is_one_token_and_four_characters_are_one(self):
        write(self.fx.root / "CLAUDE.md", "a")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["total_tokens"], 1)
        write(self.fx.root / "CLAUDE.md", "abcd")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["categories"]["root_instructions"]["tokens"], 1)

    def test_conditional_rules_are_not_evergreen(self):
        scoped = "---\npaths:\n  - src/**/*.py\n---\n" + ("S" * 800)
        cursor = "---\nalwaysApply: false\n---\n" + ("C" * 800)
        globs = "---\nglobs: *.py\n---\n" + ("G" * 800)
        kept = "---\nalwaysApply: true\nglobs: *.py\n---\nkeep"
        empty_paths = "---\npaths: []\n---\nstill loaded"
        write(self.fx.root / ".claude" / "rules" / "scoped.md", scoped)
        write(self.fx.root / ".claude" / "rules" / "cursor.md", cursor)
        write(self.fx.root / ".claude" / "rules" / "globs.md", globs)
        write(self.fx.root / ".claude" / "rules" / "kept.md", kept)
        write(self.fx.root / ".claude" / "rules" / "empty.md", empty_paths)
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertNotIn("S" * 40, proc.stdout)
        items = {item["path"]: item for item in report["evergreen"]["categories"]["rules"]["items"]}
        self.assertEqual(set(items), {".claude/rules/kept.md", ".claude/rules/empty.md"})
        self.assertEqual(items[".claude/rules/kept.md"]["tokens"], estimate_tokens(kept))
        self.assertEqual(items[".claude/rules/empty.md"]["tokens"], estimate_tokens(empty_paths))
        excluded = {item["path"]: item["reason"] for item in report["evergreen"]["excluded"]}
        self.assertEqual(excluded[".claude/rules/scoped.md"], "path-scoped-rule")
        self.assertEqual(excluded[".claude/rules/globs.md"], "path-scoped-rule")
        self.assertEqual(excluded[".claude/rules/cursor.md"], "not-always-applied")

    def test_skill_body_multiline_description_and_user_scope(self):
        body = "---\nname: alpha\ndescription: >\n  hello there\n---\nNOT_IN_CATALOG\n"
        write(self.fx.root / ".claude" / "skills" / "alpha" / "SKILL.md", body)
        user_skill = "---\nname: user-skill\ndescription: from home\n---\n"
        write(self.fx.home / ".claude" / "skills" / "user-skill" / "SKILL.md", user_skill)
        write(self.fx.home / ".claude" / "CLAUDE.md", "user root")
        proc, report = self.fx.inventory()
        self.assert_pristine(proc)
        self.assertNotIn("NOT_IN_CATALOG", proc.stdout)
        names = {
            item["name"]: item
            for item in report["evergreen"]["categories"]["skill_catalog"]["items"]
        }
        self.assertEqual(names["alpha"]["tokens"], estimate_tokens(skill_text("alpha", "hello there")))
        self.assertEqual(names["user-skill"]["scope"], "user")
        roots = report["evergreen"]["categories"]["root_instructions"]["items"]
        self.assertTrue(any(item["scope"] == "user" and item["tokens"] == estimate_tokens("user root") for item in roots))
        _, skipped = self.fx.inventory("--no-user")
        skipped_names = [item["name"] for item in skipped["evergreen"]["categories"]["skill_catalog"]["items"]]
        self.assertEqual(skipped_names, ["alpha"])
        self.assertEqual(skipped["evergreen"]["categories"]["root_instructions"]["items"], [])

    def test_index_children_stay_listed_and_count_toward_tokens(self):
        # Claude Code lists every discoverable skill; an index link does not unload a child.
        index = "---\nname: platform-catalog\ndescription: Index\nskills:\n  - platform-search\n---\n"
        child = "---\nname: platform-search\ndescription: " + ("d" * 400) + "\n---\n"
        write(self.fx.root / ".claude" / "skills" / "platform-catalog" / "SKILL.md", index)
        write(
            self.fx.root / ".claude" / "skills" / "platform-catalog" / "platform-search" / "SKILL.md",
            child,
        )
        _, report = self.fx.inventory("--no-user")
        items = report["evergreen"]["categories"]["skill_catalog"]["items"]
        self.assertEqual([item["name"] for item in items], ["platform-catalog", "platform-search"])
        self.assertEqual(
            report["evergreen"]["categories"]["skill_catalog"]["tokens"],
            estimate_tokens(skill_text("platform-catalog", "Index"))
            + estimate_tokens(skill_text("platform-search", "d" * 400)),
        )
        reasons = {item["reason"] for item in report["evergreen"]["excluded"]}
        self.assertNotIn("on-demand-skill", reasons)
        self.assertEqual(report["skill_catalog"]["indexes"][0]["children"], ["platform-search"])

    def test_markdown_link_and_children_key_are_reported_as_indexes(self):
        link = "---\nname: catalog\ndescription: Index\n---\nSee [search](search/SKILL.md)\n"
        child = "---\nname: search\ndescription: deep\n---\n"
        write(self.fx.root / ".claude" / "skills" / "catalog" / "SKILL.md", link)
        write(self.fx.root / ".claude" / "skills" / "catalog" / "search" / "SKILL.md", child)
        _, report = self.fx.inventory("--no-user")
        names = [item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"]]
        self.assertEqual(names, ["catalog", "search"])
        self.assertEqual(report["skill_catalog"]["indexes"][0]["children"], ["search"])

        other = "---\nname: box\ndescription: Box\nchildren:\n  - inner\n---\n"
        inner = "---\nname: inner\ndescription: hidden\n---\n"
        write(self.fx.root / ".claude" / "skills" / "box" / "SKILL.md", other)
        write(self.fx.root / ".claude" / "skills" / "inner" / "SKILL.md", inner)
        _, report = self.fx.inventory("--no-user")
        names = sorted(item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"])
        self.assertEqual(names, ["box", "catalog", "inner", "search"])
        indexed = {i["name"]: i["children"] for i in report["skill_catalog"]["indexes"]}
        self.assertEqual(indexed, {"box": ["inner"], "catalog": ["search"]})

    def test_cycle_and_disabled_parent_do_not_hide_skills(self):
        a = "---\nname: a\ndescription: aaa\nskills:\n  - b\n---\n"
        b = "---\nname: b\ndescription: bbb\nskills:\n  - a\n---\n"
        write(self.fx.root / ".claude" / "skills" / "a" / "SKILL.md", a)
        write(self.fx.root / ".claude" / "skills" / "b" / "SKILL.md", b)
        _, report = self.fx.inventory("--no-user")
        names = sorted(item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"])
        self.assertEqual(names, ["a", "b"])
        tokens = report["evergreen"]["categories"]["skill_catalog"]["tokens"]
        self.assertEqual(
            tokens,
            estimate_tokens(skill_text("a", "aaa")) + estimate_tokens(skill_text("b", "bbb")),
        )

        disabled = "---\nname: manual\ndescription: no\ndisable-model-invocation: true\nskills:\n  - visible\n---\n"
        visible = "---\nname: visible\ndescription: yes\n---\n"
        write(self.fx.root / ".claude" / "skills" / "manual" / "SKILL.md", disabled)
        write(self.fx.root / ".claude" / "skills" / "visible" / "SKILL.md", visible)
        proc, report = self.fx.inventory("--no-user")
        self.assertNotIn("description: yes", proc.stdout)
        names = sorted(item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"])
        # a and b still cycle-loaded; visible stays loaded; manual does not
        self.assertEqual(names, ["a", "b", "visible"])
        excluded = {item.get("name"): item["reason"] for item in report["evergreen"]["excluded"]}
        self.assertEqual(excluded["manual"], "not-model-invoked")

    def test_budget_boundaries(self):
        write(self.fx.root / "CLAUDE.md", "x" * 32000)  # 8000 tokens
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["total_tokens"], 8000)
        self.assertEqual(report["evergreen"]["status"], "pass")
        self.assertFalse(report["evergreen"]["over_budget"])
        self.assertFalse(report["evergreen"]["high_impact"])

        write(self.fx.root / "CLAUDE.md", "x" * 32001)  # 8001
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["total_tokens"], 8001)
        self.assertEqual(report["evergreen"]["status"], "fail")
        self.assertTrue(report["evergreen"]["over_budget"])
        self.assertFalse(report["evergreen"]["high_impact"])

        write(self.fx.root / "CLAUDE.md", "x" * 64000)  # 16000
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["total_tokens"], 16000)
        self.assertTrue(report["evergreen"]["over_budget"])
        self.assertFalse(report["evergreen"]["high_impact"])

        write(self.fx.root / "CLAUDE.md", "x" * 64001)  # 16001
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["total_tokens"], 16001)
        self.assertTrue(report["evergreen"]["high_impact"])
        self.assertEqual(report["evergreen"]["status"], "fail")

    def test_unreadable_always_loaded_file_is_inconclusive_not_pass(self):
        link = self.fx.root / "CLAUDE.md"
        link.symlink_to(self.fx.root / "missing.md")
        write(self.fx.root / ".claude" / "rules" / "ok.md", "fine")
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertEqual(report["evergreen"]["status"], "inconclusive")
        self.assertTrue(report["evergreen"]["total_is_partial"])
        self.assertEqual(report["evergreen"]["categories"]["rules"]["tokens"], 1)
        self.assertIsNone(report["evergreen"]["over_budget"])
        self.assertIsNone(report["evergreen"]["high_impact"])
        self.assertNotEqual(report["evergreen"]["status"], "pass")
        self.assertEqual(report["skill_catalog"]["status"], "pass")
        blob = json.dumps(report["evergreen"])
        self.assertIn("unreadable", blob)

        skill = self.fx.root / ".claude" / "skills" / "broken" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.symlink_to(self.fx.root / "missing-skill.md")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["status"], "inconclusive")
        # A broken SKILL.md link loads nothing, so it is reported under skipped, not counted.
        self.assertIn("broken symlink", json.dumps(report["skipped"]))
        self.assertEqual(report["skill_catalog"]["always_loaded_count"], 0)

    def test_rule_secrets_are_counted_but_not_printed(self):
        secret = "sk-abcdefghijklmnopqrstuvwxyz"
        text = "never paste " + secret + "\n"
        write(self.fx.root / ".claude" / "rules" / "sec.md", text)
        proc, report = self.fx.inventory("--no-user")
        self.assertNotIn(secret, proc.stdout)
        self.assertEqual(
            report["evergreen"]["categories"]["rules"]["tokens"],
            estimate_tokens(text),
        )

    def test_inventory_is_read_only_and_deterministic(self):
        write(self.fx.root / "CLAUDE.md", "hello\n")
        before = sorted(p.relative_to(self.fx.root).as_posix() for p in self.fx.root.rglob("*"))
        proc1, first = self.fx.inventory("--no-user")
        proc2, second = self.fx.inventory("--no-user")
        after = sorted(p.relative_to(self.fx.root).as_posix() for p in self.fx.root.rglob("*"))
        self.assertEqual(before, after)
        self.assertEqual(proc1.stdout, proc2.stdout)
        self.assertEqual(first, second)


class FlatCatalogTest(Case):
    def _skill(self, name, description="x", extra=""):
        write(
            self.fx.root / ".claude" / "skills" / name / "SKILL.md",
            f"---\nname: {name}\ndescription: {description}\n{extra}---\n",
        )

    def test_zero_and_fifteen_peers_pass(self):
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        self.assertEqual(catalog["status"], "pass")
        self.assertEqual(catalog["always_loaded_count"], 0)
        self.assertEqual(catalog["threshold"], 15)
        self.assertFalse(catalog["flat"])
        self.assertIsNone(catalog["recommendation"])

        for i in range(15):
            self._skill(f"s{i:02d}")
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        self.assertEqual(catalog["always_loaded_count"], 15)
        self.assertTrue(catalog["flat"])
        self.assertEqual(catalog["status"], "pass")
        self.assertIsNone(catalog["recommendation"])
        self.assertEqual(report["evergreen"]["status"], "pass")

    def test_sixteen_peer_skills_fail_even_when_tokens_are_small(self):
        for i in range(16):
            self._skill(f"s{i:02d}")
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        self.assertEqual(catalog["always_loaded_count"], 16)
        self.assertTrue(catalog["flat"])
        self.assertFalse(catalog["has_index"])
        self.assertEqual(catalog["status"], "fail")
        self.assertIn("16", catalog["recommendation"])
        self.assertIn("15", catalog["recommendation"])
        self.assertIn("index/catalog", catalog["recommendation"])
        self.assertIn("on demand", catalog["recommendation"].lower())
        self.assertIn("out of the skills folder", catalog["recommendation"])
        self.assertEqual(report["evergreen"]["status"], "pass")
        self.assertLess(report["evergreen"]["total_tokens"], 8000)

    def test_index_with_twenty_installed_children_still_fails(self):
        children = "\n".join(f"  - child{i:02d}" for i in range(20))
        self._skill("platform-catalog", description="Index", extra=f"skills:\n{children}\n")
        for i in range(20):
            self._skill(f"child{i:02d}", description="y" * 200)
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        # The index links to 20 children, but all 21 are still installed and listed.
        self.assertEqual(catalog["always_loaded_count"], 21)
        self.assertEqual(catalog["on_demand_count"], 0)
        self.assertTrue(catalog["has_index"])
        self.assertEqual(catalog["status"], "fail")
        self.assertIn("still leave their children installed", catalog["recommendation"])
        indexes = catalog["indexes"]
        self.assertEqual(indexes[0]["name"], "platform-catalog")
        self.assertEqual(len(indexes[0]["children"]), 20)

    def test_index_plus_too_many_ungrouped_peers_still_fails(self):
        self._skill("platform-catalog", description="Index", extra="skills:\n  - child\n")
        self._skill("child", description="hidden")
        for i in range(15):
            self._skill(f"peer{i:02d}")
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        # index + child + 15 peers = 17 listed; the link hides nothing
        self.assertEqual(catalog["always_loaded_count"], 17)
        self.assertEqual(catalog["on_demand_count"], 0)
        self.assertTrue(catalog["has_index"])
        self.assertFalse(catalog["flat"])
        self.assertEqual(catalog["status"], "fail")
        self.assertIn("index/catalog", catalog["recommendation"])
        self.assertIn("17", catalog["recommendation"])

    def test_user_skills_count_toward_the_catalog_unless_no_user(self):
        for i in range(15):
            self._skill(f"s{i:02d}")
        write(
            self.fx.home / ".claude" / "skills" / "extra" / "SKILL.md",
            "---\nname: extra\ndescription: x\n---\n",
        )
        _, with_user = self.fx.inventory()
        self.assertEqual(with_user["skill_catalog"]["always_loaded_count"], 16)
        self.assertEqual(with_user["skill_catalog"]["status"], "fail")
        _, without = self.fx.inventory("--no-user")
        self.assertEqual(without["skill_catalog"]["always_loaded_count"], 15)
        self.assertEqual(without["skill_catalog"]["status"], "pass")

    def test_not_model_invoked_skills_are_outside_the_flat_count(self):
        for i in range(15):
            self._skill(f"s{i:02d}")
        self._skill("manual", extra="disable-model-invocation: true\n")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["skill_catalog"]["always_loaded_count"], 15)
        self.assertEqual(report["skill_catalog"]["status"], "pass")


class SkillInvocationTest(Case):
    def _skill(self, name, description="x", extra=""):
        write(
            self.fx.root / ".claude" / "skills" / name / "SKILL.md",
            f"---\nname: {name}\ndescription: {description}\n{extra}---\n",
        )

    def _session(self, stem, events, raw=""):
        # Every fixture session has one user turn, so it is a usable transcript.
        opener = {"type": "user", "message": {"content": "hello"}}
        lines = [json.dumps(event) for event in [opener, *events]]
        text = "\n".join(lines)
        if raw:
            text = f"{text}\n{raw}" if text else raw
        write(self.fx.sessions / f"{stem}.jsonl", text + "\n")

    def _skill_call(self, skill):
        return {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Skill", "input": {"skill": skill}},
                    {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
                ]
            },
        }

    def test_missing_sessions_skip_invocation_check_and_do_not_pass(self):
        self.fx.sessions.rmdir()
        self._skill("alpha")
        self._skill("beta")
        proc, report = self.fx.mine("--no-user")
        self.assert_pristine(proc)
        self.assertEqual(report["sessions"], 0)
        self.assertIn("correction mining skipped", report["note"])
        invocations = report["skill_invocations"]
        self.assertEqual(invocations["status"], "inconclusive")
        self.assertNotEqual(invocations["status"], "pass")
        self.assertEqual(invocations["rare"], [])
        self.assertEqual(invocations["by_skill"], [])
        self.assertIsNone(invocations["cluster_recommendation"])
        self.assertIn("did not run", invocations["reason"])

    def test_counts_skill_names_alongside_tool_counts(self):
        self._skill("alpha")
        self._session(
            "s1",
            [
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "tool_use", "name": "Skill", "input": {"skill": "alpha"}},
                            {"type": "tool_use", "name": "Skill", "input": {"skill": "plugin:alpha"}},
                            {"type": "tool_use", "name": "Skill", "input": {"name": "beta"}},
                            {"type": "tool_use", "name": "Skill", "input": {}},
                            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
                            "not-a-call",
                        ]
                    },
                },
            ],
            raw='{not json\n"just a string"',
        )
        proc, report = self.fx.mine("--no-user", "--top", "1")
        self.assert_pristine(proc)
        self.assertEqual(report["tool_calls"]["Skill"], 4)
        self.assertEqual(report["tool_calls"]["Bash"], 1)
        invocations = report["skill_invocations"]
        self.assertEqual(invocations["status"], "ran")
        self.assertEqual(invocations["total"], 4)
        self.assertEqual(invocations["sessions"], 1)
        self.assertEqual(invocations["rate_threshold"], 0.01)
        self.assertEqual(invocations["min_sessions_for_remove"], 10)
        by_name = {item["name"]: item for item in invocations["by_skill"]}
        self.assertEqual(by_name["alpha"]["invocations"], 2)
        self.assertEqual(by_name["alpha"]["sessions"], 1)
        self.assertTrue(by_name["alpha"]["always_loaded"])
        self.assertEqual(by_name["beta"]["invocations"], 1)
        self.assertFalse(by_name["beta"]["always_loaded"])
        self.assertEqual(by_name["?"]["invocations"], 1)
        self.assertFalse(by_name["?"]["always_loaded"])
        self.assertNotIn("beta", {item["name"] for item in invocations["rare"]})
        self.assertNotIn("?", {item["name"] for item in invocations["rare"]})

    def test_zero_invocations_and_rate_threshold(self):
        self._skill("quiet")
        self._skill("busy")
        for i in range(10):
            events = [self._skill_call("busy")] if i == 0 else []
            self._session(f"s{i:02d}", events)
        _, report = self.fx.mine("--no-user")
        rare = {item["name"]: item for item in report["skill_invocations"]["rare"]}
        self.assertIn("quiet", rare)
        self.assertNotIn("busy", rare)
        self.assertEqual(rare["quiet"]["invocations"], 0)
        self.assertEqual(rare["quiet"]["action"], "remove-tool")
        self.assertIn("0 invocations across 10 mined sessions", rare["quiet"]["reason"])
        self.assertIsNone(report["skill_invocations"]["cluster_recommendation"])

        # 9 sessions is too small for remove-tool: two unused skills are a cluster
        for path in self.fx.sessions.glob("*.jsonl"):
            path.unlink()
        self._skill("also-quiet")
        for i in range(9):
            self._session(f"t{i}", [])
        _, report = self.fx.mine("--no-user")
        rare = {item["name"]: item for item in report["skill_invocations"]["rare"]}
        self.assertEqual(set(rare), {"quiet", "busy", "also-quiet"})
        self.assertTrue(all(item["action"] == "trial-remove" for item in rare.values()))
        recommendation = report["skill_invocations"]["cluster_recommendation"]
        self.assertIn("index/catalog", recommendation)
        self.assertIn("also-quiet", recommendation)
        self.assertIn("busy", recommendation)
        self.assertIn("quiet", recommendation)

    def test_one_percent_boundary_uses_sessions_not_call_counts(self):
        self._skill("edge")
        self._skill("often")
        # 1 of 100 sessions is exactly 1%, which is not under the threshold.
        for i in range(100):
            if i == 0:
                calls = [self._skill_call("edge")] * 5
                calls.append(self._skill_call("often"))
                self._session("e00", calls)
            else:
                self._session(f"e{i:02d}", [self._skill_call("often")] if i < 2 else [])
        _, report = self.fx.mine("--no-user")
        by_name = {item["name"]: item for item in report["skill_invocations"]["by_skill"]}
        self.assertEqual(by_name["edge"]["invocations"], 5)
        self.assertEqual(by_name["edge"]["sessions"], 1)
        self.assertEqual(by_name["edge"]["session_rate"], 0.01)
        rare_names = {item["name"] for item in report["skill_invocations"]["rare"]}
        self.assertNotIn("edge", rare_names)
        # often is in 2 of 100 sessions = 2%
        self.assertNotIn("often", rare_names)

        for path in self.fx.sessions.glob("*.jsonl"):
            path.unlink()
        for i in range(101):
            if i == 0:
                self._session("u00", [self._skill_call("edge"), self._skill_call("edge")])
            else:
                self._session(f"u{i:03d}", [])
        _, report = self.fx.mine("--no-user")
        rare = {item["name"]: item for item in report["skill_invocations"]["rare"]}
        self.assertIn("edge", rare)
        self.assertEqual(rare["edge"]["invocations"], 2)
        self.assertEqual(rare["edge"]["sessions"], 1)
        self.assertEqual(rare["edge"]["action"], "remove-tool")
        self.assertIn("1 of 101 sessions", rare["edge"]["reason"])
        self.assertIn("under 1%", rare["edge"]["reason"])
        # often was not invoked in this second mine
        self.assertIn("often", rare)
        self.assertEqual(rare["often"]["invocations"], 0)

    def test_linked_children_count_but_manual_skills_are_not_flagged_rare(self):
        self._skill("platform-catalog", description="Index", extra="skills:\n  - child\n")
        self._skill("child", description="hidden")
        self._skill("manual", extra="disable-model-invocation: true\n")
        for i in range(10):
            events = [self._skill_call("child")] if i == 0 else []
            self._session(f"s{i}", events)
        _, report = self.fx.mine("--no-user")
        rare = {item["name"] for item in report["skill_invocations"]["rare"]}
        self.assertIn("platform-catalog", rare)
        self.assertNotIn("child", rare)  # used in 1 of 10 sessions = 10%
        self.assertNotIn("manual", rare)
        by_name = {item["name"]: item for item in report["skill_invocations"]["by_skill"]}
        self.assertTrue(by_name["child"]["always_loaded"])
        self.assertEqual(by_name["child"]["invocations"], 1)
        self.assertNotIn("manual", by_name)

    def test_case_and_command_forms_count_as_the_catalog_skill(self):
        self._skill("alpha")
        self._session(
            "s1",
            [
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "tool_use", "name": "Skill", "input": {"skill": "Alpha"}},
                            {
                                "type": "tool_use",
                                "name": "Skill",
                                "input": {"command": "/alpha extra"},
                            },
                        ]
                    },
                }
            ],
        )
        for i in range(9):
            self._session(f"rest{i}", [])
        _, report = self.fx.mine("--no-user")
        by_name = {item["name"]: item for item in report["skill_invocations"]["by_skill"]}
        self.assertEqual(by_name["alpha"]["invocations"], 2)
        self.assertEqual(by_name["alpha"]["sessions"], 1)
        self.assertEqual(report["skill_invocations"]["rare"], [])

    def test_user_skill_is_never_judged_rare_from_one_projects_sessions(self):
        write(
            self.fx.home / ".claude" / "skills" / "extra" / "SKILL.md",
            "---\nname: extra\ndescription: x\n---\n",
        )
        for i in range(10):
            self._session(f"s{i}", [])
        _, without = self.fx.mine("--no-user")
        self.assertEqual(without["skill_invocations"]["rare"], [])
        _, with_user = self.fx.mine()
        invocations = with_user["skill_invocations"]
        self.assertEqual(invocations["rare"], [])
        self.assertEqual(invocations["user_skills_not_judged"], ["extra"])
        row = next(r for r in invocations["by_skill"] if r["name"] == "extra")
        self.assertEqual(row["scope"], "user")

    def test_cluster_recommendation_names_are_sorted(self):
        self._skill("zeta")
        self._skill("alpha")
        for i in range(10):
            self._session(f"s{i}", [])
        _, report = self.fx.mine("--no-user")
        text = report["skill_invocations"]["cluster_recommendation"]
        self.assertLess(text.index("alpha"), text.index("zeta"))
        self.assertIn("on demand", text.lower())

    def test_repeated_corrections_and_secret_masking_still_hold(self):
        secret = "sk-abcdefghijklmnopqrstuvwxyz"
        correction = "no, don't touch the migrations again"
        other = "no, stop renaming the helpers"
        leaked = f"no, don't paste {secret} into credentials"
        for stem in ("a", "b", "c"):
            self._session(
                stem,
                [{"type": "user", "message": {"content": correction}}],
            )
        self._session("d", [{"type": "user", "message": {"content": other}}])
        self._session("e", [{"type": "user", "message": {"content": other}}])
        self._session("f", [{"type": "user", "message": {"content": leaked}}])
        proc, report = self.fx.mine("--no-user")
        self.assert_pristine(proc)
        self.assertNotIn(secret, proc.stdout)
        repeated = [c for c in report["clusters"] if c["repeated"]]
        self.assertTrue(any(c["count"] >= 3 and c["sessions"] >= 3 for c in repeated))
        self.assertTrue(any("[masked]" in example for c in report["clusters"] for example in c["examples"]))
        non = [c for c in report["clusters"] if c["count"] == 2]
        self.assertTrue(all(not c["repeated"] for c in non))


def can_symlink():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(tmp, os.path.join(tmp, "probe"))
            return True
        except (OSError, NotImplementedError):
            return False


class ClaudeContextTest(Case):
    def test_imports_pull_in_agents_md_once_and_skip_code(self):
        write(self.fx.root / "CLAUDE.md", "See @AGENTS.md and @AGENTS.md\n`@docs/x.md`\n```\n@docs/y.md\n```\n")
        write(self.fx.root / "AGENTS.md", "a" * 40 + "\n@docs/deep.md\n")
        write(self.fx.root / "docs" / "deep.md", "d" * 8)
        write(self.fx.root / "docs" / "x.md", "x" * 400)
        write(self.fx.root / "docs" / "y.md", "y" * 400)
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        items = report["evergreen"]["categories"]["root_instructions"]["items"]
        by_path = {i["path"]: i for i in items}
        self.assertEqual(set(by_path), {"CLAUDE.md", "AGENTS.md", "docs/deep.md"})
        self.assertEqual(by_path["AGENTS.md"]["imported_by"], "CLAUDE.md")
        self.assertEqual(by_path["docs/deep.md"]["imported_by"], "AGENTS.md")

    @unittest.skipUnless(can_symlink(), "this platform cannot create symlinks")
    def test_import_outside_scope_is_not_read(self):
        outside = Path(self.fx.tmp.name) / "elsewhere.md"
        write(outside, "o" * 4000)
        write(self.fx.root / "CLAUDE.md", f"@{outside}\n")
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertEqual(report["evergreen"]["total_tokens"], estimate_tokens(f"@{outside}\n"))
        self.assertIn("outside scope", json.dumps(report["skipped"]))

    @unittest.skipUnless(can_symlink(), "this platform cannot create symlinks")
    def test_symlinked_skill_counts_in_catalog_and_invocations(self):
        # The npx skills add layout from 0.1.1 must reach the 0.2.0 measurements too.
        write(self.fx.root / ".agents" / "skills" / "linked" / "SKILL.md",
              "---\nname: linked\ndescription: d\n---\n")
        (self.fx.root / ".claude" / "skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/linked", self.fx.root / ".claude" / "skills" / "linked")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["skill_catalog"]["always_loaded_count"], 1)
        self.assertEqual(report["evergreen"]["categories"]["skill_catalog"]["items"][0]["name"], "linked")
        write(self.fx.sessions / "s0.jsonl", json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        _, mined = self.fx.mine("--no-user")
        self.assertEqual([r["name"] for r in mined["skill_invocations"]["rare"]], ["linked"])

    def test_unreadable_file_does_not_hide_a_measured_overrun(self):
        write(self.fx.root / "CLAUDE.md", "c" * 80000)
        if can_symlink():
            (self.fx.root / "CLAUDE.local.md").symlink_to(self.fx.root / "missing.md")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(report["evergreen"]["status"], "fail")
        self.assertEqual(report["evergreen"]["total_is_partial"], can_symlink())
        self.assertTrue(report["evergreen"]["high_impact"])


class UsableSessionTest(Case):
    def setUp(self):
        super().setUp()
        for i in range(12):
            write(self.fx.root / ".claude" / "skills" / f"k{i}" / "SKILL.md",
                  f"---\nname: k{i}\ndescription: x\n---\n")

    def test_empty_and_junk_files_are_not_sessions(self):
        for i in range(10):
            write(self.fx.sessions / f"e{i}.jsonl", "")
        write(self.fx.sessions / "junk.jsonl", "not json\n[1, 2]\n")
        _, report = self.fx.mine("--no-user")
        self.assertEqual(report["sessions"], 11)
        self.assertEqual(report["usable_sessions"], 0)
        self.assertEqual(report["unusable_files"], 11)
        self.assertEqual(report["skill_invocations"]["status"], "inconclusive")
        self.assertEqual(report["skill_invocations"]["rare"], [])

    def test_empty_files_do_not_dilute_the_rate(self):
        user = json.dumps({"type": "user", "message": {"content": "hi"}})
        call = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "k0"}}]}})
        write(self.fx.sessions / "real.jsonl", user + "\n" + call + "\n")
        for i in range(120):
            write(self.fx.sessions / f"e{i:03d}.jsonl", "")
        _, report = self.fx.mine("--no-user")
        rare = {r["name"]: r for r in report["skill_invocations"]["rare"]}
        self.assertNotIn("k0", rare)  # 1 of 1 usable session, not 1 of 121 files
        self.assertEqual(rare["k1"]["action"], "trial-remove")

    def test_slash_command_counts_as_use_and_builtins_are_ignored(self):
        slash = {"type": "user", "message": {"content":
                 "<command-message>k0 is running</command-message>\n<command-name>/k0</command-name>"}}
        builtin = {"type": "user", "message": {"content": "<command-name>/clear</command-name>"}}
        for i in range(10):
            events = [slash, builtin] if i == 0 else [{"type": "user", "message": {"content": "hi"}}]
            write(self.fx.sessions / f"s{i}.jsonl", "\n".join(json.dumps(e) for e in events) + "\n")
        _, report = self.fx.mine("--no-user")
        by_name = {r["name"]: r for r in report["skill_invocations"]["by_skill"]}
        self.assertEqual(by_name["k0"]["invocations"], 1)
        self.assertNotIn("clear", by_name)
        self.assertNotIn("k0", {r["name"] for r in report["skill_invocations"]["rare"]})


class InstructionProfileTest(Case):
    def root_paths(self, report):
        return sorted(i["path"] for i in report["evergreen"]["categories"]["root_instructions"]["items"])

    def test_agents_md_only_project_is_counted_by_default(self):
        write(self.fx.root / "AGENTS.md", "a" * 400)
        write(self.fx.root / ".claude" / "AGENTS.md", "b" * 40)
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(self.root_paths(report), [".claude/AGENTS.md", "AGENTS.md"])
        self.assertEqual(report["evergreen"]["total_tokens"], 100 + 10)
        profile = report["evergreen"]["instruction_profile"]
        self.assertEqual((profile["value"], profile["source"], profile["agents_md_read"]),
                         ("claude-md-or-agents-md", "default", True))

    def test_claude_local_md_alone_stops_agents_md(self):
        write(self.fx.root / "AGENTS.md", "a" * 400)
        write(self.fx.root / "CLAUDE.local.md", "l")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(self.root_paths(report), ["CLAUDE.local.md"])
        reasons = {i["path"]: i["reason"] for i in report["evergreen"]["excluded"]}
        self.assertIn("CLAUDE.md is present", reasons["AGENTS.md"])

    def test_user_setting_reads_both_without_counting_an_import_twice(self):
        write(self.fx.home / ".claude" / "settings.json", json.dumps({"pluginConfigs": {
            "cc-plugin-agents-md@builtin": {"options": {"instructionFiles": "claude-md-and-agents-md"}}}}))
        write(self.fx.root / "CLAUDE.md", "@AGENTS.md\n")
        write(self.fx.root / "AGENTS.md", "a" * 400)
        _, report = self.fx.inventory()
        self.assertEqual(self.root_paths(report), ["AGENTS.md", "CLAUDE.md"])
        self.assertEqual(report["evergreen"]["instruction_profile"]["source"],
                         "~/.claude/settings.json (cc-plugin-agents-md@builtin)")

    def test_claude_md_and_managed_only_profiles(self):
        write(self.fx.root / "AGENTS.md", "a" * 400)
        write(self.fx.root / ".claude" / "rules" / "r.md", "rule")
        _, report = self.fx.inventory("--no-user", "--instruction-files=claude-md")
        self.assertEqual(self.root_paths(report), [])
        self.assertEqual(report["evergreen"]["categories"]["rules"]["tokens"], 1)
        write(self.fx.root / "CLAUDE.md", "c" * 400)
        _, report = self.fx.inventory("--no-user", "--instruction-files=managed-only")
        self.assertEqual(report["evergreen"]["total_tokens"], 0)
        proc = run_script(INVENTORY, [str(self.fx.root), "--no-user", "--instruction-files=bogus"], self.fx.home)
        self.assertEqual(proc.returncode, 2)

    def test_imports_stop_after_four_hops(self):
        write(self.fx.root / "CLAUDE.md", "@h1.md\n")
        for i in range(1, 6):
            write(self.fx.root / f"h{i}.md", f"@h{i + 1}.md\n" if i < 5 else "end\n")
        _, report = self.fx.inventory("--no-user")
        self.assertEqual(self.root_paths(report), ["CLAUDE.md", "h1.md", "h2.md", "h3.md", "h4.md"])


class ListingCapTest(Case):
    def test_when_to_use_counts_and_listing_is_cut_at_1536(self):
        long = "w" * 2000
        write(self.fx.root / ".claude" / "skills" / "big" / "SKILL.md",
              f"---\nname: big\ndescription: d\nwhen_to_use: {long}\n---\n")
        _, report = self.fx.inventory("--no-user")
        item = report["evergreen"]["categories"]["skill_catalog"]["items"][0]
        self.assertEqual(item["chars"], len("big\n") + 1536)


class ScoreDerivationTest(Case):
    def score(self, *extra, sessions=None):
        inv = Path(self.fx.tmp.name) / "inv.json"
        _, report = self.fx.inventory("--no-user")
        inv.write_text(json.dumps(report), encoding="utf-8")
        findings = Path(self.fx.tmp.name) / "findings.json"
        findings.write_text(json.dumps({"findings": []}), encoding="utf-8")
        args = [str(inv), str(findings)]
        if sessions is not None:
            ses = Path(self.fx.tmp.name) / "ses.json"
            ses.write_text(json.dumps(sessions), encoding="utf-8")
            args.append(f"--sessions={ses}")
        return load_json(run_script(SCORE, args, self.fx.home))

    def test_measured_overrun_fails_check_3_without_a_finding(self):
        write(self.fx.root / "CLAUDE.md", "c" * 40000)
        self.assertEqual(self.score()["checks"]["3"]["status"], "fail")

    def test_sixteen_skills_fail_check_4_without_a_finding(self):
        for i in range(16):
            write(self.fx.root / ".claude" / "skills" / f"s{i}" / "SKILL.md",
                  f"---\nname: s{i}\ndescription: x\n---\n")
        self.assertEqual(self.score()["checks"]["4"]["status"], "fail")

    def test_rules_only_budget_is_measured_without_instruction_files(self):
        write(self.fx.root / ".claude" / "rules" / "a.md", "rule")
        self.assertEqual(self.score()["checks"]["3"]["status"], "pass")


class DocsTest(unittest.TestCase):
    def test_docs_cover_the_three_checks_and_inconclusive_is_not_pass(self):
        skill = (REPO / "skills" / "harness-audit" / "SKILL.md").read_text(encoding="utf-8")
        checks = (REPO / "skills" / "harness-audit" / "references" / "checks.md").read_text(encoding="utf-8")
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        cases = (REPO / "tests" / "test-cases.md").read_text(encoding="utf-8")
        plugin = (REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        for blob in (skill, checks, readme):
            self.assertIn("evergreen", blob.lower())
        self.assertIn("8,000", checks)
        self.assertIn("16,000", checks)
        self.assertIn("15", checks)
        self.assertIn("1%", checks)
        self.assertIn("ceil(chars/4)", checks)
        self.assertIn("index/catalog", checks)
        self.assertRegex(checks, r"[Ii]nconclusive is not a pass")
        self.assertIn("this skill's own", checks)
        self.assertIn("this skill's own", readme)
        self.assertIn("x/6", skill)
        self.assertIn("0.2.0", changelog)
        self.assertIn("0.2.0", plugin)
        self.assertIn("evergreen", cases.lower())
        self.assertIn("Perplexity", readme)


if __name__ == "__main__":
    unittest.main()
