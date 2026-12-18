#!/usr/bin/env python3
"""List an agent harness in a project and print it as JSON.

Usage: python inventory.py <project-root> [--no-user] [--allow=<dir> ...]
                            [--instruction-files=<claude-md-or-agents-md|claude-md-and-agents-md|claude-md|managed-only>]

Finds instruction files, .claude/ rules, settings, hooks, MCP servers,
skills, commands and agents, in the project and (unless --no-user) in
~/.claude. Also estimates always-loaded (evergreen) tokens for Claude Code
and whether the skill catalog is a flat list over the size threshold.
Read-only. Standard library only.

Scope: symlinks are followed only to targets inside the project root and,
unless --no-user, ~/.claude and ~/.agents (where `npx skills add -g` puts
skills). Each --allow=<dir> adds a root. A link whose target is outside
every root is never opened or entered; it is listed under "skipped".
"""
import json
import os
import sys
from pathlib import Path

from common import INSTRUCTION_NAMES, INSTRUCTION_PROFILES, build_reports, instruction_profile
SKIP_DIRS = {".git", "node_modules", "bin", "obj", "dist", "build", ".venv",
             "venv", "__pycache__", ".next", "target", "vendor"}
# Inside .claude/skills, rules, commands and agents a folder may be named build, dist or bin,
# so only these are skipped there.
HARNESS_SKIP_DIRS = {".git", "node_modules"}
MAX_DEPTH = 12


def line_count(path: Path) -> int:
    try:
        return sum(1 for _ in path.open(encoding="utf-8", errors="replace"))
    except OSError:
        return -1


class Scope:
    """The roots the inventory may read. Every path is resolved and checked before it is opened."""

    def __init__(self, roots):
        self.roots = [os.path.realpath(r) for r in roots]
        self.skipped = []

    def allows(self, path) -> bool:
        real = os.path.realpath(path)
        for r in self.roots:
            try:
                if os.path.commonpath([real, r]) == r:
                    return True
            except ValueError:  # different drives on Windows
                continue
        self.skip(path, "symlink target outside scope")
        return False

    def skip(self, path, reason: str):
        entry = {"path": str(path), "target": os.path.realpath(path), "reason": reason}
        if entry not in self.skipped:
            self.skipped.append(entry)


def walk(root: Path, scope: Scope, max_depth: int = 6):
    stack, seen = [(root, 0)], set()
    while stack:
        current, depth = stack.pop()
        real = os.path.realpath(current)
        if real in seen:
            continue
        seen.add(real)
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink() and not scope.allows(entry):
                continue
            if entry.is_dir():
                if entry.name not in SKIP_DIRS and depth < max_depth:
                    stack.append((entry, depth + 1))
            else:
                yield entry


def find_files(folder: Path, name_or_suffix: str, scope: Scope):
    """Files under folder matching a name ("SKILL.md") or suffix (".md"), in-scope symlinks followed.

    Path.rglob does not follow symlinked folders, and `npx skills add` installs each skill into
    .claude/skills as a symlink to .agents/skills/<name>, so rglob would count those skills as 0.
    A folder or file is checked against the scope before it is entered or read. A folder is not
    entered again from inside itself, so a symlink loop stops, but two links to the same skill
    are both listed, because the agent loads it under both names. Broken links are skipped.
    """
    if not folder.is_dir() or not scope.allows(folder):
        return []
    found = []

    def wanted(name: str) -> bool:
        return name == name_or_suffix or (name_or_suffix.startswith(".") and name.endswith(name_or_suffix))

    def visit(current: Path, ancestors: frozenset, depth: int):
        real = os.path.realpath(current)
        if real in ancestors or depth > MAX_DEPTH:
            return
        ancestors = ancestors | {real}
        try:
            names = sorted(os.listdir(current))
        except OSError:
            return
        for name in names:
            path = current / name
            if path.is_symlink() and not path.exists():
                scope.skip(path, "broken symlink")
                continue
            if path.is_dir():
                if name not in HARNESS_SKIP_DIRS and scope.allows(path):
                    visit(path, ancestors, depth + 1)
            elif wanted(name) and scope.allows(path):
                found.append(path)

    visit(folder, frozenset(), 0)
    return sorted(found)


def file_entry(path: Path, base: Path):
    """A listed file; linked_to names where it really lives when any symlink on its path moves it."""
    entry = {"path": str(path), "lines": line_count(path)}
    real = os.path.realpath(path)
    unlinked = os.path.join(os.path.realpath(base), os.path.relpath(path, base))
    if os.path.normcase(real) != os.path.normcase(unlinked):
        entry["linked_to"] = real
    return entry


def load_json(path: Path, scope: Scope):
    if not path.exists() or not scope.allows(path):
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def hooks_from(settings: dict, source: str):
    out = []
    for event, groups in (settings.get("hooks") or {}).items():
        for group in groups or []:
            for hook in group.get("hooks", []) or []:
                out.append({"source": source, "event": event,
                            "matcher": group.get("matcher", ""),
                            "command": hook.get("command", "")})
    return out


