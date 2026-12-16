#!/usr/bin/env python3
"""Write the pipeline table in work/README.md from the open work items.

Usage: python3 .bc-agent/scripts/work_index.py [--check [--verbose] [--no-history] | --place | --json [--no-history] | --ideas-reminder] [work-dir]

--json prints the work data of every item (all lifecycle folders) as one JSON object
and writes nothing; the bc-setup-project skill's work-data.md lists its fields.
--json --no-history reads only the working tree and makes no Git calls; --check --no-history
does the same and reports the closeout evidence check (which needs history) as skipped.
--place applies --check's missing and wrong-tier item placements to work/order.md
without reordering other entries. It reports each placement and refuses to write
if the order has an error it cannot fix. With no order file it reports a no-op.
After placement, run without flags to regenerate work/README.md before --check.
--ideas-reminder prints a due reminder at most once a week and never affects --check.

Shelved items are open dependencies, listed separately and never ranked or placed.
Every open item needs `Blocked by:` with full item names (`012-search-ranking`,
comma-separated) or `nothing`. A `Stage:` line is optional; an unknown stage
is an error. `Kind:`, `Needs owner:` and `Changes UI:` are optional free text.
Readiness comes from `1-ready/`; `1-drafts/` is not ready. An item in `1-ready/`
cannot be `Kind: map` or have `Waiting on owner:` or `Replanning:`. Remove
any retired `Ready for agent:` line from new-layout open items. Legacy
`1-planned/` is still read with header-based readiness and a migration warning.
For a loose archived item, `--check` suggests the closing month from Git when available.
Unknown names, dropped blockers, self-blocks and cycles among open items
are errors. A blocker in `3-done/` is satisfied.

The optional work/order.md is the owner's ranking of unshelved open items, top first, as
a numbered list (`1. 012-search-ranking`, ASCII digits); other lines are ignored.
Lines end at \r\n, \r or \n; whitespace in a line is space or tab only.
Names in 3-done/ or 4-dropped/ (or their month folders) are skipped unless an
open item has the same name; an unknown or repeated name is an error.
Without the file there is no owner order; the four tiers below still apply.
Unlisted blockers do not inherit a listed item’s rank; dashboard-written orders list every unshelved open item, so this
only affects hand-written partial lists.

The table is a topological order of the open items with shelved rows omitted: an item never precedes an
open item it is transitively blocked by. Among the items available at each
point it picks by four hard tiers: active items, then items that an active item is (transitively)
blocked by, then ready items without an open draft-tier transitive blocker,
then drafts and ready items waiting on drafts. Within each tier it picks owner order (listed before
unlisted), then soft placement order (`Replanning:` first in the draft tier, then
the `Kind order:` ladder from `.bc-agent/AGENTS.md`, default: security, bug,
build, tests, architecture, performance, *, docs, chore, polish; legacy
`Top kinds:` falls back to a two-band ladder; `none` disables kind stacking),
then ready before waiting, more open items transitively unblocked first, then
the stage order from the `Stages:` line in `.bc-agent/AGENTS.md` (default: now,
next, later, unscheduled; an item without a `Stage:` line sorts after every
stage), then the item number and name. A valid owner order is a fixed point: ranking by it
reproduces it. `--check` does not write the table and exits 1 while it is out of
date, and, when work/order.md exists, while it leaves out an open item, lists
an item on the wrong side of the ready/draft tier boundary, or lists an
item above an item it is Blocked by. A dashboard that writes order.md lists
every open item, keeps ready-tier items above draft-tier items, and never puts one
above its blocker, so any fault comes from an agent.

Where --check says to add a missing item or move an out-of-tier item: within
its target tier, it scans from the top past items of equal or higher placement
key (`Replanning:` in the draft tier, then `Kind order:`, then `Stages:`), stops
before the first lower-ranked item, and clamps below every open blocker and
above the first item that waits on it; ties go oldest first.

`--check` also warns, on stderr and without changing the exit code, about each
item in 1-ready/ (or legacy 1-planned/) that has no `Planned:` line: it has not been through
bc-plan-to-pipeline, so it must be planned before it moves to 2-active/. It also warns
about a malformed `Held by: <tool> <session> since <YYYY-MM-DD HH:MM> <UTC or +HH:MM>`
line, and about any `Held by:` line in a done or dropped item. A `Built by:` or
`Reviewed by:` line in an open item without one model in the form
`[<harness> · ]<model>[:<effort>]` is an error (closed items are history and are not checked). A ready item with no `Dependencies:` line is an error when its `Planned:`
date is on or after DEPENDENCIES_REQUIRED_FROM (the date this check shipped), and
a warning otherwise. When one kind of warning applies to more than three items, `--check`
prints one line for that kind instead: the count, what is wrong, the item names and the fix
once. `--verbose` prints every warning on its own line. Errors are never collapsed: they
print one per line, after the warnings, so they end the output.
Python 3.9 or later, standard library only. The optional work-index.toml
configuration for closeout and question checks requires Python 3.11 or later.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import NamedTuple

OPEN_FOLDERS = ("1-planned", "1-shelved", "1-drafts", "1-ready", "2-active")
READY_LINE = re.compile(r"^Ready for agent:[^\n]*$", re.M | re.I)
LEGACY_READY = re.compile(r"^Ready for agent:[ \t]*yes[ \t]*$", re.M | re.I)
DEFAULT_STAGES = ("now", "next", "later", "unscheduled")
DEFAULT_KIND_ORDER = ("security", "bug", "build", "tests", "architecture", "performance", "*", "docs", "chore", "polish")
DEFAULT_TOP_KINDS = ("security", "bug", "build", "architecture")
DEPENDENCIES_REQUIRED_FROM = "2026-11-28"
START = "<!-- work-index:start -->"
END = "<!-- work-index:end -->"
COMMAND = "python3 .bc-agent/scripts/work_index.py"
ITEM_PREFIX = r"[0-9]{3,}-"
ITEM_NAME = re.compile(rf"^{ITEM_PREFIX}")
ORDER_LINE = re.compile(rf"^[ \t]*(?P<number>[0-9]+)\.[ \t]+(?P<name>{ITEM_PREFIX}[^ \t]+)[ \t]*$")
MONTH = re.compile(r"^\d{4}-\d{2}$")
# Closure validation follows bc-wiki-maintain; the scaffolded checker runs standalone.
MONTH_FOLDER_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
INLINE_CODE_RE = re.compile(r"(`+)([^`\n]*?)\1")
FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
LINK = re.compile(r"!?\[([^\]]+)\]\((?:[^()]|\([^()]*\))*\)")
ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|vs|etc|Mr|Mrs|Ms|Dr)\.$", re.I)
WHY_LIMIT = 160
JSON_FORMAT_VERSION = 2
IDEAS_REVIEW_DAYS = 30
IDEAS_REVIEW_MAX_DAYS = 90
IDEAS_REMINDER_DAYS = 7
IDEAS_REMINDER_RECORD = ".ideas-review-reminder"
HEADER_LINES = {"why": "Why", "done_when": "Done when", "stage": "Stage", "blocked_by": "Blocked by",
                "kind": "Kind", "needs_owner": "Needs owner", "changes_ui": "Changes UI",
                "source": "Source", "planned": "Planned", "ready_for_agent": "Ready for agent",
                "waiting_on_owner": "Waiting on owner", "replanning": "Replanning", "rounds": "Rounds",
                "held_by": "Held by", "built_by": "Built by", "planned_by": "Planned by",
                "reviewed_by": "Reviewed by"}
REPLANNING = re.compile(r"^(\S.*?)[ \t]+—[ \t]+decides:[ \t]*(owner|agent)$")
ROUNDS = re.compile(r"^(\d+) blocking reviews?(?:, (\d+) replans?)?"
                    r"(?:\s*\.)?(?:\s*(?:\([^)]*\)|\[[^\]]*\])\.?)?$")
HELD_BY = re.compile(r"^(\S+) (\S+) since (\d{4}-\d{2}-\d{2} \d{2}:\d{2} (?:UTC|[+-]\d{2}:\d{2}))$")
AGENT_TOKEN = r"[^\s,:·()\[\]{}<>]+"
AGENT_ATTRIBUTION = re.compile(rf"(?:{AGENT_TOKEN} · )?{AGENT_TOKEN}(?::{AGENT_TOKEN})?")
STEP = re.compile(r"^- \[([ xX])\] ?(.*)$")
REVIEW = re.compile(r"^(approved|changes requested) by (\S.*?)(?: at ([0-9a-f]{7,40})\.\.([0-9a-f]{7,40}))? (\d{4}-\d{2}-\d{2})$")
GATE = re.compile(r"^(pass|fail) (\S.*?) at ([0-9a-f]{7,40})(?: \(tree ([0-9a-f]{7,40})\))? (\d{4}-\d{2}-\d{2})$")
BASE = re.compile(r"^([0-9a-f]{7,40})$")
SPENT = re.compile(r"^(.+?) active, (.+?) tokens, (.+?) \(estimated; (.+)\)$")
SPENT_FORM = "Spent: <active time> active, <tokens> tokens, <cost> (estimated; <sources>)"
STEP_RECORDS = {"review": ("Review", REVIEW, ("result", "reviewer", "base", "commit", "date"),
                           "Review: <approved | changes requested> by <reviewer> at <base>..<commit> <YYYY-MM-DD>"),
                "gate": ("Gate", GATE, ("result", "command", "commit", "tree", "date"),
                         "Gate: <pass | fail> <command> at <commit> [(tree <tree>)] <YYYY-MM-DD>"),
                "base": ("Base", BASE, ("commit",), "Base: <commit>")}
WORK_INDEX_CONFIG = ".bc-agent/work-index.toml"
CLOSEOUT_CACHE = "work-index-closeout-cache"


class WorkIndexError(Exception):
    pass


class StageError(WorkIndexError):
    pass


class Finding(NamedTuple):
    """A `--check` warning. `kind` is (what is wrong for a group of items, the fix once); findings
    of one kind collapse to one line when there are more than three. `item` is the name
    a collapsed line lists, and `path` is relative to work/ when the finding names an item."""
    kind: tuple[str, str]
    item: str
    path: str | None
    message: str


def item_name(rel: str) -> str:
    path = Path(rel)
    return path.parent.name if path.name == "plan.md" else path.stem


def print_warnings(findings: list[Finding], verbose: bool) -> None:
    counts = Counter(finding.kind for finding in findings)
    collapsed = set()
    for finding in findings:
        if verbose or counts[finding.kind] <= 3:
            location = f"{finding.path} " if finding.path else ""
            print(f"work-index: warning: {location}{finding.message}", file=sys.stderr)
        elif finding.kind not in collapsed:
            collapsed.add(finding.kind)
            names = [other.item for other in findings if other.kind == finding.kind]
            what, fix = finding.kind
            print(f"work-index: warning: {len(names)} {what} ({', '.join(names)}); {fix}", file=sys.stderr)


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def read_stages(project: Path) -> tuple[str, ...]:
    agents = project / ".bc-agent" / "AGENTS.md"
    if agents.is_file():
        match = re.search(r"^Stages:[ \t]*(.+)$", read_text(agents), re.M)
        if match:
            stages = tuple(s.strip() for s in match.group(1).split(",") if s.strip())
            if stages:
                return stages
    return DEFAULT_STAGES


def parse_kind_order(tokens: tuple[str, ...]) -> tuple[frozenset[str], ...]:
    """Turn a Kind order token sequence (with optional `*` wildcard, or `none`) into ordered kind bands."""
    if not tokens or tokens == ("none",):
        return ()
    bands = [frozenset((t,)) for t in tokens]
    if frozenset(("*",)) not in bands:
        bands.append(frozenset(("*",)))
    return tuple(bands)


DEFAULT_KIND_BANDS = parse_kind_order(DEFAULT_KIND_ORDER)


def read_kind_order(project: Path) -> tuple[frozenset[str], ...]:
    """Read `Kind order:` from `.bc-agent/AGENTS.md` (falling back to legacy `Top kinds:`, then DEFAULT_KIND_ORDER)."""
    agents = project / ".bc-agent" / "AGENTS.md"
    if agents.is_file():
        text = read_text(agents)
        match = re.search(r"^Kind order:[ \t]*(.+)$", text, re.M)
        if match:
            tokens = tuple(k.strip().lower() for k in match.group(1).split(",") if k.strip())
            return parse_kind_order(tokens)
        top_match = re.search(r"^Top kinds:[ \t]*(.+)$", text, re.M)
        if top_match:
            kinds = tuple(k.strip().lower() for k in top_match.group(1).split(",") if k.strip())
            return () if not kinds or kinds == ("none",) else (frozenset(kinds), frozenset(("*",)))
    return DEFAULT_KIND_BANDS


def read_top_kinds(project: Path) -> tuple[str, ...]:
    agents = project / ".bc-agent" / "AGENTS.md"
    if agents.is_file():
        match = re.search(r"^Top kinds:[ \t]*(.+)$", read_text(agents), re.M)
        if match:
            kinds = tuple(k.strip().lower() for k in match.group(1).split(",") if k.strip())
            return () if kinds == ("none",) else kinds
    return DEFAULT_TOP_KINDS


def kind_rank(kind: str | None, kind_bands: tuple[frozenset[str], ...]) -> int:
    if not kind_bands:
        return 0
    wildcard = len(kind_bands)
    for idx, band in enumerate(kind_bands):
        if kind is not None and kind in band:
            return idx
        if "*" in band and wildcard == len(kind_bands):
            wildcard = idx
    return wildcard


def placement_key(item: dict, tier: int, stages: tuple[str, ...], kind_bands: tuple[frozenset[str], ...]) -> tuple[int, int, int]:
    replan_rank = 0 if (tier == 3 and item["replanning"]) else 1
    k_rank = kind_rank(item["kind"], kind_bands)
    s_rank = stages.index(item["stage"]) if item["stage"] in stages else len(stages)
    return (replan_rank, k_rank, s_rank)


def item_sort_key(name: str) -> tuple[int, str]:
    return int(name.split("-", 1)[0]), name


def entries(work: Path, folder: str) -> list[str]:
    path = work / folder
    if not path.is_dir():
        return []
    return sorted((entry.name for entry in path.iterdir() if is_item(entry)
                   and not (folder in ("3-done", "4-dropped") and is_month_folder(entry))), key=item_sort_key)


def is_item(entry: Path) -> bool:
    return bool(ITEM_NAME.match(entry.name)) and (entry.is_dir() or (entry.is_file() and entry.suffix == ".md"))


def is_month_folder(entry: Path) -> bool:
    return entry.is_dir() and bool(MONTH.fullmatch(entry.name))


def first_sentence(why: str) -> str:
    why = LINK.sub(r"\1", why)
    in_code = False
    for i, char in enumerate(why):
        if char == "`":
            in_code = not in_code
        if char != "." or in_code or (i + 1 < len(why) and not why[i + 1].isspace()):
            continue
        if ABBREVIATION.search(why[: i + 1]):
            continue
        why = why[: i + 1]
        break
    if len(why) > WHY_LIMIT:
        why = why[: WHY_LIMIT - 1].rstrip() + "…"
    return why.replace("|", "\\|")


def folder_label(folder: str) -> str:
    return "draft" if folder == "1-drafts" else folder.split("/")[0][2:]


def uses_new_layout(work: Path) -> bool:
    return (work / "1-drafts").is_dir() or (work / "1-ready").is_dir()


def uses_legacy_readiness(work: Path, folder: str) -> bool:
    return folder == "1-planned" or (folder == "2-active" and not uses_new_layout(work))


def open_item_locations(work: Path):
    seen = {}
    for folder in OPEN_FOLDERS:
        for name in entries(work, folder):
            slug = name.removesuffix(".md")
            if slug in seen:
                raise WorkIndexError(f"{slug}: duplicate open item in {seen[slug]} and {folder}")
            seen[slug] = folder
            yield folder, name


def split_item_header(text: str) -> tuple[str, str]:
    section_start = re.search(r"^## ", text, re.M)
    end = section_start.start() if section_start else len(text)
    return text[:end], text[end:]


def blocker_names(blocked: str | None) -> list[str]:
    return [] if not blocked or blocked == "nothing" else [b.strip() for b in blocked.split(",") if b.strip()]


def read_item(work: Path, folder: str, name: str, stages: tuple[str, ...]) -> dict:
    rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
    if not (work / rel).is_file():
        raise WorkIndexError(f"{rel}: missing")
    text = read_text(work / rel)
    stage_match = re.search(r"^Stage: (.+)$", text, re.M)
    stage = stage_match.group(1).strip() if stage_match else None
    if stage is not None and stage not in stages:
        raise StageError(f"{rel}: unknown Stage line (one of: {', '.join(stages)})")
    kind_match = re.search(r"^Kind:[ \t]*(.+)$", text, re.M)
    kind = kind_match.group(1).strip().lower() if kind_match else None
    why_match = re.search(r"^Why: (.+)$", text, re.M)
    why = first_sentence(why_match.group(1) if why_match else "")
    checks = [match[1] for line in (section(text, "Steps") or "").split("\n") if (match := STEP.match(line))]
    total, done = len(checks), sum(check != " " for check in checks)
    blocked_match = re.search(r"^Blocked by:[ \t]*(.*)$", text, re.M)
    if not blocked_match or not blocked_match.group(1).strip():
        raise StageError(f"{rel}: missing Blocked by line (item names such as 012-search-ranking, or nothing)")
    blocked = blocked_match.group(1).strip()
    legacy = uses_legacy_readiness(work, folder)
    marker_line = READY_LINE.search(text)
    ready = folder == "1-ready" or (legacy and LEGACY_READY.search(text) is not None)
    waiting_line = re.search(r"^Waiting on owner:[^\n]*$", text, re.M)
    replanning_line = re.search(r"^Replanning:[^\n]*$", text, re.M)
    waiting = bool(waiting_line and waiting_line.group().partition(":")[2].strip())
    replanning = bool(replanning_line and replanning_line.group().partition(":")[2].strip())
    if marker_line and not legacy:
        raise StageError(f"{rel}: Ready for agent: is retired; remove the line")
    if folder == "1-ready" and (waiting_line or replanning_line or kind == "map"):
        reason = "Waiting on owner:" if waiting_line else "Replanning:" if replanning_line else "Kind: map"
        raise StageError(f"{rel}: {reason} is not allowed in 1-ready/; move the item to 1-drafts/")
    if legacy and ready and waiting:
        raise StageError(f"{rel}: has both Waiting on owner and Ready for agent: yes; "
                         "remove the ready line until the owner's answer is recorded")
    if legacy and replanning and marker_line:
        raise StageError(f"{rel}: has both Replanning and Ready for agent; "
                         "remove the ready line until bc-plan-to-pipeline has replanned the item")
    marker = ((", replanning" if replanning else "") + (", waiting on owner" if waiting else "")
              or (", ready for agent" if legacy and ready else ""))
    blockers = blocker_names(blocked)
    return {
        "blockers": blockers,
        "stage": stage, "kind": kind, "name": name.removesuffix(".md"), "path": rel, "folder": folder_label(folder),
        "status": folder_label(folder) + marker, "why": why, "steps": f"{done}/{total}" if total else "—",
        "ready": ready, "replanning": replanning, "waiting": waiting,
        "all_steps_ticked": total > 0 and done == total,
    }


def archive_folders(work: Path, top: str) -> list[str]:
    """A status folder plus its month folders."""
    folders = [top]
    if (work / top).is_dir():
        folders += [f"{top}/{m.name}" for m in (work / top).iterdir() if is_month_folder(m)]
    return folders


def without_code(value: str) -> str:
    """Mask fenced blocks and inline code while preserving line structure."""
    visible: list[str] = []
    fence_char: str | None = None
    fence_length = 0
    for line in value.splitlines(keepends=True):
        match = FENCE_RE.match(line)
        if fence_char is not None:
            if match and match.group(1)[0] == fence_char and len(match.group(1)) >= fence_length:
                fence_char = None
                fence_length = 0
            visible.append("\n" if line.endswith("\n") else "")
            continue
        if match:
            fence_char = match.group(1)[0]
            fence_length = len(match.group(1))
            visible.append("\n" if line.endswith("\n") else "")
            continue
        visible.append(INLINE_CODE_RE.sub(lambda match: "".join("\n" if char == "\n" else " " for char in match.group(0)), line))
    return "".join(visible)


def outcome_filled(content: str) -> bool:
    """True when `## Outcome` has text other than comments or the template's `<...>` placeholder."""
    match = re.search(r"^## Outcome[ \t]*$", content, re.M)
    if not match:
        return False
    section = re.split(r"^#{1,2} ", content[match.end():], maxsplit=1, flags=re.M)[0]
    section = re.sub(r"<!--.*?-->", "", section, flags=re.S)
    return any(line.strip() and not re.fullmatch(r"<[^>]*>", line.strip()) for line in section.splitlines())


