from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .covered import existing
from .draft import DraftError, _one_line, write
from .findings import KINDS, Finding, find
from .group import THRESHOLD
from .transcripts import History, read

TITLES = {
    "request": "Requests you repeat (a skill)",
    "correction": "Instructions you repeat (a rule)",
    "commands": "Commands the agent repeats (a script)",
    "context": "Text you give again (a file to point to)",
}


def _n(count: int, word: str) -> str:
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def cost(f: Finding) -> str:
    if f.kind == "commands":
        return f"{_n((f.times - 1) * len(f.steps[0]), 'command')} run again"
    parts = [f"{_n(f.chars_again, 'character')} {'given' if f.kind == 'context' else 'typed'} again"]
    if f.turns_again:
        parts.append(_n(f.turns_again, "extra turn"))
    return ", ".join(parts)


def cover(f: Finding) -> str:
    if not f.by:
        return {"request": "no skill or command seems to cover it", "correction": "no rule file mentions it"}.get(f.kind, "")
    if f.by.kind == "rule":
        return f"already mentioned in {f.by.name} ({f.by.where}), and you still say it"
    return f"the {f.by.kind} {f.by.name} ({f.by.where}) seems to cover it, and it ran {_n(f.used, 'time')}"


def report(h: History, found: list[Finding], top: int) -> str:
    out = [f"{_n(len(h.messages), 'message')} you typed, in {_n(h.sessions, 'session')}."]
    if h.skipped:
        out.append("Not counted: " + ", ".join(f"{n:,} {why}" for why, n in h.skipped.most_common()) + ".")
    if h.unreadable_lines:
        out.append(f"{_n(h.unreadable_lines, 'line')} could not be read.")
    for kind in KINDS:
        rows = [f for f in found if f.kind == kind]
        if not rows:
            continue
        out += ["", TITLES[kind]]
        for f in rows[:top]:
            out.append(f"{f.number:4}. {_one_line(f.title, 100)}")
            out.append(f"      {_n(f.times, 'time')} in {_n(f.sessions, 'session')} on {_n(f.days, 'day')}. {cost(f)}.")
            if c := cover(f):
                out.append(f"      {c[0].upper()}{c[1:]}.")
        if len(rows) > top:
            out.append(f"      and {len(rows) - top} more, see --top")
    if found:
        out += ["", "danggol show N prints every wording. danggol draft N --to FOLDER writes a first draft."]
    else:
        out += ["", "Nothing came up in enough sessions. --min-sessions 2 looks for less."]
    return "\n".join(out)


def as_dict(f: Finding, wordings: bool = False) -> dict:
    d = {
        "number": f.number, "id": f.id, "kind": f.kind, "title": _one_line(f.title, 200), "theme": f.theme.key if f.theme else None,
        "times": f.times, "sessions": f.sessions, "days": f.days, "chars_again": f.chars_again, "extra_turns": f.turns_again,
        "commands_again": (f.times - 1) * len(f.steps[0]) if f.steps else 0,
        "covered_by": {"kind": f.by.kind, "name": f.by.name, "where": f.by.where, "ran": f.used if f.by.kind != "rule" else None} if f.by else None,
    }
    return d | ({"wordings": f.texts} if wordings else {})


def _pick(found: list[Finding], which: str) -> Finding:
    for f in found:
        if which in (str(f.number), f.id):
            return f
    raise DraftError(f"There is no finding {which}. Run danggol to see the numbers, with the same options.")


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--claude-dir", type=Path, default=Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"), help="where Claude Code keeps its files")
    shared.add_argument("--days", type=int, help="only the last so many days")
    shared.add_argument("--project", default="", help="only project folders with this in their name")
    shared.add_argument("--min-sessions", type=int, default=3, help="how many sessions make a habit (3)")
    shared.add_argument("--threshold", type=float, default=THRESHOLD, help=f"how alike two wordings must be, 0 to 1 ({THRESHOLD})")
    shared.add_argument("--json", action="store_true", help="print JSON")
    p = argparse.ArgumentParser(prog="danggol", description="Finds what you keep asking your coding agent for. Reads local files, sends nothing, changes nothing.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="do", required=True)
    f = sub.add_parser("find", parents=[shared], help="list what is repeated")
    f.add_argument("--top", type=int, default=10, help="how many of each kind (10)")
    s = sub.add_parser("show", parents=[shared], help="print every wording of one finding")
    s.add_argument("which", help="number or id")
    d = sub.add_parser("draft", parents=[shared], help="write a first draft of a skill, rule, script or context file")
    d.add_argument("which", help="number or id")
    d.add_argument("--to", type=Path, required=True, help="folder to write into, not the Claude folder")
    d.add_argument("--name", default="", help="name of the skill or script")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "find")
    p = parser()
    a = p.parse_args(argv)
    if not 0 < a.threshold <= 1 or a.min_sessions < 1 or (a.days is not None and not 1 <= a.days <= 36500) or getattr(a, "top", 1) < 1:
        p.error("--threshold must be above 0 and at most 1, --min-sessions at least 1, --days from 1 to 36500, --top at least 1")
    projects = a.claude_dir.expanduser() / "projects"
    if not projects.is_dir():
        print(f"danggol: there is no {projects}. Use --claude-dir if Claude Code keeps its files elsewhere.", file=sys.stderr)
        return 2
    h = read(projects, a.days, a.project)
    found = find(h, existing(a.claude_dir.expanduser(), h.folders), a.min_sessions, a.threshold)
    try:
        if a.do == "find":
            if a.json:
                print(json.dumps({"messages": len(h.messages), "sessions": h.sessions, "not_counted": dict(h.skipped), "unreadable_lines": h.unreadable_lines,
                                  "findings": [as_dict(f) for f in found]}, ensure_ascii=False, indent=2))
            else:
                print(report(h, found, a.top))
            return 0
        f = _pick(found, a.which)
        if a.do == "show":
            if a.json:
                print(json.dumps(as_dict(f, wordings=True), ensure_ascii=False, indent=2))
            else:
                print(f"{f.number}. {_one_line(f.title, 200)}  (id {f.id})")
                for m, t in zip(f.messages, f.texts, strict=True):
                    print(f"  {m.day or 'no date':10}  {_one_line(t.replace(chr(10), ' ; ') if f.kind == 'commands' else t, 300)}")
            return 0
        path = write(f, a.to, a.claude_dir, a.name)
    except (DraftError, OSError) as e:
        print(f"danggol: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"written": str(path), "id": f.id}, ensure_ascii=False) if a.json else f"Wrote {path}\nIt is a draft from finding {f.number}: {_one_line(f.title, 100)}\nRead and correct it before you use it.")
    return 0
