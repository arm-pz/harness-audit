"""score.py never turns an empty check into a pass.

Run: python -m unittest discover -s tests
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "harness-audit" / "scripts" / "score.py"
EMPTY = {"instruction_files": [], "rules": [], "mcp_servers": [], "skills": []}
FULL = {"instruction_files": [{"path": "CLAUDE.md", "lines": 80}],
        "rules": [{"path": ".claude/rules/a.md", "lines": 5}],
        "mcp_servers": [{"name": "github"}], "skills": [{"path": "s/SKILL.md"}]}


def run(inventory, findings=None, sessions=None):
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for name, data in (("inventory", inventory), ("findings", findings or {}),
                           ("sessions", sessions)):
            if data is not None:
                paths[name] = Path(tmp) / f"{name}.json"
                paths[name].write_text(json.dumps(data), encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT), str(paths["inventory"]), str(paths["findings"])]
        if "sessions" in paths:
            cmd.append(f"--sessions={paths['sessions']}")
        out = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)
        return json.loads(out.stdout)


def statuses(result):
    return {int(k): v["status"] for k, v in result["checks"].items()}


class ScoreTest(unittest.TestCase):
    def test_empty_inventory_with_mining_skipped_scores_nothing(self):
        result = run(EMPTY)
        self.assertEqual(result["line"], "0/6 checks passing (6 inconclusive)")
        self.assertEqual(result["checks"]["4"]["reason"], "no MCP servers or skills to assess")

    def test_caffeinity_run_of_2026_11_13(self):
        # One skill, no instruction files or rules, one session, a handoff under check 4.
        inventory = dict(EMPTY, skills=[{"path": ".claude/skills/trigger-coverage/SKILL.md"}])
        result = run(inventory, {"findings": [{"check": 4, "action": "handoff"}]},
                     sessions={"sessions": 1})
        self.assertEqual(result["line"], "0/6 checks passing (5 inconclusive)")
        self.assertEqual(statuses(result)[4], "fail")

    def test_tools_without_mined_usage_are_inconclusive_not_passed(self):
        result = run(FULL)
        self.assertEqual(statuses(result)[4], "inconclusive")
        self.assertIn("tool usage not checked: session mining skipped",
                      result["checks"]["4"]["reason"])

    def test_static_overlap_finding_still_counts_without_sessions(self):
        result = run(FULL, {"findings": [{"check": 4, "action": "merge"}]})
        self.assertEqual(statuses(result)[4], "fail")

    def test_full_harness_with_sessions_and_no_findings_passes(self):
        result = run(FULL, sessions={"sessions": 12})
        self.assertEqual(result["line"], "6/6 checks passing (0 inconclusive)")

    def test_trial_remove_costs_no_point(self):
        result = run(FULL, {"findings": [{"check": 2, "action": "trial-remove"}]},
                     sessions={"sessions": 12})
        self.assertEqual(statuses(result)[2], "pass")

    def test_findings_file_adds_but_cannot_clear_an_inconclusive(self):
        result = run(EMPTY, {"inconclusive": {"4": "looks fine", "6": "extra"}})
        self.assertEqual(result["checks"]["4"]["reason"], "no MCP servers or skills to assess")
        added = run(FULL, {"inconclusive": {"6": "only generated paths named"}},
                    sessions={"sessions": 12})
        self.assertEqual(added["checks"]["6"]["reason"], "only generated paths named")
        self.assertEqual(added["score"], 5)


if __name__ == "__main__":
    unittest.main()