def closed_item_errors(work: Path, *, no_history: bool = False) -> list[str]:
    errors = []
    for status in ("3-done", "4-dropped"):
        stage = work / status
        if not stage.is_dir():
            continue
        for entry in sorted(stage.iterdir(), key=lambda p: item_sort_key(p.name) if ITEM_NAME.match(p.name) else (-1, p.name)):
            if entry.name.startswith("."):
                continue
            if is_item(entry) and not is_month_folder(entry):
                candidates = [entry]
            elif entry.is_dir():
                candidates = [entry / name for name in entries(work, f"{status}/{entry.name}")]
            else:
                continue
            for item in candidates:
                if item.is_dir():
                    body = item / "plan.md"
                elif item.is_file() and item.suffix == ".md":
                    body = item
                else:
                    continue
                path = body.relative_to(work).as_posix()
                if item.parent == stage:
                    month = (None if no_history else closed_item_month(body, status)) or "YYYY-MM"
                    errors.append(f"{path}: finished item not filed in a month folder "
                                  f"(move it to {status}/{month}/)")
                elif not MONTH_FOLDER_RE.fullmatch(item.parent.name):
                    errors.append(f"{path}: git mv {item.relative_to(work).as_posix()} into "
                                  f"{status}/YYYY-MM/ using the item's closing month (01–12)")
                if not body.is_file() or not outcome_filled(without_code(read_text(body))):
                    errors.append(f"{path}: write what happened, or why it was dropped, under ## Outcome")
    return errors


