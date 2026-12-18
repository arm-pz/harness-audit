#!/usr/bin/env python3
"""Score a harness audit: x/6 with every empty check marked INCONCLUSIVE, never a pass.

Usage: python score.py <inventory.json> <findings.json> [--sessions=<sessions.json>]

findings.json: {"findings": [{"check": 1-6, "action": "<action>"}],
                "inconclusive": {"<check>": "<reason>"}}   # optional, adds to what is derived
Leave out --sessions when session mining was skipped. Standard library only.

A check fails when it has a finding at delete, enforce, add-rule, merge, remove-tool or
handoff level; trial-remove costs nothing. A check with no failing finding passes only if it
had something to examine. What it needs is derived from the inventory and sessions, and the
findings file can add reasons but never clear a derived one. Failures the scripts measured
(evergreen budget, flat catalog, a rare skill at remove-tool) count even if no finding names them.
"""
import json
import sys

COSTS_A_POINT = {"delete", "enforce", "add-rule", "merge", "remove-tool", "handoff"}
CHECKS = range(1, 7)


def derived_inconclusive(inventory: dict, sessions) -> dict:
    sessions_data = sessions or {}
    # Files with no user or assistant record are not sessions (0.2.0 counts them apart).
    mined = sessions_data.get("usable_sessions", sessions_data.get("sessions", 0))
    usage = ("session mining skipped" if sessions is None
             else f"{mined} session(s) mined, fewer than 2")
    has_rules = bool(inventory.get("instruction_files") or inventory.get("rules"))
    has_tools = bool(inventory.get("mcp_servers") or inventory.get("skills"))
    out = {}
    if mined < 2:
        out[1] = f"corrections not checked: {usage}"
    if not has_rules:
        out[2] = out[5] = "no instruction files or rules files to examine"
    evergreen = inventory.get("evergreen") or {}
    catalog = inventory.get("skill_catalog") or {}
    if not inventory.get("instruction_files") and not evergreen.get("total_tokens"):
        out[3] = "no instruction files and no always-loaded context to measure"
    elif evergreen.get("status") == "inconclusive":
        out[3] = ("evergreen budget not fully measured; unreadable: "
                  + ", ".join(evergreen.get("unreadable") or []))
    if not inventory.get("instruction_files"):
        out[6] = "no instruction files, so no references to verify"
    if not has_tools:
        out[4] = "no MCP servers or skills to assess"
    elif catalog.get("status") == "inconclusive":
        out[4] = "flat-catalog count not fully measured: a skill file could not be read"
    elif mined < 2:
        # Static overlap can still be judged, but zero calls observed is not the same as
        # usage not checked, so a check 4 with no finding here has not passed.
        out[4] = f"tool usage not checked: {usage}; no overlap found"
    return out


def derived_failing(inventory: dict, sessions) -> dict:
    """Failures the scripts measured. A findings file cannot clear them by leaving them out."""
    out = {}
    if (inventory.get("evergreen") or {}).get("status") == "fail":
        out[3] = "evergreen budget over 8,000 tokens"
    if (inventory.get("skill_catalog") or {}).get("status") == "fail":
        out[4] = "more than 15 always-loaded skills"
    rare = ((sessions or {}).get("skill_invocations") or {}).get("rare") or []
    if any(r.get("action") == "remove-tool" for r in rare):
        out[4] = "always-loaded skill invoked in under 1% of 10+ sessions"
    return out


def score(inventory: dict, findings: dict, sessions=None) -> dict:
    unclear = derived_inconclusive(inventory, sessions)
    for key, reason in (findings.get("inconclusive") or {}).items():
        unclear.setdefault(int(key), reason)
    failing = {int(f["check"]) for f in findings.get("findings") or []
               if f.get("action") in COSTS_A_POINT}
    failing |= set(derived_failing(inventory, sessions))
    checks = {}
    for n in CHECKS:
        if n in failing:
            checks[n] = {"status": "fail"}
        elif n in unclear:
            checks[n] = {"status": "inconclusive", "reason": unclear[n]}
        else:
            checks[n] = {"status": "pass"}
    passed = sum(c["status"] == "pass" for c in checks.values())
    empty = sum(c["status"] == "inconclusive" for c in checks.values())
    return {"score": passed, "inconclusive": empty,
            "line": f"{passed}/6 checks passing ({empty} inconclusive)",
            "checks": {str(n): c for n, c in checks.items()}}


def load(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__)
        return 2
    sessions = next((load(a.split("=", 1)[1]) for a in sys.argv[1:]
                     if a.startswith("--sessions=")), None)
    json.dump(score(load(args[0]), load(args[1]), sessions), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
