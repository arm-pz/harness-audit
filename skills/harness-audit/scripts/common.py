"""Shared measurements for the harness-audit scripts. Standard library only.

Evergreen tokens are ceil(chars/4) over context that is loaded on every
turn: the root instruction file, always-applied rules, always-loaded skill
names and descriptions, and MCP server entries. Skill bodies are not
evergreen. A skill listed by an always-loaded index (frontmatter `skills`,
`children` or `catalog`, or a markdown link to its SKILL.md) is on demand.

Thresholds follow Perplexity's 17 Dec 2026 harness notes ("The emerging
computer architecture of intelligence"): the rebuilt catalog median is 15
skills, skills invoked in under 1% of sessions were collapsed into one
catalog, and five-figure always-loaded skill payloads went unused. 8,000
tokens is the project-scale budget (root map, rules, skill catalog, MCP).
Over 16,000 is high impact.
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
CHILD_KEYS = ("skills", "children", "catalog")
SKILL_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+SKILL\.md)[^)]*\)")
KEY_LINE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
LIST_ITEM = re.compile(r"^\s+-\s+(.*)$")


def estimate_tokens(text: str) -> int:
    """ceil(chars/4). Empty text is 0."""
    if not text:
        return 0
    return (len(text) + 3) // 4


def mcp_entry_text(name: str, spec: dict) -> str:
    """Text of an MCP entry that sits in the prompt. Env values are omitted."""
    parts = [str(name)]
    spec = spec or {}
    for key in ("command", "url", "type"):
        value = spec.get(key)
        if value:
            parts.append(str(value))
    for arg in spec.get("args") or []:
        parts.append(str(arg))
    return " ".join(parts)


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


def iter_skill_files(claude_dir: Path):
    folder = claude_dir / "skills"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob("SKILL.md") if not p.is_dir())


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


def skill_catalog_text(name: str, description: str) -> str:
    if description:
        return f"{name}\n{description}"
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
    catalog = skill_catalog_text(name, description)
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
    """Split model-invoked skills into always-loaded vs on-demand.

    A cycle with no always-loaded entry point stays always-loaded, so a
    mutual reference cannot hide both descriptions. References from a
    skill that the model does not see do not hide anyone.
    """
    readable = [s for s in skills if not s["unreadable"]]
    model = [s for s in readable if s["model"]]
    by_id = {id(s): s for s in model}
    children = {id(s): [] for s in model}
    referenced = {id(s): False for s in model}
    for skill in model:
        seen = set()
        for ref in skill["refs"]:
            for other in model:
                if other is skill or id(other) in seen:
                    continue
                if _skill_matches(other, ref):
                    seen.add(id(other))
                    children[id(skill)].append(other)
                    referenced[id(other)] = True
    roots = [s for s in model if not referenced[id(s)]]
    on_demand = set()
    if roots:
        stack = []
        for root_skill in roots:
            stack.extend(children[id(root_skill)])
        seen = set()
        while stack:
            node = stack.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            on_demand.add(id(node))
            stack.extend(children[id(node)])
    always = [s for s in model if id(s) not in on_demand]
    demand = [by_id[i] for i in on_demand]
    indexes = []
    for skill in always:
        child_names = sorted({child["name"] for child in children[id(skill)]})
        if child_names:
            indexes.append({
                "name": skill["name"],
                "path": skill["shown"],
                "children": child_names,
            })
    indexes.sort(key=lambda item: item["name"])
    return always, demand, indexes


def _item_sort(item):
    return (item.get("path") or item.get("name") or "", item.get("source", ""))


def build_reports(root: Path, instruction_files, rules, skill_paths, mcp_servers):
    """Return (evergreen, skill_catalog) for one inventory run."""
    categories = {
        "root_instructions": [],
        "rules": [],
        "skill_catalog": [],
        "mcp_servers": [],
    }
    excluded = []
    unreadable_context = False
    unreadable_skills = False

    for entry in instruction_files:
        raw = Path(entry["path"])
        path = raw if raw.is_absolute() else root / raw
        shown = raw.as_posix() if not raw.is_absolute() else display_path(path, root)
        under = False
        try:
            rel = path.absolute().relative_to(root.absolute())
            under = True
            at_root = len(rel.parts) == 1
            shown = rel.as_posix()
        except ValueError:
            at_root = False
        if under and not at_root:
            excluded.append({"path": shown, "reason": "nested-instruction"})
            continue
        text = read_text(path)
        if text is None:
            unreadable_context = True
            excluded.append({"path": shown, "reason": "unreadable", "scope": "project" if under else "user"})
            continue
        categories["root_instructions"].append({
            "path": shown,
            "scope": "project" if under else "user",
            "chars": len(text),
            "tokens": estimate_tokens(text),
        })

    for entry in rules:
        path = Path(entry["path"])
        shown = display_path(path, root)
        try:
            path.absolute().relative_to(root.absolute())
            scope = "project"
        except ValueError:
            scope = "user"
        text = read_text(path)
        if text is None:
            unreadable_context = True
            excluded.append({"path": shown, "reason": "unreadable", "scope": scope})
            continue
        meta, _body = parse_frontmatter(text)
        reason = rule_exclusion(meta)
        if reason:
            excluded.append({"path": shown, "reason": reason, "scope": scope})
            continue
        categories["rules"].append({
            "path": shown,
            "scope": scope,
            "chars": len(text),
            "tokens": estimate_tokens(text),
        })

    loaded = [_load_skill(Path(path), root) for path in skill_paths]
    for skill in loaded:
        scope = "user"
        try:
            skill["path"].absolute().relative_to(root.absolute())
            scope = "project"
        except ValueError:
            scope = "user"
        skill["scope"] = scope
        if skill["unreadable"]:
            unreadable_context = True
            unreadable_skills = True
            excluded.append({"path": skill["shown"], "name": skill["name"], "reason": "unreadable", "scope": scope})
    always, demand, indexes = classify_skills(loaded)
    always_ids = {id(skill) for skill in always}
    demand_ids = {id(skill) for skill in demand}
    for skill in loaded:
        if skill["unreadable"]:
            continue
        if not skill["model"]:
            excluded.append({
                "path": skill["shown"], "name": skill["name"],
                "reason": "not-model-invoked", "scope": skill["scope"],
            })
            continue
        if id(skill) in demand_ids:
            excluded.append({
                "path": skill["shown"], "name": skill["name"],
                "reason": "on-demand-skill", "scope": skill["scope"],
            })
            continue
        if id(skill) in always_ids:
            categories["skill_catalog"].append({
                "path": skill["shown"],
                "name": skill["name"],
                "scope": skill["scope"],
                "chars": skill["chars"],
                "tokens": skill["tokens"],
            })

    for server in mcp_servers:
        categories["mcp_servers"].append({
            "name": server.get("name", ""),
            "source": server.get("source", ""),
            "chars": server.get("chars", 0),
            "tokens": server.get("tokens", 0),
        })

    for key in categories:
        categories[key].sort(key=_item_sort)
    excluded.sort(key=lambda item: (item.get("path", ""), item.get("reason", "")))

    def pack(items):
        return {"tokens": sum(item["tokens"] for item in items), "items": items}

    packed = {key: pack(items) for key, items in categories.items()}
    total = sum(cat["tokens"] for cat in packed.values())
    if unreadable_context:
        status = "skipped"
        over_budget = None
        high_impact = None
    elif total > EVERGREEN_TOKEN_BUDGET:
        status = "fail"
        over_budget = True
        high_impact = total > EVERGREEN_HIGH_IMPACT
    else:
        status = "pass"
        over_budget = False
        high_impact = False

    evergreen = {
        "method": "ceil(chars/4)",
        "budget_tokens": EVERGREEN_TOKEN_BUDGET,
        "high_impact_tokens": EVERGREEN_HIGH_IMPACT,
        "total_tokens": total,
        "over_budget": over_budget,
        "high_impact": high_impact,
        "status": status,
        "categories": packed,
        "excluded": excluded,
    }

    count = len(always)
    has_index = bool(indexes)
    if unreadable_skills:
        catalog_status = "skipped"
        recommendation = None
    elif count > FLAT_CATALOG_THRESHOLD:
        catalog_status = "fail"
        if has_index:
            recommendation = (
                f"{count} skills are still always loaded, above {FLAT_CATALOG_THRESHOLD}. "
                "Move more under index/catalog skills so child descriptions load on demand."
            )
        else:
            recommendation = (
                f"Flat catalog of {count} always-loaded skills exceeds {FLAT_CATALOG_THRESHOLD}. "
                "Group them under index/catalog skills that point at child skills loaded on demand "
                "so only the index name and description stay evergreen."
            )
    else:
        catalog_status = "pass"
        recommendation = None

    skill_catalog = {
        "always_loaded_count": count,
        "on_demand_count": len(demand),
        "threshold": FLAT_CATALOG_THRESHOLD,
        "flat": count > 0 and not has_index and not unreadable_skills,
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
        "rate_threshold": INVOCATION_RATE_THRESHOLD,
        "min_sessions_for_remove": MIN_SESSIONS_FOR_REMOVE,
        "by_skill": [],
        "rare": [],
        "cluster_recommendation": None,
    }
    if skipped_reason:
        base["status"] = "skipped"
        base["reason"] = skipped_reason
        base["total"] = 0
        return base
    if catalog.get("unreadable"):
        base["status"] = "skipped"
        base["reason"] = "skill catalog could not be read; skill-invocation check did not run"
        base["by_skill"] = []
        base["rare"] = []
        return base

    always_names = []
    seen = set()
    for skill in catalog.get("always") or []:
        if skill["name"] not in seen:
            always_names.append(skill["name"])
            seen.add(skill["name"])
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
        }
        by_skill.append(row)
        under = session_count > 0 and hit * 100 < session_count
        if bucket["always_loaded"] and (bucket["invocations"] == 0 or under):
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
            f"Collapse {names} into one index/catalog skill loaded on demand. "
            "These always-loaded skills were invoked in under 1% of mined sessions or never invoked."
        )
    return base


def catalog_for(root: Path, include_user: bool):
    """Skill catalog only, for the session miner."""
    paths = list(iter_skill_files(root / ".claude"))
    if include_user:
        paths.extend(iter_skill_files(Path.home() / ".claude"))
    evergreen, skill_catalog, catalog = build_reports(root, [], [], paths, [])
    return evergreen, skill_catalog, catalog