def duplicate_item_number_errors(work: Path) -> list[str]:
    seen: dict[int, str] = {}
    errors = []
    folders = [*OPEN_FOLDERS, *archive_folders(work, "3-done"), *archive_folders(work, "4-dropped")]
    for folder in folders:
        for name in entries(work, folder):
            number, _ = item_sort_key(name)
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if number in seen:
                errors.append(f"duplicate item number {number:03d}: {seen[number]} and {rel}")
            else:
                seen[number] = rel
    return errors


def closed_names(work: Path) -> dict[str, str]:
    """Map each done or dropped item name to its status folder."""
    names = {}
    for folder in archive_folders(work, "3-done") + archive_folders(work, "4-dropped"):
        for name in entries(work, folder):
            names[name.removesuffix(".md")] = folder.split("/")[0]
    return names


def read_owner_order(work: Path, open_items: dict, closed: dict[str, str]) -> tuple[dict[str, int], list[str]]:
    """Rank of each open item listed in work/order.md, plus errors for unknown or repeated names."""
    path = work / "order.md"
    if not path.is_file():
        return {}, []
    return parse_owner_order(read_text(path), open_items, closed)


def parse_owner_order(text: str, open_items: dict, closed: dict[str, str]) -> tuple[dict[str, int], list[str]]:
    rank: dict[str, int] = {}
    seen: set[str] = set()
    errors = []
    for line in re.split(r"\r\n|\r|\n", text):
        match = ORDER_LINE.match(line)
        if not match:
            continue
        name = match["name"]
        if name in closed and name not in open_items:
            continue
        if name in seen:
            errors.append(f"order.md: names {name} more than once")
            continue
        seen.add(name)
        if name in open_items and open_items[name]["folder"] == "shelved":
            errors.append(f"order.md: lists shelved item {name}; reconcile its location before editing the order")
        elif name in open_items:
            rank[name] = len(rank)
        elif name not in closed:
            errors.append(f"order.md: names unknown item {name}")
    return rank, errors


def item_tiers(open_items: dict[str, dict], waits: dict[str, list[str]]) -> dict[str, int]:
    """Four tiers: active, open blockers of active, ready, then drafts and ready items waiting on drafts."""
    feeds_active: set[str] = set()
    stack = [b for n, i in open_items.items() if i["folder"] == "active" for b in waits[n]]
    while stack:
        b = stack.pop()
        if b not in feeds_active:
            feeds_active.add(b)
            stack.extend(waits[b])

    dependents: dict[str, list[str]] = {n: [] for n in open_items}
    for n, blockers in waits.items():
        for b in blockers:
            dependents[b].append(n)

    draft_tier: set[str] = {
        n for n, i in open_items.items()
        if i["folder"] != "active" and n not in feeds_active and not i["ready"]
    }
    draft_stack = list(draft_tier)
    while draft_stack:
        cur = draft_stack.pop()
        for dep in dependents[cur]:
            if dep not in draft_tier and open_items[dep]["folder"] != "active" and dep not in feeds_active:
                draft_tier.add(dep)
                draft_stack.append(dep)

    return {
        n: (0 if i["folder"] == "active" else 1 if n in feeds_active else 3 if n in draft_tier else 2)
        for n, i in open_items.items()
    }


def blocker_name_errors(items: list[dict], closed: dict[str, str]) -> list[str]:
    open_names = {i["name"] for i in items}
    errors = []
    for i in items:
        for b in i["blockers"]:
            if b == i["name"]:
                errors.append(f"{i['path']}: Blocked by names the item itself")
            elif b in open_names:
                continue
            elif b not in closed:
                errors.append(f"{i['path']}: Blocked by names unknown item {b}")
            elif closed[b] == "4-dropped":
                errors.append(f"{i['path']}: Blocked by names dropped item {b}; change the plan")
    return errors