def mcp_from(config: dict, source: str):
    servers = (config or {}).get("mcpServers") or {}
    return [{"source": source, "name": name,
             "command": (spec or {}).get("command") or (spec or {}).get("url", "")}
            for name, spec in servers.items()]


def scan_claude_dir(base: Path, label: str, report: dict, scope: Scope):
    if not base.is_dir() or not scope.allows(base):
        return
    for name in ("settings.json", "settings.local.json"):
        path = base / name
        data = load_json(path, scope)
        if data is not None:
            report["settings"].append(str(path))
            report["hooks"].extend(hooks_from(data, f"{label}:{name}"))
            report["mcp_servers"].extend(mcp_from(data, f"{label}:{name}"))
            perms = data.get("permissions") or {}
            for key in ("allow", "deny", "ask"):
                if perms.get(key):
                    report["permissions"][f"{label}:{key}"] = len(perms[key])
    for kind in ("rules", "commands", "agents"):
        folder = base / kind
        if folder.is_dir():
            for f in find_files(folder, ".md", scope):
                report[kind].append(file_entry(f, base))
    skills = base / "skills"
    if skills.is_dir():
        for f in find_files(skills, "SKILL.md", scope):
            report["skills"].append(file_entry(f, base))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    root = Path(args[0]).resolve()
    include_user = "--no-user" not in sys.argv
    home = Path.home()
    roots = [root] + ([home / ".claude", home / ".agents", home / ".claude.json"] if include_user else [])
    roots += [Path(a.split("=", 1)[1]).expanduser() for a in sys.argv[1:] if a.startswith("--allow=")]
    scope = Scope(roots)

    report = {"project": str(root), "instruction_files": [], "settings": [],
              "hooks": [], "mcp_servers": [], "permissions": {}, "rules": [],
              "commands": [], "agents": [], "skills": [], "lint_and_ci": [],
              "scope": scope.roots, "skipped": scope.skipped}

    for f in walk(root, scope):
        if f.name in INSTRUCTION_NAMES:
            report["instruction_files"].append(
                {"path": str(f.relative_to(root)), "lines": line_count(f)})
        elif f.name in {".pre-commit-config.yaml", ".editorconfig", ".eslintrc",
                        ".eslintrc.json", "eslint.config.js", "ruff.toml",
                        ".golangci.yml", "Directory.Build.props", ".husky"} \
                or ".github/workflows" in str(f).replace("\\", "/"):
            report["lint_and_ci"].append(str(f.relative_to(root)))

    mcp = load_json(root / ".mcp.json", scope)
    if mcp is not None:
        report["mcp_servers"].extend(mcp_from(mcp, "project:.mcp.json"))
    scan_claude_dir(root / ".claude", "project", report, scope)

    if include_user:
        user_md = home / ".claude" / "CLAUDE.md"
        if user_md.is_file() and scope.allows(user_md):
            report["instruction_files"].append(
                {"path": str(user_md), "lines": line_count(user_md)})
        scan_claude_dir(home / ".claude", "user", report, scope)
        user_cfg = load_json(home / ".claude.json", scope)
        if user_cfg is not None:
            report["mcp_servers"].extend(mcp_from(user_cfg, "user:.claude.json"))
            proj = (user_cfg.get("projects") or {}).get(str(root)) or {}
            report["mcp_servers"].extend(mcp_from(proj, "user:.claude.json(project)"))

    flag = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--instruction-files=")), None)
    if flag and flag not in INSTRUCTION_PROFILES:
        print(f"--instruction-files must be one of: {', '.join(INSTRUCTION_PROFILES)}", file=sys.stderr)
        return 2
    user_settings = load_json(home / ".claude" / "settings.json", scope) if include_user else None
    profile = instruction_profile(user_settings, flag)

    report["instruction_files"].sort(key=lambda x: -x["lines"])
    evergreen, skill_catalog, _catalog = build_reports(
        root,
        report["instruction_files"],
        report["rules"],
        [item["path"] for item in report["skills"]],
        report["mcp_servers"],
        allows=scope.allows,
        profile=profile,
    )
    report["evergreen"] = evergreen
    report["skill_catalog"] = skill_catalog
    report["totals"] = {
        "instruction_lines": sum(max(f["lines"], 0) for f in report["instruction_files"]),
        "rule_lines": sum(max(f["lines"], 0) for f in report["rules"]),
        "hooks": len(report["hooks"]),
        "mcp_servers": len(report["mcp_servers"]),
        "skills": len(report["skills"]),
        "skipped": len(report["skipped"]),
        "evergreen_tokens": evergreen["total_tokens"],
    }
    json.dump(report, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
