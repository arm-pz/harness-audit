"""Shared measurements for the harness-audit scripts. Standard library only.

Evergreen tokens are ceil(chars/4) over what Claude Code loads on every
turn: the project CLAUDE.md, CLAUDE.local.md and .claude/CLAUDE.md, the
user ~/.claude/CLAUDE.md, files they pull in with @imports, always-applied
rules, and always-loaded skill names and descriptions. Other agents' files
(AGENTS.md, GEMINI.md, .cursorrules ...) are not loaded by Claude Code
unless imported, so they stay out of the total. Skill bodies are not
evergreen. Claude Code lists the name and description of every
discoverable skill at startup (description plus when_to_use, cut at 1,536
characters); only `disable-model-invocation: true` takes one off the list.
An index skill that links to others (frontmatter `skills`, `children` or
`catalog`, or a markdown link to a SKILL.md) does not unload them, so links
are reported as structure, never subtracted.

MCP tools are evergreen too, but what the model sees is each server's tool
names, descriptions and schemas, which only the running server reports.
The config entry (command, args, url) is never shown to the model, so it
is not counted: MCP is reported as not measured, with a server count.

Perplexity's 17 Dec 2026 harness notes ("The emerging computer
architecture of intelligence") report a median session catalog cut from
41 skills to 15, skills loaded in every session but invoked in under 1%
of them, an evergreen cut of over 10,000 tokens and skill payloads above
20,000 tokens. The 15-skill and 1% thresholds come from there. The 8,000
and 16,000 token budgets are this skill's own choice, not Perplexity's.
"""
import os
import re
from pathlib import Path

EVERGREEN_TOKEN_BUDGET = 8000
EVERGREEN_HIGH_IMPACT = 16000
FLAT_CATALOG_THRESHOLD = 15
INVOCATION_RATE_THRESHOLD = 0.01
MIN_SESSIONS_FOR_REMOVE = 10
RARE_CLUSTER_MIN = 2

INSTRUCTION_NAMES = {
    "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md",
    ".cursorrules", ".windsurfrules", "copilot-instructions.md",
}
# Project-relative paths Claude Code loads on every turn.
CLAUDE_ROOT_FILES = {"CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"}
AGENTS_ROOT_FILES = {"AGENTS.md", ".claude/AGENTS.md"}
# Claude Code's "Project instructions" setting (pluginConfigs of the built-in AGENTS.md
# plugin, read from ~/.claude/settings.json). The first value is the default.
INSTRUCTION_PROFILES = ("claude-md-or-agents-md", "claude-md-and-agents-md", "claude-md", "managed-only")
AGENTS_PLUGIN_IDS = ("cc-plugin-agents-md@builtin", "agents-md@builtin")
IMPORT = re.compile(r"(?:^|\s)@((?:~/|\.{1,2}/|/)?[\w.-][^\s`)\]]*)")
MAX_IMPORT_DEPTH = 4  # Claude Code follows imports at most four hops deep
CHILD_KEYS = ("skills", "children", "catalog")
SKILL_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+SKILL\.md)[^)]*\)")
KEY_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
LIST_ITEM = re.compile(r"^\s+-\s+(.*)$")


def estimate_tokens(text: str) -> int:
    """ceil(chars/4). Empty text is 0."""
    if not text:
        return 0
    return (len(text) + 3) // 4


