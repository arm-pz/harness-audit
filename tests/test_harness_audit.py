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


def estimate_tokens(text: str) -> int:
    """Contract: ceil(chars/4). Empty text is 0 tokens."""
    if not text:
        return 0
    return (len(text) + 3) // 4


def mcp_text(name, spec) -> str:
    """Always-loaded MCP entry text. Env values are not model context."""
    parts = [name]
    for key in ("command", "url", "type"):
        value = (spec or {}).get(key)
        if value:
            parts.append(str(value))
    for arg in (spec or {}).get("args") or []:
        parts.append(str(arg))
    return " ".join(parts)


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
        for name in ("root_instructions", "rules", "skill_catalog", "mcp_servers"):
            self.assertEqual(evergreen["categories"][name]["tokens"], 0)
            self.assertEqual(evergreen["categories"][name]["items"], [])

    def test_ceil_chars_over_4_and_category_sum(self):
        root = "abcde"  # 5 chars -> 2 tokens
        rule = "abcdefgh"  # 8 -> 2
        write(self.fx.root / "CLAUDE.md", root)
        write(self.fx.root / "GEMINI.md", "abcd")  # 4 -> 1, also a root instruction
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
        server_tokens = estimate_tokens(mcp_text("secret-srv", spec))
        self.assertEqual(cats["root_instructions"]["tokens"], root_tokens)
        self.assertEqual(cats["rules"]["tokens"], rule_tokens)
        self.assertEqual(cats["skill_catalog"]["tokens"], skill_tokens)
        self.assertEqual(cats["mcp_servers"]["tokens"], server_tokens)
        self.assertEqual(
            evergreen["total_tokens"],
            root_tokens + rule_tokens + skill_tokens + server_tokens,
        )
        self.assertEqual(report["totals"]["evergreen_tokens"], evergreen["total_tokens"])
        self.assertEqual(evergreen["status"], "pass")
        self.assertFalse(evergreen["over_budget"])
        reasons = {item["reason"] for item in evergreen["excluded"]}
        self.assertIn("nested-instruction", reasons)
        paths = {item["path"] for item in cats["root_instructions"]["items"]}
        self.assertEqual(paths, {"CLAUDE.md", "GEMINI.md"})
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

    def test_on_demand_children_drop_out_of_evergreen_tokens(self):
        index = "---\nname: platform-catalog\ndescription: Index\nskills:\n  - platform-search\n---\n"
        child = "---\nname: platform-search\ndescription: " + ("d" * 400) + "\n---\n"
        write(self.fx.root / ".claude" / "skills" / "platform-catalog" / "SKILL.md", index)
        write(
            self.fx.root / ".claude" / "skills" / "platform-catalog" / "platform-search" / "SKILL.md",
            child,
        )
        _, report = self.fx.inventory("--no-user")
        items = report["evergreen"]["categories"]["skill_catalog"]["items"]
        self.assertEqual([item["name"] for item in items], ["platform-catalog"])
        self.assertEqual(items[0]["tokens"], estimate_tokens(skill_text("platform-catalog", "Index")))
        excluded = {item["path"]: item["reason"] for item in report["evergreen"]["excluded"]}
        child_path = ".claude/skills/platform-catalog/platform-search/SKILL.md"
        self.assertEqual(excluded[child_path], "on-demand-skill")

    def test_markdown_link_and_children_key_mark_on_demand_skills(self):
        link = "---\nname: catalog\ndescription: Index\n---\nSee [search](search/SKILL.md)\n"
        child = "---\nname: search\ndescription: deep\n---\n"
        write(self.fx.root / ".claude" / "skills" / "catalog" / "SKILL.md", link)
        write(self.fx.root / ".claude" / "skills" / "catalog" / "search" / "SKILL.md", child)
        _, report = self.fx.inventory("--no-user")
        names = [item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"]]
        self.assertEqual(names, ["catalog"])

        other = "---\nname: box\ndescription: Box\nchildren:\n  - inner\n---\n"
        inner = "---\nname: inner\ndescription: hidden\n---\n"
        write(self.fx.root / ".claude" / "skills" / "box" / "SKILL.md", other)
        write(self.fx.root / ".claude" / "skills" / "inner" / "SKILL.md", inner)
        _, report = self.fx.inventory("--no-user")
        names = sorted(item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"])
        self.assertEqual(names, ["box", "catalog"])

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

    def test_unreadable_always_loaded_file_is_skipped_not_pass(self):
        link = self.fx.root / "CLAUDE.md"
        link.symlink_to(self.fx.root / "missing.md")
        write(self.fx.root / ".claude" / "rules" / "ok.md", "fine")
        proc, report = self.fx.inventory("--no-user")
        self.assert_pristine(proc)
        self.assertEqual(report["evergreen"]["status"], "skipped")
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
        self.assertEqual(report["evergreen"]["status"], "skipped")
        self.assertEqual(report["skill_catalog"]["status"], "skipped")
        self.assertNotEqual(report["skill_catalog"]["status"], "pass")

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
        self.assertEqual(report["evergreen"]["status"], "pass")
        self.assertLess(report["evergreen"]["total_tokens"], 8000)

    def test_index_plus_twenty_children_stays_under_the_threshold(self):
        children = "\n".join(f"  - child{i:02d}" for i in range(20))
        self._skill("platform-catalog", description="Index", extra=f"skills:\n{children}\n")
        for i in range(20):
            self._skill(f"child{i:02d}", description="y" * 200)
        _, report = self.fx.inventory("--no-user")
        catalog = report["skill_catalog"]
        self.assertEqual(catalog["always_loaded_count"], 1)
        self.assertEqual(catalog["on_demand_count"], 20)
        self.assertTrue(catalog["has_index"])
        self.assertFalse(catalog["flat"])
        self.assertEqual(catalog["status"], "pass")
        self.assertIsNone(catalog["recommendation"])
        self.assertEqual(
            [item["name"] for item in report["evergreen"]["categories"]["skill_catalog"]["items"]],
            ["platform-catalog"],
        )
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
        # index + 15 peers = 16 always loaded; child is on demand
        self.assertEqual(catalog["always_loaded_count"], 16)
        self.assertEqual(catalog["on_demand_count"], 1)
        self.assertTrue(catalog["has_index"])
        self.assertFalse(catalog["flat"])
        self.assertEqual(catalog["status"], "fail")
        self.assertIn("index/catalog", catalog["recommendation"])
        self.assertIn("16", catalog["recommendation"])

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
        lines = [json.dumps(event) for event in events]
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
        self.assertEqual(invocations["status"], "skipped")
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

    def test_on_demand_and_manual_skills_are_not_flagged_as_rare(self):
        self._skill("platform-catalog", description="Index", extra="skills:\n  - child\n")
        self._skill("child", description="hidden")
        self._skill("manual", extra="disable-model-invocation: true\n")
        for i in range(10):
            events = [self._skill_call("child")] if i == 0 else []
            self._session(f"s{i}", events)
        _, report = self.fx.mine("--no-user")
        rare = {item["name"] for item in report["skill_invocations"]["rare"]}
        self.assertIn("platform-catalog", rare)
        self.assertNotIn("child", rare)
        self.assertNotIn("manual", rare)
        by_name = {item["name"]: item for item in report["skill_invocations"]["by_skill"]}
        self.assertFalse(by_name["child"]["always_loaded"])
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

    def test_user_skill_is_rare_only_when_the_user_catalog_is_included(self):
        write(
            self.fx.home / ".claude" / "skills" / "extra" / "SKILL.md",
            "---\nname: extra\ndescription: x\n---\n",
        )
        for i in range(10):
            self._session(f"s{i}", [])
        _, without = self.fx.mine("--no-user")
        self.assertEqual(without["skill_invocations"]["rare"], [])
        _, with_user = self.fx.mine()
        self.assertEqual(
            [item["name"] for item in with_user["skill_invocations"]["rare"]],
            ["extra"],
        )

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


class DocsTest(unittest.TestCase):
    def test_docs_cover_the_three_checks_and_skipped_is_not_pass(self):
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
        self.assertRegex(checks, r"[Ss]kipped is not a pass")
        self.assertIn("x/6", skill)
        self.assertIn("0.2.0", changelog)
        self.assertIn("0.2.0", plugin)
        self.assertIn("evergreen", cases.lower())
        self.assertIn("Perplexity", readme)


if __name__ == "__main__":
    unittest.main()
