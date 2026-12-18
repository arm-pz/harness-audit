"""inventory.py counts what an agent actually loads, including symlinked installs.

Run: python -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "harness-audit" / "scripts" / "inventory.py"


def _can_symlink() -> bool:
    # Windows needs Developer Mode or admin rights to create symlinks.
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(tmp, Path(tmp) / "probe")
            return True
        except (OSError, NotImplementedError, AttributeError):
            return False


CAN_SYMLINK = _can_symlink()


def inventory(root, *flags, home=None):
    flags = flags or (() if home else ("--no-user",))
    env = dict(os.environ, HOME=str(home)) if home else None
    out = subprocess.run([sys.executable, str(SCRIPT), str(root), *flags],
                         capture_output=True, text=True, check=True, timeout=30, env=env)
    return json.loads(out.stdout)


@unittest.skipUnless(CAN_SYMLINK, "this platform cannot create symlinks")
class SymlinkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_skill_linked_by_npx_skills_add_is_counted(self):
        # npx skills add puts the skill in .agents/skills and links it into .claude/skills.
        self.write(".agents/skills/demo/SKILL.md", "---\nname: demo\n---\nbody\n")
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/demo", self.root / ".claude/skills/demo")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 1)
        skill = report["skills"][0]
        self.assertEqual(skill["lines"], 4)
        self.assertEqual(os.path.realpath(skill["linked_to"]),
                         os.path.realpath(self.root / ".agents/skills/demo/SKILL.md"))

    def test_plain_skill_has_no_linked_to(self):
        self.write(".claude/skills/plain/SKILL.md", "---\nname: plain\n---\n")
        skill = inventory(self.root)["skills"][0]
        self.assertNotIn("linked_to", skill)

    def test_linked_rules_folder_is_read(self):
        self.write("shared/rules/a.md", "one rule\n")
        (self.root / ".claude").mkdir()
        os.symlink("../shared/rules", self.root / ".claude/rules")
        report = inventory(self.root)
        self.assertEqual(len(report["rules"]), 1)
        self.assertEqual(report["totals"]["rule_lines"], 1)

    def test_symlink_loop_is_visited_once(self):
        self.write(".claude/skills/demo/SKILL.md", "---\nname: demo\n---\n")
        os.symlink("..", self.root / ".claude/skills/demo/loop")
        self.assertEqual(inventory(self.root)["totals"]["skills"], 1)

    def test_skill_folders_named_like_build_output_are_counted(self):
        for name in ("build", "dist", "bin", "target", "vendor"):
            self.write(f".claude/skills/{name}/SKILL.md", "---\n---\n")
        self.write(".claude/commands/build/deploy.md", "deploy\n")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 5)
        self.assertEqual(len(report["commands"]), 1)

    def test_node_modules_inside_a_skill_is_skipped(self):
        self.write(".claude/skills/demo/SKILL.md", "---\n---\n")
        self.write(".claude/skills/demo/node_modules/pkg/SKILL.md", "---\n---\n")
        self.assertEqual(inventory(self.root)["totals"]["skills"], 1)

    def test_whole_skills_folder_linked(self):
        self.write(".agents/skills/a/SKILL.md", "---\n---\n")
        self.write(".agents/skills/b/SKILL.md", "---\n---\n")
        (self.root / ".claude").mkdir()
        os.symlink("../.agents/skills", self.root / ".claude/skills")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 2)
        self.assertTrue(all("linked_to" in s for s in report["skills"]))

    def test_skill_md_itself_linked(self):
        self.write("docs/demo-skill.md", "---\nname: demo\n---\n")
        (self.root / ".claude/skills/demo").mkdir(parents=True)
        os.symlink("../../../docs/demo-skill.md", self.root / ".claude/skills/demo/SKILL.md")
        skill = inventory(self.root)["skills"][0]
        self.assertEqual(skill["lines"], 3)
        self.assertEqual(os.path.realpath(skill["linked_to"]),
                         os.path.realpath(self.root / "docs/demo-skill.md"))

    def test_broken_link_is_skipped_and_reported(self):
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/gone", self.root / ".claude/skills/gone")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 0)
        self.assertEqual([s["reason"] for s in report["skipped"]], ["broken symlink"])

    def test_two_links_to_one_skill_count_twice(self):
        # The agent loads the skill under both names, so both count.
        self.write(".agents/skills/demo/SKILL.md", "---\n---\n")
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../../.agents/skills/demo", self.root / ".claude/skills/demo")
        os.symlink("../../.agents/skills/demo", self.root / ".claude/skills/demo2")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 2)
        self.assertEqual(len({os.path.realpath(s["linked_to"]) for s in report["skills"]}), 1)

    def test_link_inside_claude_folder_is_marked(self):
        self.write(".claude/store/x/SKILL.md", "---\n---\n")
        (self.root / ".claude/skills").mkdir(parents=True)
        os.symlink("../store/x", self.root / ".claude/skills/x")
        skill = inventory(self.root)["skills"][0]
        self.assertIn("linked_to", skill)


@unittest.skipUnless(CAN_SYMLINK and hasattr(os, "mkfifo"), "needs symlinks and FIFOs")
class ScopeTest(unittest.TestCase):
    """Out-of-scope link targets are never entered or opened.

    The outside targets are FIFOs: opening one for reading blocks, so a script that read it
    would hit the 30-second timeout and the test would fail.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root, self.outside = base / "project", base / "outside"
        (self.root / ".claude" / "skills").mkdir(parents=True)
        (self.outside / "leak").mkdir(parents=True)
        os.mkfifo(self.outside / "leak" / "SKILL.md")
        os.mkfifo(self.outside / "CLAUDE.md")
        os.mkfifo(self.outside / "rule.md")

    def tearDown(self):
        self.tmp.cleanup()

    def link(self, rel, target):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, path)

    def test_linked_folder_outside_scope_is_skipped_not_entered(self):
        self.link(".claude/skills/leak", self.outside / "leak")
        report = inventory(self.root)
        self.assertEqual(report["totals"]["skills"], 0)
        self.assertEqual(report["totals"]["skipped"], 1)
        self.assertEqual(os.path.realpath(report["skipped"][0]["target"]),
                         os.path.realpath(self.outside / "leak"))

    def test_linked_files_outside_scope_are_skipped_not_read(self):
        self.link("CLAUDE.md", self.outside / "CLAUDE.md")
        self.link(".claude/rules/rule.md", self.outside / "rule.md")
        report = inventory(self.root)
        self.assertEqual(report["instruction_files"], [])
        self.assertEqual(report["rules"], [])
        self.assertEqual(report["totals"]["skipped"], 2)

    def test_linked_rules_folder_outside_scope_is_skipped(self):
        self.link(".claude/rules", self.outside)
        report = inventory(self.root)
        self.assertEqual(report["rules"], [])
        self.assertEqual(report["totals"]["skipped"], 1)

    def test_allow_adds_a_root(self):
        shared = Path(self.tmp.name) / "shared" / "demo"
        shared.mkdir(parents=True)
        (shared / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
        self.link(".claude/skills/demo", shared)
        self.assertEqual(inventory(self.root)["totals"]["skills"], 0)
        allowed = inventory(self.root, "--no-user", f"--allow={shared.parent}")
        self.assertEqual(allowed["totals"]["skills"], 1)
        self.assertEqual(allowed["totals"]["skipped"], 0)

    def test_global_install_under_home_agents_is_in_scope(self):
        # npx skills add -g puts the skill in ~/.agents/skills and links it into ~/.claude/skills.
        home = Path(self.tmp.name) / "home"
        skill = home / ".agents" / "skills" / "demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
        (home / ".claude" / "skills").mkdir(parents=True)
        os.symlink(skill, home / ".claude" / "skills" / "demo")
        report = inventory(self.root, home=home)
        self.assertEqual(report["totals"]["skills"], 1)
        self.assertEqual(report["totals"]["skipped"], 0)


if __name__ == "__main__":
    unittest.main()