def dependency_maps(outgoing: dict[str, list[str]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    waits = {name: [b for b in names if b in outgoing] for name, names in outgoing.items()}
    dependents: dict[str, list[str]] = {name: [] for name in outgoing}
    for name in sorted(waits, key=item_sort_key):
        for blocker in waits[name]:
            dependents[blocker].append(name)
    return waits, dependents


def reachable(edges: dict[str, list[str]], start: str) -> set[str]:
    visited = {start}
    remaining = list(edges[start])
    while remaining:
        name = remaining.pop()
        if name not in visited:
            visited.add(name)
            remaining.extend(edges[name])
    return visited - {start}


def order_items(work: Path, items: list[dict], stages: tuple[str, ...],
                kind_bands: tuple[frozenset[str], ...] = DEFAULT_KIND_BANDS) -> list[dict]:
    open_items = {i["name"]: i for i in items}
    closed = closed_names(work)
    rank, errors = read_owner_order(work, open_items, closed)
    errors += blocker_name_errors(items, closed)
    if errors:
        raise WorkIndexError("\n".join(errors))
    waits, dependents = dependency_maps({name: item["blockers"] for name, item in open_items.items()})
    cycle = find_cycle(waits)
    if cycle:
        raise WorkIndexError(f"dependency cycle: {' -> '.join(cycle)}")

    tiers = item_tiers(open_items, waits)

    def key(n: str) -> tuple:
        i = open_items[n]
        # Visit hidden prerequisites immediately so they cannot delay a listed row behind its peers.
        if i["folder"] == "shelved":
            return (-1, item_sort_key(n))
        tier = tiers[n]
        replan_rank, k_rank, s_rank = placement_key(i, tier, stages, kind_bands)
        return (tier, rank.get(n, float("inf")), replan_rank, k_rank, bool(waits[n]), -len(reachable(dependents, n)), s_rank, item_sort_key(n))

    for n, i in open_items.items():
        i["waits"] = ", ".join(f"[{b}]({open_items[b]['path']})" for b in waits[n]) or "—"
        i["unblocks"] = ", ".join(dependents[n]) or "—"
    placed: list[str] = []
    remaining = set(open_items)
    while remaining:
        available = [n for n in remaining if all(b in placed for b in waits[n])]
        best = min(available, key=key)
        placed.append(best)
        remaining.remove(best)
    return [open_items[n] for n in placed]


def find_cycle(waits: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        state[n] = 1
        stack.append(n)
        for b in waits[n]:
            if state.get(b) == 1:
                return stack[stack.index(b):] + [b]
            if b not in state:
                found = visit(b)
                if found:
                    return found
        stack.pop()
        state[n] = 2
        return None

    for n in sorted(waits, key=item_sort_key):
        if n not in state:
            found = visit(n)
            if found:
                return found
    return None


def table_order(work: Path, stages: tuple[str, ...], kind_bands: tuple[frozenset[str], ...]) -> list[dict]:
    items = []
    errors = []
    for folder, name in open_item_locations(work):
        try:
            items.append(read_item(work, folder, name, stages))
        except StageError as error:
            errors.append(str(error))
    if errors:
        open_names = {n.removesuffix(".md"): {"folder": folder_label(f)} for f, n in open_item_locations(work)}
        errors += read_owner_order(work, open_names, closed_names(work))[1]
        raise WorkIndexError("\n".join(errors))
    return order_items(work, items, stages, kind_bands)


def build_block(work: Path, stages: tuple[str, ...],
                kind_bands: tuple[frozenset[str], ...] = DEFAULT_KIND_BANDS) -> str:
    rows = table_order(work, stages, kind_bands)
    items = [i for i in rows if i["folder"] != "shelved"]
    shelf = [i for i in rows if i["folder"] == "shelved"]
    listing = [f"- [Shelved](1-shelved/): {len(shelf)}"] if shelf else []
    listing.extend(f"  - [{i['name']}]({i['path']})" for i in shelf)
    done = sum(len(entries(work, f)) for f in archive_folders(work, "3-done"))
    dropped = sum(len(entries(work, f)) for f in archive_folders(work, "4-dropped"))
    ideas_path = work / "0-ideas.md"
    if not ideas_path.is_file():
        raise WorkIndexError("0-ideas.md: missing")
    ideas, reviewed, _ = read_ideas(work)
    count = len(ideas)
    review_fact = f"last reviewed {reviewed.isoformat()}" if reviewed else "no review recorded"
    return "\n".join([
        START,
        f"<!-- Generated by `{COMMAND}`; do not edit by hand. -->",
        "",
        "| # | Item | Folder | Waits on | Unblocks | Why | Steps |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *(f"| {n} | [{i['name']}]({i['path']}) | {i['status']} | {i['waits']} | {i['unblocks']} | {i['why']} | {i['steps']} |"
          for n, i in enumerate(items, 1)),
        "",
        f"- [Ideas](0-ideas.md): {count}, {review_fact}",
        *listing,
        f"- [Done](3-done/): {done}",
        f"- [Dropped](4-dropped/): {dropped}",
        END,
    ])


def out_of_tier_items(listed: list[str], items: dict[str, dict], tiers: dict[str, int],
                      waits: dict[str, list[str]]) -> list[str]:
    """Return the items in `listed` that must move: the minimal set of Tier 2/3 items that separates ready (2) above
    the draft tier (3), plus each Tier 0/1 item listed below a draft-tier item that stays when a ready item waits on it.
    Why: that ready item has no slot both below its blocker and above the draft-tier item."""
    planned = [m for m in listed if tiers[m] in (2, 3)]
    best_key = None
    best_moved: list[str] = []
    for split in range(len(planned) + 1):
        moved = [m for m in planned[:split] if tiers[m] == 3] + [m for m in planned[split:] if tiers[m] == 2]
        demoted_signal = 0 if any(items[m]["replanning"] or items[m]["waiting"] for m in moved) else 1
        cand_key = (len(moved), demoted_signal, split)
        if best_key is None or cand_key < best_key:
            best_key = cand_key
            best_moved = moved
    blocks_ready: set[str] = set()
    stack = [b for n in items if tiers[n] == 2 for b in waits[n]]
    while stack:
        b = stack.pop()
        if b not in blocks_ready:
            blocks_ready.add(b)
            stack.extend(waits[b])
    first_kept_draft = next((i for i, m in enumerate(listed) if tiers[m] == 3 and m not in best_moved), len(listed))
    return best_moved + [m for m in listed[first_kept_draft:] if tiers[m] in (0, 1) and m in blocks_ready]


class OrderPlacement(NamedTuple):
    name: str
    anchor: str | None
    before: bool
    where: str
    diagnostic: str


def owner_order_plan(work: Path, text: str, stages: tuple[str, ...],
                     kind_bands: tuple[frozenset[str], ...]) -> tuple[list[OrderPlacement], list[str]]:
    """Compute the placements and the errors that placement cannot fix."""
    open_entries = [read_item(work, f, n, stages) for f, n in open_item_locations(work)]
    items = {i["name"]: i for i in open_entries}
    closed = closed_names(work)
    rank, errors = parse_owner_order(text, items, closed)
    if blocker_errors := blocker_name_errors(open_entries, closed):
        return [], errors + blocker_errors
    waits = {n: [b for b in i["blockers"] if b in items] for n, i in items.items()}
    cycle = find_cycle(waits)
    if cycle:
        return [], errors + [f"dependency cycle: {' -> '.join(cycle)}"]
    tiers = item_tiers(items, waits)

    def waits_on(n: str, target: str, seen: set[str]) -> bool:
        for b in waits[n]:
            if b == target or (b not in seen and (seen.add(b) or waits_on(b, target, seen))):
                return True
        return False

    listed = sorted(rank, key=rank.get)
    missing = {n for n, item in items.items() if item["folder"] != "shelved"} - set(rank)
    wrong_tier = set(out_of_tier_items(listed, items, tiers, waits))
    placed = [m for m in listed if m not in wrong_tier]
    to_place = missing | wrong_tier

    # Place items in topological order (blockers first), breaking ties by tier, placement key, then item number and name.
    ordered_to_place: list[str] = []
    remaining = set(to_place)
    while remaining:
        avail = [n for n in remaining if all(b not in remaining for b in waits[n])]
        pool = avail or list(remaining)
        nxt = min(pool, key=lambda n: (tiers[n], placement_key(items[n], tiers[n], stages, kind_bands), item_sort_key(n)))
        ordered_to_place.append(nxt)
        remaining.remove(nxt)

    placements: list[OrderPlacement] = []
    for n in ordered_to_place:
        tier = tiers[n]
        p_key = placement_key(items[n], tier, stages, kind_bands)
        lo = max([0] + [i + 1 for i, m in enumerate(placed) if tiers[m] < tier])
        hi = min([len(placed)] + [i for i, m in enumerate(placed) if tiers[m] > tier])
        at = hi
        for i in range(lo, hi):
            if placement_key(items[placed[i]], tiers[placed[i]], stages, kind_bands) > p_key:
                at = i
                break
        at = max([at] + [i + 1 for i, m in enumerate(placed) if waits_on(n, m, set())])
        first_waiter = next((i for i, m in enumerate(placed) if waits_on(m, n, set())), None)
        clamped_by_waiter = first_waiter is not None and first_waiter < at
        if clamped_by_waiter:
            at = first_waiter
        before = at == 0 or clamped_by_waiter
        anchor = (placed[at] if before else placed[at - 1]) if placed else None
        if at == 0:
            where = "at the top"
        elif clamped_by_waiter:
            where = f"directly above {anchor}, the first listed item that waits on it"
        elif at == len(placed):
            where = "at the bottom"
        else:
            where = f"directly below {anchor}"
        placed.insert(at, n)
        if n in missing:
            diagnostic = f"order.md does not list {n}; add it {where}, and move no other line (the owner sets this order)"
        else:
            label = ("active", "an open blocker of active work", "ready", "draft tier")[tiers[n]]
            diagnostic = f"order.md lists {n} in the wrong tier (it is {label}); move it {where}, and move no other line"
        placements.append(OrderPlacement(n, anchor, before, where, diagnostic))
    for n in listed:
        for b in listed:
            if rank[b] > rank[n] and waits_on(n, b, set()):
                errors.append(f"order.md lists {n} above {b}, which it waits on; check with the owner before changing the Blocked by line or the order")
    return placements, errors


def owner_order_errors(work: Path, stages: tuple[str, ...],
                       kind_bands: tuple[frozenset[str], ...] = DEFAULT_KIND_BANDS) -> list[str]:
    path = work / "order.md"
    if not path.is_file():
        return []
    placements, errors = owner_order_plan(work, read_text(path), stages, kind_bands)
    return [p.diagnostic for p in placements] + errors


def place_owner_order(work: Path, stages: tuple[str, ...], kind_bands: tuple[frozenset[str], ...]) -> None:
    path = work / "order.md"
    if not path.is_file():
        print("No work/order.md; nothing to place.")
        return
    text = path.read_bytes().decode("utf-8")
    placements, errors = owner_order_plan(work, text, stages, kind_bands)
    if entries(work, "1-shelved"):
        errors += duplicate_item_number_errors(work)
    if errors:
        raise WorkIndexError("\n".join(errors))
    if not placements:
        return

    moved_names = {p.name for p in placements}
    moved_lines = {}
    kept = []
    numbers = []
    item_lines = {}
    for line in io.StringIO(text, newline=""):
        match = ORDER_LINE.match(line.rstrip("\r\n"))
        if match:
            name = match["name"]
            numbers.append(match["number"])
            if name in moved_names:
                moved_lines[name] = line
                continue
            item_lines[name] = line
        kept.append(line)

    start = int(numbers[0]) if numbers else 1
    consecutive = all(int(number) == start + i for i, number in enumerate(numbers))
    ending = re.search(r"\r\n|\r|\n", text)
    newline = ending[0] if ending else "\n"
    for p in placements:
        at = kept.index(item_lines[p.anchor]) + (not p.before) if p.anchor else len(kept)
        line = moved_lines.get(p.name)
        if line is None:
            neighbour = ORDER_LINE.match(item_lines[p.anchor].rstrip("\r\n")) if p.anchor else None
            number = neighbour["number"] if neighbour else (numbers[-1] if numbers else "1")
            line = f"{number}. {p.name}{newline}"
        kept.insert(at, line)
        item_lines[p.name] = line

    for i, line in enumerate(kept):
        match = ORDER_LINE.match(line.rstrip("\r\n"))
        if consecutive and match:
            lo, hi = match.span("number")
            number = match["number"]
            replacement = str(start).zfill(len(number)) if number.startswith("0") else str(start)
            line = line[:lo] + replacement + line[hi:]
            start += 1
        if i < len(kept) - 1 and not line.endswith(("\r", "\n")):
            line += newline
        kept[i] = line
    path.write_bytes("".join(kept).encode("utf-8"))
    for p in placements:
        print(f"placed {p.name} {p.where}")
    print(f"Run {COMMAND} to regenerate work/README.md.")


def section(text: str, heading: str) -> str | None:
    parts = re.split(rf"^## {heading}[ \t]*$", text, maxsplit=1, flags=re.M)
    return re.split(r"^## ", parts[1], maxsplit=1, flags=re.M)[0] if len(parts) > 1 else None


def parse_steps(text: str, closeout: bool = False) -> list[dict]:
    """Each `- [ ]` line under `## Steps` with its indented continuation lines; `Notes:` (inline or on its own line) split off."""
    bodies: list[tuple[bool, list[str]]] = []
    current: list[str] | None = None
    for line in (section(text, "Steps") or "").split("\n"):
        match = STEP.match(line)
        if match:
            current = [match.group(2).strip()]
            bodies.append((match.group(1) != " ", current))
        elif current is not None and line[:1] in (" ", "\t") and line.strip():
            current.append(line.strip())
        else:
            current = None
    steps = []
    for checked, lines in bodies:
        body, notes = "\n".join(lines), None
        found = re.search(r"(?:^|\s)Notes:[ \t]*", body)
        if found:
            body, notes = body[:found.start()].rstrip(), body[found.end():].strip() or None
        steps.append({"text": body, "checked": checked, "notes": notes, **step_records(notes, closeout)})
    return steps


def step_records(notes: str | None, closeout: bool) -> dict[str, list[dict]]:
    """Evidence lines in a step's Notes, with legacy Review and Gate record shapes preserved."""
    records = {}
    bullet = r"(?:- )?" if closeout else ""
    for key, (label, pattern, fields, _) in STEP_RECORDS.items():
        if key == "base" and not closeout:
            continue
        records[key] = []
        for text in re.findall(rf"^{bullet}{label}:[ \t]*(.*)$", notes or "", re.M):
            match = pattern.match(text.strip())
            record = dict(zip(fields, match.groups() if match else [None] * len(fields)))
            optional = ("base", "commit") if key == "review" else ("tree",) if key == "gate" else ()
            for field in optional:
                if record[field] is None:
                    del record[field]
            records[key].append({**record, "text": text.strip()})
    if not records.get("base"):
        records.pop("base", None)
    return records


def work_item_steps(work: Path, closeout: bool) -> dict[str, list[dict]]:
    steps_by_path = {}
    for folder in list(OPEN_FOLDERS) + archive_folders(work, "3-done") + archive_folders(work, "4-dropped"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if (work / rel).is_file():
                steps_by_path[rel] = parse_steps(read_text(work / rel), closeout)
    return steps_by_path


def step_record_warnings(steps_by_path: dict[str, list[dict]], closeout: bool) -> list[Finding]:
    """`--check` warnings: a malformed `Review:` or `Gate:` line in any item's step Notes."""
    warnings = []
    for rel, steps in steps_by_path.items():
        for number, step in enumerate(steps, 1):
            for key, (label, _, fields, form) in STEP_RECORDS.items():
                if not closeout:
                    form = form.replace(" at <base>..<commit>", "").replace(" [(tree <tree>)]", "")
                for record in step.get(key, []):
                    if record[fields[0]] is None:
                        warnings.append(Finding((f"steps have a malformed {label}: line in their Notes", f"write `{form}`"),
                                                f"{item_name(rel)} step {number}", rel,
                                                f"step {number} has a malformed {label}: line; write `{form}`"))
    return warnings


LIFECYCLE = re.compile(r"(?:^|/)(1-(?:planned|shelved|drafts|ready)|2-active|3-done|4-dropped)/")


def step_key(line: str) -> str | None:
    """The step text of a `- [ ]` diff line, without any inline Notes, so a tick that also edits the Notes still matches."""
    match = STEP.match(line)
    return re.split(r"(?:^|\s)Notes:", match.group(2), maxsplit=1)[0].strip() if match else None


def item_history(path: Path) -> list[dict]:
    """Folder moves and step ticks of one item file, oldest first, from one `git log --follow` call.

    Empty when the file is uncommitted, outside a git repository, or git is missing."""
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotepath=off", "log", "--follow", "-M", "--format=%x01%H %cI",
             "--raw", "-p", "--unified=0", "--no-color", "--", path.name],
            cwd=path.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return []
    if result.returncode != 0:
        return []
    history: list[dict] = []
    folder = None
    for chunk in reversed(result.stdout.split("\x01")[1:]):  # --reverse breaks --follow
        lines = chunk.split("\n")
        commit, date = lines[0].split(" ", 1)
        stamp = {"date": date, "commit": commit}
        unticked, ticked = set(), []
        for line in lines[1:]:
            if line.startswith(":"):
                found = LIFECYCLE.search(line.split("\t")[-1])
                next_folder = folder_label(found.group(1)) if found else folder
                if found and folder is None:
                    history.append({"event": "created", "folder": next_folder, **stamp})
                elif found and next_folder != folder:
                    history.append({"event": "moved", "from": folder, "to": next_folder, **stamp})
                folder = next_folder
            elif line.startswith("-") and not line.startswith("---") and (key := step_key(line[1:])) is not None:
                if STEP.match(line[1:]).group(1) == " ":
                    unticked.add(key)
            elif line.startswith("+") and not line.startswith("+++") and (key := step_key(line[1:])) is not None:
                if STEP.match(line[1:]).group(1) != " ":
                    ticked.append(key)
        history += [{"event": "ticked", "step": key, **stamp} for key in ticked if key in unticked]
    return history


def git_output(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                                encoding="utf-8", errors="surrogateescape")
    except OSError:
        return ""
    return result.stdout if result.returncode == 0 else ""


def replace_invalid_git_utf8(text: str) -> str:
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def history_diffs(output: str):
    """Pair Git's NUL-delimited raw paths with its patches, emitted in the same order."""
    for chunk in output.split("\0\x01")[1:]:
        commit, date, author, payload = chunk.split("\0", 3)
        raw, _, patch = payload.lstrip("\0\n").partition("\0\0")
        if not raw:
            continue
        patches = iter(re.split(r"^diff --git ", patch, flags=re.M)[1:])
        fields = iter(raw.split("\0"))
        files = []
        for meta, path in zip(fields, fields):
            status = meta.split()[-1][0]
            new_path = next(fields) if status == "R" else path
            file_patch = next(patches, "")
            if status == "T":  # Git shows a type change as separate deletion and addition patches.
                file_patch += "\n" + next(patches, "")
            files.append((status, path, new_path, file_patch))
        author_name = replace_invalid_git_utf8(author) or None
        yield {"date": date, "commit": commit, "author": author_name}, files


def tick_events(lines: list[str], stamp: dict) -> list[dict]:
    unticked = {step_key(line[1:]) for line in lines if line.startswith("-- [ ]")}
    return [{"event": "ticked", "step": replace_invalid_git_utf8(key), **stamp} for line in lines
            if line.startswith(("+- [x]", "+- [X]")) and (key := step_key(line[1:])) is not None and key in unticked]


def work_history(work: Path, items: list[dict]) -> None:
    """Follow each current plan backwards through one log restricted to the work directory."""
    output = git_output(work, "log", "--relative", "--topo-order", "-M", "--raw", "-z", "-p", "--unified=0",
                        "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short",
                        "--format=%x00%x01%H%x00%cI%x00%an%x00", "--", ".")
    events_by_path = {item["path"]: [] for item in items}
    oldest = {}
    tracked = {item["path"]: item for item in items}
    holds = {item["path"]: item["header"]["held_by"] for item in items if item["held_by"] is not None}
    for stamp, files in history_diffs(output):
        commit_date = datetime.fromisoformat(stamp["date"])
        for _, old, new, _ in files:
            for path in {old, new}:
                plan = tracked.get(path)
                parent = posixpath.dirname(path)
                while plan is None and parent:
                    plan = tracked.get(f"{parent}/plan.md")
                    parent = posixpath.dirname(parent)
                if plan is not None and (plan["changed"] is None
                                         or commit_date > datetime.fromisoformat(plan["changed"])):
                    plan["changed"] = stamp["date"]
        older_paths = {}
        for status, old, new, patch in files:
            item = tracked.get(new)
            if item is None or status == "D":
                continue
            lines = patch.split("\n")
            item_path = item["path"]
            if item_path in holds:
                value = holds[item_path]
                added = sum(line[1:].partition(":")[2].strip() == value for line in lines if line.startswith("+Held by:"))
                removed = sum(line[1:].partition(":")[2].strip() == value for line in lines if line.startswith("-Held by:"))
                if added != removed:
                    del holds[item_path]
                    if added > removed:
                        item["held_by"] = held_by_data(value, stamp["date"], stamp["author"])
            old_folder = folder_label(old.split("/")[0])
            new_folder = folder_label(new.split("/")[0])
            events = []
            if status == "A" or (status == "R" and not LIFECYCLE.match(old)):
                events.append({"event": "created", "folder": new_folder, **stamp})
            elif old_folder != new_folder:
                events.append({"event": "moved", "from": old_folder, "to": new_folder, **stamp})
            oldest[item_path] = (old_folder, stamp)
            events_by_path[item_path].append(events + tick_events(lines, stamp))
            if status in ("R", "A"):
                del tracked[new]
            if status == "R" and LIFECYCLE.match(old):
                older_paths[old] = item
        tracked.update(older_paths)
    for item in items:
        path = item["path"]
        history = [event for events in reversed(events_by_path[path]) for event in events]
        if path in oldest and (not history or history[0]["event"] != "created"):
            folder, stamp = oldest[path]
            history.insert(0, {"event": "created", "folder": folder, **stamp})
        item["history"] = history
        if history:
            item["created"] = history[0]["date"]
        item["started"] = next((e["date"] for e in history if e.get("to") == "active"), None)
        item["finished"] = next((e["date"] for e in reversed(history) if e.get("to") in ("done", "dropped")), None)


def closed_item_month(path: Path, folder: str) -> str | None:
    """Use the close event, not later edits or reshuffling within the archive."""
    label = folder_label(folder)
    for event in reversed(item_history(path)):
        if event.get("to") == label:
            return event["date"][:7]
    try:
        result = subprocess.run(
            ["git", "log", "--follow", "-M", "--diff-filter=AR", "-1", "--format=%cI", "--", path.name],
            cwd=path.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    month = result.stdout.strip()[:7]
    return month if result.returncode == 0 and MONTH_FOLDER_RE.fullmatch(month) else None


def held_by_data(text: str | None, committed: str | None = None, author: str | None = None) -> dict | None:
    """The parsed `Held by:` line and the age of its addition in Git, when known."""
    if text is None:
        return None
    match = HELD_BY.match(text)
    age = int((datetime.now(timezone.utc) - datetime.fromisoformat(committed)).total_seconds()) if committed else None
    tool, session, since = match.groups() if match else (None, None, None)
    return {"tool": tool, "session": session, "since": since, "committed": committed, "author": author, "age_seconds": age}


def replanning_data(text: str | None) -> dict | None:
    """The `Replanning:` line parsed; `reason` and `decider` are `None` when it is malformed."""
    if text is None:
        return None
    match = REPLANNING.match(text)
    reason, decider = match.groups() if match else (None, None)
    return {"reason": reason, "decider": decider, "text": text}


def rounds_data(text: str | None) -> dict | None:
    """The `Rounds:` line parsed; the counts are `None` when it is malformed."""
    if text is None:
        return None
    match = ROUNDS.match(text)
    reviews, replans = (int(match[1]), int(match[2] or 0)) if match else (None, None)
    return {"blocking_reviews": reviews, "replans": replans, "text": text}


def spent_data(outcome: str | None) -> dict | None:
    """The `Spent:` line in the Outcome, parsed; fields `None` when it is malformed."""
    found = re.search(r"^Spent:[ \t]*(.*)$", outcome or "", re.M)
    if not found:
        return None
    match = SPENT.match(found.group(1).strip())
    fields = match.groups() if match else (None,) * 4
    return {**dict(zip(("active", "tokens", "cost", "sources"), fields)), "text": found.group(1).strip()}


def spent_warnings(work: Path) -> list[Finding]:
    """`--check` warnings: a malformed `Spent:` line in any item's Outcome."""
    warnings = []
    for folder in list(OPEN_FOLDERS) + archive_folders(work, "3-done") + archive_folders(work, "4-dropped"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if not (work / rel).is_file():
                continue
            data = spent_data(section(read_text(work / rel), "Outcome"))
            if data and data["active"] is None and not data["text"].startswith("not measured"):
                warnings.append(Finding(("items have a malformed Spent: line",
                                         f"write `{SPENT_FORM}` (python3 .bc-agent/scripts/work_spent.py <item> prints it)"),
                                        item_name(rel), rel,
                                        f"has a malformed Spent: line; write `{SPENT_FORM}` "
                                        f"(python3 .bc-agent/scripts/work_spent.py <item> prints it)"))
    return warnings


def held_by_warnings(work: Path) -> list[Finding]:
    """`--check` warnings: a malformed `Held by:` line, or one left in a done or dropped item."""
    warnings = []
    for folder in list(OPEN_FOLDERS) + archive_folders(work, "3-done") + archive_folders(work, "4-dropped"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if not (work / rel).is_file():
                continue
            match = re.search(r"^Held by:[ \t]*(.*)$", read_text(work / rel), re.M)
            if not match:
                continue
            if folder[0] in "34":
                warnings.append(Finding(("items have a Held by: line but are closed", "remove the lines"), item_name(rel), rel,
                                        "has a Held by: line but is closed; remove it"))
            elif not HELD_BY.match(match.group(1).strip()):
                form = "write `Held by: <tool> <session> since <YYYY-MM-DD HH:MM> <UTC or +HH:MM>`"
                warnings.append(Finding(("items have a malformed Held by: line", form), item_name(rel), rel,
                                        f"has a malformed Held by: line; {form}"))
    return warnings


def closed_item_question_warnings(work: Path, command: list[str], project: str) -> list[str]:
    """Report open questions naming a done or dropped item, without changing any question."""
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True)
        questions = json.loads(result.stdout)
        if not isinstance(questions, list) or not all(isinstance(row, dict) for row in questions):
            raise ValueError("expected a list of questions")
    except FileNotFoundError:
        return []
    except (OSError, subprocess.CalledProcessError, ValueError):
        return ["could not read open questions from question_command"]

    references = {name: re.compile(rf"\b(?:{re.escape(name)}\b|{name.split("-", 1)[0]}[: ])")
                  for name in closed_names(work)}
    warnings = []
    for question in questions:
        if question.get("project") != project or question.get("status") != "open":
            continue
        title, path = question.get("title"), question.get("path")
        if not isinstance(title, str) or not isinstance(path, str):
            return ["could not read open questions from question_command"]
        filename = Path(path).name
        for name, reference in references.items():
            if reference.search(title) or reference.search(filename):
                warnings.append(f"open question {title!r} ({path}) names closed item {name}")
    return warnings


def item_header_findings(work: Path) -> tuple[list[Finding], list[tuple[str, str]]]:
    warnings, errors = [], []
    month = date.today().strftime("%Y-%m")
    for folder in (*OPEN_FOLDERS, f"3-done/{month}", f"4-dropped/{month}"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if not (work / rel).is_file():
                continue
            text = read_text(work / rel)
            for match in re.finditer(r"^(Built by|Reviewed by|Rounds):[ \t]*(.*)$", text, re.M):
                label, value = match.groups()
                value = value.strip()
                if label == "Rounds":
                    if not ROUNDS.fullmatch(value):
                        form = "write `Rounds: <n> blocking reviews, <m> replans`"
                        warnings.append(Finding(("items have a malformed Rounds: line", form), item_name(rel), rel,
                                                f"has a malformed Rounds: line; {form}"))
                elif not AGENT_ATTRIBUTION.fullmatch(value):
                    errors.append((rel, f"malformed {label}: line; write `{label}: [<harness> · ]<model>[:<effort>]` "
                                        "with one model and no annotations"))
    return warnings, errors


def local_state(folder: str, text: str) -> str:
    label = folder_label(folder)
    if label in ("shelved", "done", "dropped"):
        return label
    if re.search(r"^Waiting on owner:", text, re.M):
        return "waiting-on-owner"
    if re.search(r"^Replanning:", text, re.M):
        return "replanning"
    if label == "active":
        return "held" if re.search(r"^Held by:", text, re.M) else "active"
    if label == "ready" or (label == "planned" and LEGACY_READY.search(text)):
        return "ready"
    return "draft"


def item_data(work: Path, folder: str, name: str, closeout: bool) -> dict:
    rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
    if not (work / rel).is_file():
        raise WorkIndexError(f"{rel}: missing")
    text = read_text(work / rel)
    title = re.search(r"^# (.+)$", text, re.M)
    header = {}
    for key, label in HEADER_LINES.items():
        if key == "ready_for_agent" and uses_new_layout(work) and folder != "1-planned":
            continue
        match = re.search(rf"^{label}:[ \t]*(.*)$", text, re.M)
        header[key] = match.group(1).strip() if match and match.group(1).strip() else None
    header_block, _ = split_item_header(text)
    custom = {}
    if title:
        for label, value in re.findall(r"^([^\s:#>*-][^:\n]*):([^\n]*)$", header_block[title.end():], re.M):
            custom.setdefault(label, value.strip())
    header["issue"] = custom.get("Issue") or None
    known_labels = set(HEADER_LINES.values()) | {"Issue", "Dependencies"}
    header["extra"] = {label: value for label, value in custom.items() if label not in known_labels}
    outcome = section(text, "Outcome")
    item = name.removesuffix(".md")
    number, _, slug = item.partition("-")
    steps = parse_steps(text, closeout)
    return {
        "number": number, "slug": slug, "name": item, "folder": folder_label(folder), "path": rel,
        "title": title.group(1).strip() if title else None, "header": header, "steps": steps,
        "state": local_state(folder, text), "progress": {"done": sum(step["checked"] for step in steps), "total": len(steps)},
        "waits_on": [], "blockers": [], "unblocks": [], "order": None, "rank": None,
        "created": None, "started": None, "finished": None, "changed": None,
        "outcome": outcome.strip() or None if outcome is not None else None,
        "history": [], "held_by": held_by_data(header["held_by"]),
        "replanning": replanning_data(header["replanning"]), "rounds": rounds_data(header["rounds"]),
        "spent": spent_data(outcome),
    }


def read_ideas(work: Path) -> tuple[list[str], date | None, int]:
    path = work / "0-ideas.md"
    text = read_text(path) if path.is_file() else ""
    ideas = [line.strip() for line in re.findall(r"^- (.*)$", text, re.M)]
    match = re.search(r"^Last reviewed: (\d{4}-\d{2}-\d{2}) \(([0-9]+) ideas?\)[ \t]*$", text, re.M)
    if match:
        try:
            return ideas, date.fromisoformat(match[1]), int(match[2])
        except ValueError:
            pass
    return ideas, None, 0


def ideas_review_due(count: int, reviewed: date | None, reviewed_count: int, today: date) -> bool:
    if not count:
        return False
    if reviewed is None:
        return True
    threshold = IDEAS_REVIEW_DAYS if count > reviewed_count else IDEAS_REVIEW_MAX_DAYS
    return (today - reviewed).days >= threshold


def print_ideas_reminder(work: Path) -> None:
    today = date.today()
    try:
        record = work.resolve().parent / IDEAS_REMINDER_RECORD
        ideas, reviewed, reviewed_count = read_ideas(work)
        count = len(ideas)
        if not ideas_review_due(count, reviewed, reviewed_count, today):
            return
        try:
            last_reminder = date.fromisoformat(read_text(record).strip())
        except (FileNotFoundError, ValueError):
            last_reminder = None
        if last_reminder is not None and (today - last_reminder).days < IDEAS_REMINDER_DAYS:
            return
        record.write_text(f"{today.isoformat()}\n", encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return  # An optional reminder must not fail the run or repeat without a writable record.
    subject = "1 idea has" if count == 1 else f"{count} ideas have"
    status = f"not been reviewed since {reviewed.isoformat()}" if reviewed else "no recorded review"
    print(f"{subject} {status}; run /bc-work-sync")


def open_work_data(work: Path, items: list[dict], stages: tuple[str, ...]) -> tuple[str, str] | None:
    open_items = [item for item in items if item["folder"] not in ("done", "dropped")]
    open_names = {item["name"]: item for item in open_items}
    closed = closed_names(work)
    done_names = {name for name, folder in closed.items() if folder == "3-done"} - open_names.keys()
    try:
        order, _ = read_owner_order(work, open_names, closed)
    except (OSError, UnicodeDecodeError):
        order = {}
    ranks = {}
    ordering_error = None
    if open_items:
        if not (work / "0-ideas.md").is_file():
            ordering_error = ("0-ideas.md", "0-ideas.md: missing")
        else:
            try:
                rows = table_order(work, stages, read_kind_order(work.resolve().parent))
                rows = [row for row in rows if row["folder"] != "shelved"]
                ranks = {item["name"]: rank for rank, item in enumerate(rows, 1)}
            except (WorkIndexError, OSError, UnicodeDecodeError, RecursionError) as error:
                ordering_error = ("README.md", str(error))
    outgoing = {}
    for item in open_items:
        raw = item["header"]["blocked_by"]
        names = list(dict.fromkeys(blocker_names(raw)))
        outgoing[item["name"]] = names
        unresolved = raw != "nothing" and (not names or any(name not in done_names for name in names))
        if item["state"] in ("ready", "draft") and unresolved:
            item["state"] = "waits-on"
    waits, dependents = dependency_maps(outgoing)
    for item in open_items:
        name = item["name"]
        item["waits_on"] = waits[name]
        item["blockers"] = sorted(reachable(waits, name), key=item_sort_key)
        item["unblocks"] = [dependent for dependent in dependents[name] if dependent != name]
        item["order"] = order[name] + 1 if name in order else None
        item["rank"] = ranks.get(name)
    return ordering_error


def work_data(work: Path, stages: tuple[str, ...], policy: CloseoutPolicy | None, *, no_history: bool = False) -> dict:
    closeout = policy is not None
    folders = list(OPEN_FOLDERS) + archive_folders(work, "3-done") + archive_folders(work, "4-dropped")
    items = [item_data(work, f, n, closeout) for f in sorted(folders, key=lambda f: (f.split("/")[0], f)) for n in entries(work, f)]
    ordering_error = open_work_data(work, items, stages)
    head = branch = None
    if not no_history:
        work_history(work, items)
        head = git_output(work, "rev-parse", "--verify", "HEAD").strip() or None
        branch = git_output(work, "symbolic-ref", "--quiet", "--short", "HEAD").strip() or None
    ideas, reviewed, reviewed_count = read_ideas(work)
    warnings, errors = item_header_findings(work)
    if ordering_error is not None:
        errors.append(ordering_error)
    steps_by_path = {item["path"]: item["steps"] for item in items}
    version = JSON_FORMAT_VERSION if uses_new_layout(work) else 1
    if any(item["folder"] == "shelved" or item["state"] == "shelved" or
           any(event.get(key) == "shelved" for event in item["history"] for key in ("folder", "from", "to"))
           for item in items):
        version = 3
    warnings += held_by_warnings(work) + step_record_warnings(steps_by_path, closeout) + spent_warnings(work)
    if policy and not no_history:
        warnings += close_now_warnings(work, policy, steps_by_path)
    return {
        "warnings": ([{"path": w.path, "message": w.message, "severity": "warning"} for w in warnings]
                     + [{"path": path, "message": message, "severity": "error"} for path, message in errors]),
        "format_version": version,
        "stages": list(stages), "items": items,
        "ideas": {"count": len(ideas), "items": ideas, "last_reviewed": reviewed.isoformat() if reviewed else None,
                  "review_due": ideas_review_due(len(ideas), reviewed, reviewed_count, date.today())},
        "generated_at": datetime.now(timezone.utc).isoformat(), "project": work.resolve().parent.name, "head": head, "branch": branch,
    }


def unplanned_items(work: Path) -> list[Finding]:
    """Ready and legacy planned items without a `Planned:` line."""
    missing = []
    for folder in ("1-planned", "1-ready"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if (work / rel).is_file() and not re.search(r"^Planned:", read_text(work / rel), re.M):
                missing.append(Finding(("items have no Planned: line", "run bc-plan-to-pipeline on each before it moves to 2-active/"),
                                       item_name(rel), rel,
                                       "has no Planned: line; run bc-plan-to-pipeline on it before it moves to 2-active/"))
    return missing


def missing_dependencies(work: Path) -> tuple[list[str], list[Finding]]:
    """Ready items without a `Dependencies:` line: (errors for items planned on or after
    DEPENDENCIES_REQUIRED_FROM, warnings for older or undated ones)."""
    errors, warnings = [], []
    for folder in OPEN_FOLDERS:
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if not (work / rel).is_file():
                continue
            text = read_text(work / rel)
            ready = folder == "1-ready" or (uses_legacy_readiness(work, folder) and LEGACY_READY.search(text))
            if not ready or re.search(r"^Dependencies:", text, re.M):
                continue
            planned = re.search(r"^Planned:.*?(\d{4}-\d{2}-\d{2})", text, re.M)
            fix = ("write `Dependencies: none new`, `Dependencies: may add <name> (<why>) (owner's answer, <date>)`, "
                   "or the owner's refusal")
            message = f"is ready for an agent but has no Dependencies: line; {fix}"
            if planned and planned.group(1) >= DEPENDENCIES_REQUIRED_FROM:
                errors.append(f"{rel} {message}")
            else:
                warnings.append(Finding(("items are ready for an agent but have no Dependencies: line", fix),
                                        item_name(rel), rel, message))
    return errors, warnings


class CloseoutPolicy(NamedTuple):
    full_gate: str
    boundary_commit: str | None
    tested_markdown: frozenset[str]
    tested_markdown_folders: frozenset[str]
    ignored_paths: frozenset[str]
    release_paths: frozenset[str]
    release_subject: re.Pattern | None


def read_work_index_config(project: Path) -> tuple[CloseoutPolicy | None, tuple[list[str], str] | None, bytes]:
    path = project / WORK_INDEX_CONFIG
    if not path.exists():
        return None, None, b""
    try:
        import tomllib
    except ImportError as error:
        raise WorkIndexError(f"{WORK_INDEX_CONFIG}: reading this opt-in file requires Python 3.11 or later") from error
    contents = path.read_bytes()
    try:
        config = tomllib.loads(contents.decode("utf-8"))
        question_project = config.get("question_project")
        if question_project is not None and (not isinstance(question_project, str) or not question_project.strip()):
            raise ValueError("question_project must be a non-empty string")
        question_command = config.get("question_command")
        questions = None
        if question_command is not None:
            if not isinstance(question_command, list) or not question_command or not all(
                isinstance(arg, str) and arg for arg in question_command
            ):
                raise ValueError("question_command must be a non-empty list of non-empty strings")
            if question_project is None:
                raise ValueError("question_command requires question_project")
            questions = question_command, question_project
        settings = config.get("closeout")
        if settings is None:
            return None, questions, contents
        if not isinstance(settings, dict):
            raise ValueError("closeout must be a table")

        def paths(key: str) -> frozenset[str]:
            values = settings.get(key, [])
            if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
                raise ValueError(f"closeout.{key} must be a list of paths")
            return frozenset(values)

        full_gate = settings.get("full_gate")
        if not isinstance(full_gate, str) or not full_gate.strip():
            raise ValueError("closeout.full_gate must be a non-empty string")
        boundary = settings.get("boundary_commit")
        if boundary is not None and (not isinstance(boundary, str) or not BASE.fullmatch(boundary)):
            raise ValueError("closeout.boundary_commit must be a Git commit SHA")
        release_paths = paths("release_paths")
        release_subject = settings.get("release_subject")
        if release_subject is not None and (not isinstance(release_subject, str) or not release_subject):
            raise ValueError("closeout.release_subject must be a non-empty regular expression")
        if bool(release_paths) != bool(release_subject):
            raise ValueError("closeout.release_paths and closeout.release_subject must be set together")
        tested_folders = frozenset(folder.rstrip("/") for folder in paths("tested_markdown_folders"))
        policy = CloseoutPolicy(full_gate, boundary, paths("tested_markdown"), tested_folders,
                                paths("ignored_paths"), release_paths,
                                re.compile(release_subject) if release_subject else None)
        return policy, questions, contents
    except (ValueError, re.error) as error:
        raise WorkIndexError(f"{WORK_INDEX_CONFIG}: {error}") from error


class Git:
    """git commands run in the repository that holds the work folder."""

    def __init__(self, work: Path):
        self.work = work

    # Git hooks set these (GIT_DIR, GIT_INDEX_FILE, ...); without them git finds the repository from
    # the work folder, so the pre-commit hook's staged copy outside the repository has no history.
    LOCAL_ENV = ("GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
                 "GIT_OBJECT_DIRECTORY", "GIT_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE",
                 "GIT_INDEX_FILE", "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_PREFIX", "GIT_SHALLOW_FILE",
                 "GIT_COMMON_DIR")

    def run(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        env = {key: value for key, value in os.environ.items() if key not in self.LOCAL_ENV}
        return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd or self.work, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def out(self, *args: str) -> str | None:
        try:
            result = self.run(*args)
        except OSError:
            return None
        return result.stdout if result.returncode == 0 else None

    def commit(self, revision: str) -> str | None:
        """The full SHA of the one commit `revision` names, or None (missing or ambiguous)."""
        found = self.out("rev-parse", "--verify", "-q", f"{revision}^{{commit}}")
        return found.strip() if found else None

    def reaches(self, ancestor: str, commit: str) -> bool:
        return self.run("merge-base", "--is-ancestor", ancestor, commit).returncode == 0

    def changed(self, *revisions: str) -> set[str]:
        paths = self.out("diff", "--no-renames", "--name-only", "-z", *revisions, "--")
        if paths is None:
            raise WorkIndexError(f"cannot read git diff for {' '.join(revisions)}")
        return set(filter(None, paths.split("\0")))


def closeout_boundary(git: Git, configured: str | None) -> tuple[str, str] | None:
    """Find the rollout in full history, not in an archive, hook snapshot or shallow clone."""
    top, prefix = git.out("rev-parse", "--show-toplevel"), git.out("rev-parse", "--show-prefix")
    if top is None or prefix is None or (git.out("rev-parse", "--is-shallow-repository") or "").strip() == "true":
        return None
    if configured:
        boundary = git.commit(configured)
        if boundary is None or not git.reaches(boundary, "HEAD"):
            return None
        return boundary, prefix.strip()
    config = git.work.resolve().parent / WORK_INDEX_CONFIG
    repo = Path(top.strip()).resolve()
    if not config.is_relative_to(repo):
        return None
    # Find when the config reached the mainline, including when a merge introduced it.
    found = git.out("log", "--first-parent", "--diff-merges=first-parent", "--diff-filter=A", "--format=%H %P", "--no-patch",
                    "HEAD", "--", f":(top,literal){config.relative_to(repo).as_posix()}")
    if not found:
        return None
    boundary, *parents = found.splitlines()[-1].split()
    if not parents and boundary == git.commit("HEAD"):
        return None  # A single-commit snapshot has no earlier closeout history.
    return boundary, prefix.strip()


class Closeout(NamedTuple):
    path: str
    commit: str | None
    evidence_blob: str | None
    archived_together: bool = False


def closeouts(git: Git, boundary: str, prefix: str, work: Path, head: str) -> list[Closeout]:
    """Find the latest transition into done after rollout and the archived evidence now in HEAD.

    Pending closeouts have neither a closeout commit nor a committed evidence blob.
    """
    item_file = re.compile(rf"^{re.escape(prefix)}3-done/(?:\d{{4}}-\d{{2}}/)?({ITEM_PREFIX}[^/]+?)(?:\.md|/plan\.md)$")
    now = {}
    for folder in archive_folders(work, "3-done"):
        for name in entries(work, folder):
            rel = f"{folder}/{name}/plan.md" if (work / folder / name).is_dir() else f"{folder}/{name}"
            if (work / rel).is_file():
                now[item_name(rel)] = prefix + rel
    committed = {}
    tree = git.out("ls-tree", "-rz", "--full-tree", head, "--", f"{prefix}3-done") or ""
    for entry in tree.split("\0"):
        metadata, _, path = entry.partition("\t")
        if m := item_file.match(path):
            committed[m.group(1)] = (path, metadata.split()[-1])
    found = {name: Closeout(path, None, None) for name, path in now.items() if name not in committed}
    # Merge commits list their changes against the first parent, so a move made inside a merge counts.
    log = git.out("log", "--format=%x01%H", "--diff-merges=first-parent", "-M", "--name-status", "--diff-filter=ADR", f"{boundary}..{head}", "--",
                  f":(top){prefix}3-done") or ""
    for chunk in log.split("\x01")[1:]:
        lines = chunk.split("\n")
        added, removed = set(), set()
        for line in lines[1:]:
            fields = line.split("\t")
            if len(fields) < 2:
                continue
            if fields[0][:1] in "DR" and (m := item_file.match(fields[1])):
                removed.add(m.group(1))
            if fields[0][:1] in "AR" and (m := item_file.match(fields[-1])):
                added.add(m.group(1))
        batch = added - removed
        for name in batch & now.keys() & committed.keys():
            path, blob = committed[name]
            found.setdefault(name, Closeout(path, lines[0].strip(), blob, len(batch) > 1))
    return sorted(found.values(), key=lambda closeout: item_sort_key(item_name(closeout.path)))


def latest_record(records: list[dict]) -> dict | None:
    """The latest-dated record (the later line on a tie); undated (malformed) records only when none is dated."""
    ranked = sorted(enumerate(records), key=lambda pair: (pair[1].get("date") or "", pair[0]))
    return ranked[-1][1] if ranked else None


def passed_full_gate(record: dict, policy: CloseoutPolicy) -> bool:
    return record["result"] == "pass" and record["command"] == policy.full_gate


def close_now_warnings(work: Path, policy: CloseoutPolicy, steps_by_path: dict[str, list[dict]]) -> list[Finding]:
    reviews = {}
    for path, steps in steps_by_path.items():
        if path.startswith("2-active/") and steps and all(step["checked"] for step in steps):
            review = latest_record([record for step in steps for record in step["review"]])
            if review and review["result"] == "approved" and review.get("commit"):
                reviews[path] = review["commit"]
    if not reviews:
        return []

    git = Git(work)
    gate_refs = {gate["commit"] for steps in steps_by_path.values() for step in steps for gate in step["gate"]
                 if passed_full_gate(gate, policy)}
    gates = {commit for ref in sorted(gate_refs) if (commit := git.commit(ref))}
    message = "close it now: later merges will make its review stale"
    return [Finding(("active items are covered by a passing full gate", message), item_name(path), path, message)
            for path, ref in reviews.items()
            if gates and (end := git.commit(ref)) and any(git.reaches(end, gate) for gate in gates)]


def gate_changed_paths(git: Git, gate: str, final: str, policy: CloseoutPolicy) -> set[str]:
    changed = git.changed(gate, final)
    candidates = changed & policy.release_paths
    if not candidates or policy.release_subject is None:
        return changed
    history = git.out("log", "--format=%H%x00%P%x00%s", f"{gate}..{final}")
    if not history:
        return changed
    # Keep a version path stale if any non-release commit also changed it.
    release_paths = set()
    for line in history.split("\n"):
        if not line:
            continue
        commit, parents, subject = line.split("\0", 2)
        parents = parents.split()
        if not parents:
            return changed
        touched = git.changed(parents[0], commit)
        if len(parents) == 1 and policy.release_subject.fullmatch(subject) and touched <= policy.release_paths:
            release_paths |= touched
        else:
            candidates -= touched
            if not candidates:
                return changed
    return changed - (candidates & release_paths)


def sibling_coverage(git: Git, steps: list[dict], final: str) -> dict[str, set[str]]:
    """Paths in the approved net diff, indexed by commits inside its range."""
    coverage = {}
    rejected = {git.commit(r["commit"]) for step in steps for r in step["review"]
                if r["result"] == "changes requested" and r.get("commit")}
    for step in steps:
        review = latest_record(step["review"])
        if not review or review["result"] != "approved" or not review.get("base"):
            continue
        if any(not r["result"] for r in step["review"]):
            continue  # An undated malformed verdict could supersede this approval.
        base, end = git.commit(review["base"]), git.commit(review["commit"])
        if not base or not end or end in rejected or not git.reaches(base, end) or not git.reaches(end, final):
            continue
        paths = git.changed(base, end)
        for commit in (git.out("rev-list", f"{base}..{end}") or "").split():
            coverage.setdefault(commit, set()).update(paths)
    return coverage


def stale_review_paths(git: Git, reviewed: set[str], end: str, final: str, policy: CloseoutPolicy,
                       siblings: list[dict[str, set[str]]]) -> set[str]:
    if not reviewed or end == final:
        return set()
    history = git.out("log", "--format=%H%x00%P%x00%s", f"{end}..{final}")
    if history is None:
        return reviewed
    stale = set()
    for line in history.split("\n"):
        if not line:
            continue
        commit, parent_text, subject = line.split("\0", 2)
        parents = parent_text.split()
        if not parents:
            return reviewed
        # A merge may land the reviewed branch unchanged as its second parent.
        # Compare from the reviewed side; never lend sibling credit to a merge.
        parent = parents[0]
        if len(parents) > 1:
            parent = next((p for p in parents if git.reaches(end, p)), parent)
        touched = git.changed(parent, commit)
        if len(parents) == 1:
            if policy.release_subject and policy.release_subject.fullmatch(subject) and touched <= policy.release_paths:
                continue
            for sibling in siblings:
                touched -= sibling.get(commit, set())
        stale |= reviewed & touched
    return stale


def closeout_errors(git: Git, closeout: Closeout, prefix: str, policy: CloseoutPolicy,
                    final: str, steps: list[dict], siblings: list[dict[str, set[str]]]) -> list[str]:
    """Why one item's closeout lacks evidence covering its final code; empty when it is covered."""
    path, closeout_commit = closeout.path, closeout.commit
    where = f"closeout {closeout_commit[:12]}" if closeout_commit else "pending closeout"
    label = f"{path} ({where})"

    def code(paths: set[str]) -> list[str]:
        return sorted(p for p in paths if p not in policy.ignored_paths and (
            p in policy.tested_markdown or not (p.startswith(prefix) or p.endswith(".md"))
            or p.endswith(".md") and p.rpartition("/")[0] in policy.tested_markdown_folders))

    if not closeout_commit:
        status = git.out("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames") or ""
        dirty = code({entry[3:] for entry in status.split("\0") if len(entry) > 3})
        if dirty:
            return [f"{label} has uncommitted changes on code paths ({', '.join(dirty)}); commit them and record evidence for that commit"]
    records: dict[str, list[dict]] = {"review": [], "gate": [], "base": []}
    for step in steps:
        for key in records:
            records[key] += step.get(key, [])
    review, gate, base_record = (latest_record(records[key]) for key in ("review", "gate", "base"))
    review_form = STEP_RECORDS["review"][3]
    gate_form = STEP_RECORDS["gate"][3].replace("<pass | fail> <command>", f"pass {policy.full_gate}")
    gate_hint = f"write `{gate_form}` on an indented line in the step's Notes"
    malformed = [f"{label}: malformed {name}: line `{record['text']}`; "
                 + (gate_hint if key == 'gate' else f"write `{form}`")
                 for key, (name, _, fields, form) in STEP_RECORDS.items() for record in records[key] if record[fields[0]] is None]
    if malformed:
        return malformed
    if review and not review.get("base"):
        return [f"{label}: `Review: {review['text']}` has no <base>..<commit> range; write `{review_form}`"]
    base_text = review["base"] if review else base_record["commit"] if base_record else None
    if base_text is None:
        return [f"{label} has no Review: range or Base: record to find its changes; write `{review_form}`, "
                f"or `Base: <commit>` for a docs-only item"]
    base = git.commit(base_text)
    source = f"Review: {review['text']}" if review else f"Base: {base_record['text']}"
    if base is None:
        return [f"{label}: base {base_text} in `{source}` does not resolve to one commit"]
    if base == closeout_commit:
        return [f"{label}: base {base_text} in `{source}` must precede the closeout"]
    if not git.reaches(base, final):
        return [f"{label}: base {base_text} in `{source}` is not reachable from the closeout"]
    changed = code(git.changed(base, final))
    # Preserve the single-item net-diff shortcut. Reopening a sibling must not
    # turn an archived batch into a single-item closeout and hide a revert.
    if not changed and not (siblings or closeout.archived_together):
        return []
    end = git.commit(review["commit"]) if review else None
    if not changed and (not end or not git.reaches(end, final) or not code(git.changed(base, end))):
        return []
    errors = []
    shown = ", ".join(changed[:5]) + (", …" if len(changed) > 5 else "")
    if review is None:
        errors.append(f"{label} changes code paths ({shown}) but has no Review: line; write `{review_form}`")
    if changed and gate is None:
        errors.append(f"{label} changes code paths ({shown}) but has no Gate: line; {gate_hint}")
    if review is not None:
        line = f"`Review: {review['text']}`"
        if review["result"] != "approved":
            errors.append(f"{label}: latest Review: line is not an approval: {line}")
        elif end is None:
            errors.append(f"{label}: {review['commit']} does not resolve to one commit: {line}")
        elif not git.reaches(end, final):
            errors.append(f"{label}: {review['commit']} is not reachable from the closeout: {line}")
        else:
            conflicting = [r for r in records["review"] if r["result"] == "changes requested" and r.get("commit")
                           and git.commit(r["commit"]) == end]
            stale = sorted(stale_review_paths(git, set(code(git.changed(base, end))), end, final, policy, siblings))
            if conflicting:
                errors.append(f"{label}: conflicting records name {review['commit']}: `Review: {conflicting[0]['text']}` against {line}")
            elif stale:
                errors.append(f"{label}: review is stale: {', '.join(stale)} changed after it: {line}")
    if changed and gate is not None:
        line = f"`Gate: {gate['text']}`"
        commit = git.commit(gate["commit"]) if gate["commit"] else None
        if not passed_full_gate(gate, policy):
            errors.append(f"{label}: latest Gate: line is not a passing full gate: {line}; {gate_hint}")
        elif commit is None:
            errors.append(f"{label}: {gate['commit']} does not resolve to one commit: {line}")
        elif not git.reaches(commit, final):
            errors.append(f"{label}: {gate['commit']} is not reachable from the closeout: {line}")
        elif gate.get("tree") and not (git.out("rev-parse", f"{commit}^{{tree}}") or "").startswith(gate["tree"]):
            errors.append(f"{label}: tree {gate['tree']} is not the tree of {gate['commit']}: {line}")
        else:
            conflicting = [r for r in records["gate"] if r["result"] == "fail" and r["commit"] and git.commit(r["commit"]) == commit]
            stale = code(gate_changed_paths(git, commit, final, policy))
            if conflicting:
                errors.append(f"{label}: conflicting records name {gate['commit']}: `Gate: {conflicting[0]['text']}` against {line}")
            elif stale:
                errors.append(f"{label}: gate is stale: {', '.join(stale[:5])} changed after it: {line}")
    return errors


def closeout_evidence(work: Path, policy: CloseoutPolicy, config_bytes: bytes) -> tuple[list[str], list[Finding]]:
    """(errors for items closed after the rollout boundary without review and gate evidence covering
    their final code, a warning when the history needed is not here)."""
    git = Git(work)
    found = closeout_boundary(git, policy.boundary_commit)
    if found is None:
        return [], [Finding(("closeout evidence check skipped", "run --check in a full clone"), "", None,
                            "closeout evidence check skipped: no git history with the rollout boundary here "
                            "(configured boundary not found, single-commit snapshot, shallow clone or not a git repository); run --check in a full clone")]
    boundary, prefix = found
    # Unrelated later commits don't change either the proof endpoint or the archived evidence blob.
    script = Path(__file__).read_bytes()
    cache_version = hashlib.sha256(script + b"\0" + config_bytes).hexdigest()
    cache_path = (git.out("rev-parse", "--git-path", CLOSEOUT_CACHE) or "").strip()
    cache = work / cache_path if cache_path else None
    try:
        cached = {line for line in cache.read_text(encoding="utf-8").splitlines()
                  if line.startswith(cache_version + " ")} if cache else set()
    except (OSError, ValueError):
        cached = set()
    passed = set()
    errors = []
    head = git.commit("HEAD")
    if not head:
        raise WorkIndexError("cannot resolve HEAD during closeout check")
    snapshot = closeouts(git, boundary, prefix, work, head)
    groups = {}
    pending = {}
    for closeout in snapshot:
        groups.setdefault(closeout.commit, []).append(closeout)
    for commit, group in groups.items():
        # Membership and every sibling's current committed notes are part of the proof.
        fingerprint = hashlib.sha256(repr(group).encode()).hexdigest()
        keys = {c: f"{cache_version} {commit} {fingerprint} {c.path}" for c in group}
        if commit and cached.issuperset(keys.values()):
            passed.update(keys.values())
            continue
        steps = {}
        for c in group:
            if c.evidence_blob:
                text = git.out("cat-file", "blob", c.evidence_blob) or ""
            else:
                path = work / c.path.removeprefix(prefix)
                text = pending[path] = read_text(path)
            steps[c] = parse_steps(text, closeout=True)
        coverage = {c: sibling_coverage(git, steps[c], commit or head) for c in group} if len(group) > 1 else {}
        for c in group:
            siblings = [paths for other, paths in coverage.items() if other != c]
            found_errors = closeout_errors(git, c, prefix, policy, commit or head, steps[c], siblings)
            errors += found_errors
            if commit and not found_errors:
                passed.add(keys[c])
    if (any(read_text(path) != text for path, text in pending.items())
            or snapshot != closeouts(git, boundary, prefix, work, head) or git.commit("HEAD") != head):
        raise WorkIndexError("closeout evidence changed during check; retry")
    if cache and passed != cached:
        try:
            cache.write_text("".join(f"{line}\n" for line in sorted(passed)), encoding="utf-8")
        except OSError:
            pass
    return errors, []


def main(argv: list[str]) -> int:
    check = "--check" in argv
    no_history = "--no-history" in argv
    place = "--place" in argv and not check
    paths = [arg for arg in argv if arg not in ("--check", "--json", "--verbose", "--ideas-reminder", "--place", "--no-history")]
    work = Path(paths[0]) if paths else Path(__file__).resolve().parents[2] / "work"
    if "--ideas-reminder" in argv and not check and "--json" not in argv and not place:
        print_ideas_reminder(work)
        return 0
    closure_errors = []
    try:
        project = work.resolve().parent
        if "--json" in argv:
            policy, _, _ = read_work_index_config(project)
            print(json.dumps(work_data(work, read_stages(project), policy, no_history=no_history),
                             ensure_ascii=False, indent=2))
            return 0
        if place:
            place_owner_order(work, read_stages(project), read_kind_order(project))
            return 0
        if check:
            if entries(work, "1-planned") or ((work / "1-planned").is_dir() and not uses_new_layout(work)):
                print("work-index: legacy work/1-planned/ layout; migrate with scaffold.py --migrate-work-layout", file=sys.stderr)
            closure_errors = closed_item_errors(work, no_history=no_history) + duplicate_item_number_errors(work)
        kind_bands = read_kind_order(project)
        block = build_block(work, read_stages(project), kind_bands)
        readme_path = work / "README.md"
        readme = read_text(readme_path)
        start, end = readme.find(START), readme.find(END)
        if start < 0 or end < start:
            raise WorkIndexError(f"{readme_path}: missing {START} … {END} markers")
        updated = readme[:start] + block + readme[end + len(END):]
        policy, questions, config_bytes = read_work_index_config(project)
        steps_by_path = work_item_steps(work, policy is not None) if check else {}
        close_now = close_now_warnings(work, policy, steps_by_path) if check and policy and not no_history else []
        print_warnings(close_now, verbose=True)
        if policy:
            covered_paths = {warning.path for warning in close_now}
            stages = read_stages(project)
            for name in entries(work, "2-active"):
                item = read_item(work, "2-active", name, stages)
                if item["all_steps_ticked"] and item["path"] not in covered_paths:
                    print(f"work-index: warning: {item['path']} has all steps ticked; move it to done", file=sys.stderr)
        if check:
            dependency_errors, dependency_warnings = missing_dependencies(work)
            if policy and no_history:
                evidence_errors, evidence_warnings = [], [Finding(
                    ("closeout evidence check skipped", "run --check without --no-history"), "", None,
                    "closeout evidence check skipped: --no-history makes no git calls; run --check without it")]
            else:
                evidence_errors, evidence_warnings = closeout_evidence(work, policy, config_bytes) if policy else ([], [])
            header_warnings, header_errors = item_header_findings(work)
            print_warnings(unplanned_items(work) + held_by_warnings(work) + step_record_warnings(steps_by_path, policy is not None)
                           + spent_warnings(work) + header_warnings + dependency_warnings + evidence_warnings, "--verbose" in argv)
            if questions:
                for warning in closed_item_question_warnings(work, *questions):
                    print(f"work-index: warning: {warning}", file=sys.stderr)
            errors = owner_order_errors(work, read_stages(project), kind_bands) + dependency_errors
            errors += [f"{path}: {message}" for path, message in header_errors] + evidence_errors
            if updated != readme:
                errors.insert(0, f"work/README.md is out of date; run {COMMAND}")
            if errors:
                raise WorkIndexError("\n".join(errors))
        elif updated != readme:
            readme_path.write_bytes(updated.encode("utf-8"))
    except (WorkIndexError, OSError, UnicodeDecodeError) as error:
        closure_errors.append(str(error))
    if closure_errors:
        print("work-index: " + "\n".join(closure_errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