def read_text(path: Path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def display_path(path: Path, root: Path) -> str:
    try:
        return path.absolute().relative_to(root.absolute()).as_posix()
    except ValueError:
        return str(path)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _coerce(value: str):
    plain = _unquote(value)
    low = plain.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return plain


def parse_frontmatter(text: str):
    """Return (mapping, body). Mapping values are str, bool, or list[str]."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    data = {}
    block = lines[1:end]
    i = 0
    while i < len(block):
        match = KEY_LINE.match(block[i])
        if not match:
            i += 1
            continue
        key, raw = match.group(1), match.group(2).strip()
        if raw[:1] in (">", "|"):
            style = raw[0]
            i += 1
            chunk = []
            while i < len(block) and (block[i].startswith((" ", "\t")) or block[i].strip() == ""):
                if block[i].strip() == "":
                    chunk.append("")
                else:
                    chunk.append(block[i].strip())
                i += 1
            if style == ">":
                data[key] = " ".join(part for part in chunk if part).strip()
            else:
                data[key] = "\n".join(chunk).strip()
            continue
        if raw == "[]":
            data[key] = []
            i += 1
            continue
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1].strip()
            data[key] = [_unquote(part.strip()) for part in inner.split(",") if part.strip()]
            i += 1
            continue
        if raw == "":
            items = []
            j = i + 1
            while j < len(block):
                item = LIST_ITEM.match(block[j])
                if not item:
                    break
                items.append(_unquote(item.group(1)))
                j += 1
            if items:
                data[key] = items
                i = j
                continue
            data[key] = ""
            i += 1
            continue
        data[key] = _coerce(raw)
        i += 1
    body = "\n".join(lines[end + 1:])
    return data, body


def _nonempty_scope(value) -> bool:
    if isinstance(value, list):
        return any(str(item).strip() for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return False


def rule_exclusion(meta: dict):
    """None when the rule is always applied, else an exclusion reason."""
    if meta.get("alwaysApply") is False:
        return "not-always-applied"
    if meta.get("alwaysApply") is True:
        return None
    if _nonempty_scope(meta.get("paths")) or _nonempty_scope(meta.get("globs")):
        return "path-scoped-rule"
    return None


LISTING_CAP = 1536  # Claude Code cuts description + when_to_use at this length


def skill_catalog_text(name: str, description: str, when_to_use: str = "") -> str:
    listed = "\n".join(part for part in (description, when_to_use) if part)[:LISTING_CAP]
    if listed:
        return f"{name}\n{listed}"
    return name


def _skill_refs(meta: dict, body: str, path: Path):
    refs = []
    for key in CHILD_KEYS:
        value = meta.get(key)
        if isinstance(value, list):
            refs.extend(str(item).strip() for item in value if str(item).strip())
        elif isinstance(value, str) and value.strip():
            refs.append(value.strip())
    for match in SKILL_LINK.finditer(body or ""):
        link = match.group(1)
        target = Path(os.path.normpath(str(path.parent / link)))
        refs.append(os.path.normpath(str(target.absolute())))
    return refs


def _load_skill(path: Path, root: Path):
    text = read_text(path)
    shown = display_path(path, root)
    if text is None:
        return {
            "path": path,
            "shown": shown,
            "name": path.parent.name,
            "description": "",
            "model": True,
            "refs": [],
            "unreadable": True,
            "chars": 0,
            "tokens": 0,
        }
    meta, body = parse_frontmatter(text)
    name = meta.get("name") if isinstance(meta.get("name"), str) and meta.get("name").strip() else path.parent.name
    description = meta.get("description") if isinstance(meta.get("description"), str) else ""
    when_to_use = meta.get("when_to_use") if isinstance(meta.get("when_to_use"), str) else ""
    catalog = skill_catalog_text(name, description, when_to_use)
    return {
        "path": path,
        "shown": shown,
        "name": name,
        "description": description,
        "model": meta.get("disable-model-invocation") is not True,
        "refs": _skill_refs(meta, body, path),
        "unreadable": False,
        "chars": len(catalog),
        "tokens": estimate_tokens(catalog),
    }


def _skill_matches(skill: dict, ref: str) -> bool:
    if ref.lower() in {skill["name"].lower(), skill["path"].parent.name.lower()}:
        return True
    return os.path.normpath(ref) == os.path.normpath(str(skill["path"].absolute()))


def classify_skills(skills: list):
    """Every readable, model-invoked skill is always loaded.

    Claude Code lists each discoverable skill's name and description at
    startup. A link from an index skill does not unload the skill it points
    at, so nothing is subtracted here. Indexes are still reported, so the
    audit can say which children to move out of the skills folder.
    """
    model = [s for s in skills if not s["unreadable"] and s["model"]]
    indexes = []
    for skill in model:
        children = sorted({
            other["name"] for other in model
            if other is not skill and any(_skill_matches(other, ref) for ref in skill["refs"])
        })
        if children:
            indexes.append({"name": skill["name"], "path": skill["shown"], "children": children})
    indexes.sort(key=lambda item: item["name"])
    return model, [], indexes


def _item_sort(item):
    return (item.get("path") or item.get("name") or "", item.get("source", ""))


def _scope_of(path: Path, root: Path) -> str:
    try:
        path.absolute().relative_to(root.absolute())
        return "project"
    except ValueError:
        return "user"


def _imports(text: str, path: Path):
    """@path imports outside code fences and inline code, resolved against the file's folder."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for match in IMPORT.finditer(line):
            ref = match.group(1).rstrip(".,;:")
            target = Path(ref).expanduser() if ref.startswith("~") else path.parent / ref
            out.append(Path(os.path.normpath(str(target))))
    return out


def instruction_profile(user_settings, flag=None):
    """Which instruction files Claude Code loads: (value, source).

    A --instruction-files flag wins, then the user settings entry, then the default.
    """
    if flag:
        return flag, "flag"
    configs = (user_settings or {}).get("pluginConfigs") or {}
    for plugin_id in AGENTS_PLUGIN_IDS:
        options = (configs.get(plugin_id) or {}).get("options") or {}
        value = options.get("instructionFiles")
        if value in INSTRUCTION_PROFILES:
            return value, f"~/.claude/settings.json ({plugin_id})"
    return INSTRUCTION_PROFILES[0], "default"


def build_reports(root: Path, instruction_files, rules, skill_paths, mcp_servers, allows=None,
                  profile=(INSTRUCTION_PROFILES[0], "default")):
    """Return (evergreen, skill_catalog, catalog) for one inventory run.

    `allows(path)` is the inventory's scope check; an @import outside it is not read.
    `profile` is (value, source) from instruction_profile().
    """
    profile_value, profile_source = profile
    allows = allows or (lambda _path: True)
    categories = {"root_instructions": [], "rules": [], "skill_catalog": []}
    excluded = []
    unreadable = []

    shown_paths = set()
    for entry in instruction_files:
        raw = Path(entry["path"])
        shown_paths.add(display_path(raw if raw.is_absolute() else root / raw, root))
    has_claude_md = bool(shown_paths & CLAUDE_ROOT_FILES)
    read_claude = profile_value != "managed-only"
    read_agents = (profile_value == "claude-md-and-agents-md"
                   or (profile_value == "claude-md-or-agents-md" and not has_claude_md))
    if profile_value == "managed-only":
        agents_reason = "managed-only"
    elif profile_value == "claude-md":
        agents_reason = "agents-md-off (claude-md)"
    else:
        agents_reason = "agents-md-not-read (a CLAUDE.md is present)"

    loaded_paths = []
    for entry in instruction_files:
        raw = Path(entry["path"])
        path = raw if raw.is_absolute() else root / raw
        scope = _scope_of(path, root)
        shown = display_path(path, root)
        if scope == "user":
            kind = "claude" if path.name == "CLAUDE.md" else "other"
        elif shown in CLAUDE_ROOT_FILES:
            kind = "claude"
        elif shown in AGENTS_ROOT_FILES:
            kind = "agents"
        elif path.name in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"):
            excluded.append({"path": shown, "reason": "nested-instruction"})
            continue
        else:
            kind = "other"
        if kind == "other":
            excluded.append({"path": shown, "reason": "not-loaded-by-claude-code", "scope": scope})
            continue
        if kind == "claude" and not read_claude:
            excluded.append({"path": shown, "reason": "managed-only", "scope": scope})
            continue
        if kind == "agents" and not read_agents:
            excluded.append({"path": shown, "reason": agents_reason, "scope": scope})
            continue
        loaded_paths.append((path, None, 0))

    seen = set()
    while loaded_paths:
        path, imported_by, depth = loaded_paths.pop(0)
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        shown = display_path(path, root)
        scope = _scope_of(path, root)
        text = read_text(path)
        if text is None:
            unreadable.append(shown)
            excluded.append({"path": shown, "reason": "unreadable", "scope": scope})
            continue
        item = {"path": shown, "scope": scope, "chars": len(text), "tokens": estimate_tokens(text)}
        if imported_by:
            item["imported_by"] = imported_by
        categories["root_instructions"].append(item)
        if depth >= MAX_IMPORT_DEPTH:
            continue
        for target in _imports(text, path):
            if target.is_file() and allows(target):
                loaded_paths.append((target, shown, depth + 1))

    for entry in rules:
        path = Path(entry["path"])
        shown = display_path(path, root)
        scope = _scope_of(path, root)
        if profile_value == "managed-only":
            excluded.append({"path": shown, "reason": "managed-only", "scope": scope})
            continue
        text = read_text(path)
        if text is None:
            unreadable.append(shown)
            excluded.append({"path": shown, "reason": "unreadable", "scope": scope})
            continue
        meta, _body = parse_frontmatter(text)
        reason = rule_exclusion(meta)
        if reason:
            excluded.append({"path": shown, "reason": reason, "scope": scope})
            continue
        categories["rules"].append({"path": shown, "scope": scope,
                                    "chars": len(text), "tokens": estimate_tokens(text)})

    loaded = [_load_skill(Path(path), root) for path in skill_paths]
    unreadable_skills = False
    for skill in loaded:
        skill["scope"] = _scope_of(skill["path"], root)
        if skill["unreadable"]:
            unreadable_skills = True
            unreadable.append(skill["shown"])
            excluded.append({"path": skill["shown"], "name": skill["name"],
                             "reason": "unreadable", "scope": skill["scope"]})
    always, demand, indexes = classify_skills(loaded)
    always_ids = {id(skill) for skill in always}
    for skill in loaded:
        if skill["unreadable"]:
            continue
        if not skill["model"]:
            excluded.append({"path": skill["shown"], "name": skill["name"],
                             "reason": "not-model-invoked", "scope": skill["scope"]})
        elif id(skill) in always_ids:
            categories["skill_catalog"].append({
                "path": skill["shown"], "name": skill["name"], "scope": skill["scope"],
                "chars": skill["chars"], "tokens": skill["tokens"],
            })

    for key in categories:
        categories[key].sort(key=_item_sort)
    excluded.sort(key=lambda item: (item.get("path", ""), item.get("reason", "")))

    packed = {key: {"tokens": sum(i["tokens"] for i in items), "items": items}
              for key, items in categories.items()}
    packed["mcp_servers"] = {
        "tokens": None,
        "status": "not-measured",
        "servers": len(mcp_servers),
        "reason": "tool names, descriptions and schemas come from the running server; "
                  "the config entry is not what the model sees",
    }
    total = sum(cat["tokens"] for key, cat in packed.items() if key != "mcp_servers")

    # Unreadable files can only add tokens. A total already over budget fails anyway;
    # otherwise the budget was not fully measured, so it is inconclusive, not a pass.
    if total > EVERGREEN_TOKEN_BUDGET:
        status, over_budget, high_impact = "fail", True, total > EVERGREEN_HIGH_IMPACT
    elif unreadable:
        status, over_budget, high_impact = "inconclusive", None, None
    else:
        status, over_budget, high_impact = "pass", False, False

    evergreen = {
        "agent": "claude-code",
        "instruction_profile": {
            "value": profile_value,
            "source": profile_source,
            "agents_md_read": read_agents,
            "note": "project files are checked at the project root only; a CLAUDE.md in a "
                    "parent folder also stops AGENTS.md from loading",
        },
        "method": "ceil(chars/4)",
        "budget_tokens": EVERGREEN_TOKEN_BUDGET,
        "high_impact_tokens": EVERGREEN_HIGH_IMPACT,
        "total_tokens": total,
        "total_is_partial": bool(unreadable),
        "over_budget": over_budget,
        "high_impact": high_impact,
        "status": status,
        "unreadable": sorted(set(unreadable)),
        "categories": packed,
        "excluded": excluded,
    }

    count = len(always)
    has_index = bool(indexes)
    recommendation = None
    if count > FLAT_CATALOG_THRESHOLD:
        catalog_status = "fail"
        recommendation = (
            f"{count} always-loaded skills, above {FLAT_CATALOG_THRESHOLD}. Claude Code lists every "
            "skill in the skills folder, even one an index links to. To group them as an "
            "index/catalog skill loaded on demand, move the children out of the skills folder "
            "(for example into the index's references/ folder, read when the index is invoked); "
            "set disable-model-invocation: true on skills only run by hand."
        )
        if has_index:
            recommendation += " The indexes listed here still leave their children installed as skills."
    elif unreadable_skills:
        catalog_status = "inconclusive"
    else:
        catalog_status = "pass"

    skill_catalog = {
        "always_loaded_count": count,
        "count_is_partial": unreadable_skills,
        "on_demand_count": 0,
        "threshold": FLAT_CATALOG_THRESHOLD,
        "flat": count > 0 and not has_index,
        "has_index": has_index,
        "status": catalog_status,
        "indexes": indexes,
        "recommendation": recommendation,
    }
    return evergreen, skill_catalog, {
        "always": always,
        "on_demand": demand,
        "unreadable": unreadable_skills,
    }


def name_keys(name: str):
    raw = (name or "").strip()
    if not raw or raw == "?":
        return set()
    keys = {raw, raw.lower()}
    if ":" in raw:
        tail = raw.rsplit(":", 1)[-1].strip()
        if tail:
            keys.update({tail, tail.lower()})
    return keys


def skill_name_from_input(inp) -> str:
    if not isinstance(inp, dict):
        return "?"
    for key in ("skill", "name", "skill_name"):
        value = inp.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    command = inp.get("command")
    if isinstance(command, str):
        command = command.strip()
        if command.startswith("/"):
            token = command[1:].split()[0] if command[1:].split() else ""
            if token:
                return token
    return "?"


def _matches_catalog(raw: str, skill_name: str) -> bool:
    return bool(name_keys(raw) & name_keys(skill_name))


def invocation_report(session_count: int, calls: list, catalog: dict, skipped_reason=None):
    """calls are {name, session}. catalog is the third value from build_reports."""
    base = {
        "status": "ran",
        "reason": None,
        "sessions": session_count,
        "total": len(calls),
        "measured_from": "usable sessions; Skill tool calls and /name slash commands",
        "rate_threshold": INVOCATION_RATE_THRESHOLD,
        "min_sessions_for_remove": MIN_SESSIONS_FOR_REMOVE,
        "by_skill": [],
        "rare": [],
        "cluster_recommendation": None,
    }
    if skipped_reason:
        base["status"] = "inconclusive"
        base["reason"] = skipped_reason
        base["total"] = 0
        return base
    if catalog.get("unreadable"):
        # Rates are still computed for the skills that could be read.
        base["reason"] = "some skill files could not be read; their invocations are listed by raw name"
    base["user_skills_not_judged"] = []

    always_names = []
    user_scope = set()
    seen = set()
    for skill in catalog.get("always") or []:
        if skill["name"] not in seen:
            always_names.append(skill["name"])
            seen.add(skill["name"])
            if skill.get("scope") == "user":
                user_scope.add(skill["name"])
    demand_names = []
    seen_demand = set()
    for skill in catalog.get("on_demand") or []:
        if skill["name"] not in seen_demand:
            demand_names.append(skill["name"])
            seen_demand.add(skill["name"])

    buckets = {
        name: {"name": name, "invocations": 0, "sessions": set(), "always_loaded": True}
        for name in always_names
    }

    def add(name, session, always_loaded):
        bucket = buckets.get(name)
        if bucket is None:
            bucket = {"name": name, "invocations": 0, "sessions": set(), "always_loaded": always_loaded}
            buckets[name] = bucket
        bucket["invocations"] += 1
        bucket["sessions"].add(session)
        if always_loaded:
            bucket["always_loaded"] = True

    for call in calls:
        raw = call.get("name") or "?"
        session = call.get("session", "")
        matched = [name for name in always_names if _matches_catalog(raw, name)]
        if matched:
            add(matched[0], session, True)
            continue
        matched = [name for name in demand_names if _matches_catalog(raw, name)]
        if matched:
            add(matched[0], session, False)
            continue
        if call.get("via") == "slash":
            continue  # built-in commands such as /clear are not skills
        add(raw, session, False)

    by_skill = []
    rare = []
    for name in sorted(buckets):
        bucket = buckets[name]
        hit = len(bucket["sessions"])
        rate = round(hit / session_count, 6) if session_count else 0.0
        row = {
            "name": name,
            "invocations": bucket["invocations"],
            "sessions": hit,
            "session_rate": rate,
            "always_loaded": bucket["always_loaded"],
            "scope": "user" if name in user_scope else "project",
        }
        by_skill.append(row)
        under = session_count > 0 and hit * 100 < session_count
        rare_here = bucket["always_loaded"] and (bucket["invocations"] == 0 or under)
        if rare_here and name in user_scope:
            # A user-level skill loads in every project, but only this project's sessions
            # were mined, so a low rate here says nothing about its use elsewhere.
            base["user_skills_not_judged"].append(name)
            continue
        if rare_here:
            if bucket["invocations"] == 0:
                reason = f"0 invocations across {session_count} mined sessions"
            else:
                pct = hit / session_count * 100
                reason = (
                    f"invoked in {hit} of {session_count} sessions ({pct:.2f}%), under 1%"
                )
            action = "remove-tool" if session_count >= MIN_SESSIONS_FOR_REMOVE else "trial-remove"
            rare.append({
                "name": name,
                "invocations": bucket["invocations"],
                "sessions": hit,
                "session_rate": rate,
                "always_loaded": True,
                "action": action,
                "reason": reason,
            })
    base["by_skill"] = by_skill
    base["rare"] = rare
    if len(rare) >= RARE_CLUSTER_MIN:
        names = ", ".join(item["name"] for item in rare)
        base["cluster_recommendation"] = (
            f"Collapse {names} into one index/catalog skill loaded on demand: keep the index in the "
            "skills folder and move these out of it, so only the index is listed. "
            "These always-loaded skills were invoked in under 1% of mined sessions or never invoked."
        )
    return base


def catalog_for(root: Path, skill_paths):
    """Skill catalog only, for the session miner. skill_paths come from inventory.find_files."""
    return build_reports(root, [], [], skill_paths, [])
