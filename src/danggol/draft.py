"""Write a starting draft. A person has to read it, finish it and put it where it belongs."""

from __future__ import annotations

import os
import re
import shlex
from collections import Counter
from pathlib import Path

from .corrections import corrections
from .findings import Finding
from .group import normal
from .shell import Step, danger

PATHLIKE = re.compile(r"[/\\]|\.\w{1,5}$")


class DraftError(Exception):
    """Shown to the person as it is."""


def _one_line(text: str, most: int = 160) -> str:
    text = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())  # no escape codes on the terminal
    return text if len(text) <= most else text[: most - 3].rstrip() + "..."


def _plain(text: str, most: int) -> str:
    """For a skill file. Claude Code runs what stands between !` and ` in one, so no backtick may come from a message."""
    return _one_line(text.replace("`", "'").replace("<", " ").replace(">", " "), most)


def _hangul(texts: list[str]) -> bool:
    joined = "".join(texts)
    return len(re.findall(r"[가-힣]", joined)) > len(re.findall(r"[A-Za-z]", joined))


def _name(f: Finding) -> str:
    words = re.findall(r"[a-z0-9]+", normal(f.title))
    return "-".join(words[:5])[:60].strip("-") or f"{f.kind}-{f.id}"


def _phrases(texts: list[str], most: int = 6) -> list[str]:
    out: list[str] = []
    for t in texts:
        t = _plain(t, 100).replace('"', "'")
        if normal(t) not in [normal(x) for x in out]:
            out.append(t)
    return out[:most]


def _run(s: Step) -> str:
    return f"run `{_plain(s.key, 100)}`"


def common_steps(f: Finding) -> tuple[list[tuple[str, int]], int]:
    """Shell steps and tools seen after at least half of the requests that led to work, in their usual order."""
    worked = [m for m in f.messages if m.did or m.tools]
    seen: Counter = Counter()
    place: dict[str, list[float]] = {}
    for m in worked:
        did = [_run(s) for s in m.did]
        extra = [f"use {_plain(t, 100)}" for t in m.tools if t not in ("Bash", "Read", "Grep", "Glob", "ToolSearch", "TaskCreate", "TaskUpdate", "TodoWrite")]
        for row in (did, extra):
            for name in dict.fromkeys(row):
                seen[name] += 1
                place.setdefault(name, []).append(row.index(name) / len(row))
    rows = [(k, n) for k, n in seen.items() if n >= 2 and n * 2 >= len(worked)]
    return sorted(rows, key=lambda x: (sum(place[x[0]]) / len(place[x[0]]), x[0])), len(worked)


def skill(f: Finding, name: str) -> str:
    found, worked = common_steps(f)
    phrases = _phrases(f.texts)
    title = _plain(f.title, 120).replace('"', "'").rstrip(".")
    description = _one_line(f"{title}. Use this skill whenever the user asks for this in any wording or language, also when they only describe the result. Examples: " + "; ".join(phrases), 1000)
    warn = {_run(s): danger(s.words) for m in f.messages for s in m.did if danger(s.words)}
    out = ["---", f"name: {name}", f"description: {_yaml(description)}", "---", "", f"# {_plain(f.title, 80)}", ""]
    out += [f"Draft by danggol from {f.times} requests in {f.sessions} sessions. Read it, correct it and remove this line.", "", "## Steps", ""]
    if found:
        out += [f"{i}. {k[0].upper()}{k[1:]} (in {n} of {worked})" + (f". This {warn[k]}: ask first." if k in warn else "") for i, (k, n) in enumerate(found, 1)]
    else:
        out += ["TODO: the sessions had no steps in common. Write down how this should be done."]
    later = _said_after(f)
    if later:
        out += ["", "## What the person added or corrected in these requests", ""] + [f"- {t}" for t in later]
    out += ["", "## Done when", "", "TODO: say how to tell that the result is right."]
    return "\n".join(out) + "\n"


def _said_after(f: Finding) -> list[str]:
    return _phrases([c.text for m in f.messages for c in corrections(m.text)], 8)


def _yaml(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def rule(f: Finding) -> str:
    korean = _hangul(f.texts)
    line = (f.theme.rule_ko if korean else f.theme.rule_en) if f.theme else _one_line(f.title, 200)
    return f"- {line}\n"


def _word(w: str) -> str:
    """Quoted for the shell, except plain wildcards and the home folder, which were meant to expand."""
    head, home, rest = w.partition("~/")
    if w == "~" or home and (not head or re.fullmatch(r"[\w-]+=", head)):
        return head.rstrip("~") + '"$HOME"' + ("/" + (_word(rest) if rest else "") if home else "")
    return w if re.fullmatch(r"[\w./*?=:@%+,-]+", w) else shlex.quote(w)


def script(f: Finding) -> str:
    """The steps as they were run. A word that differed between runs becomes a named value to fill in at the top."""
    names: list[tuple[str, list[str]]] = []
    lines = []
    for at in range(len(f.steps[0])):
        runs: list[Step] = [r[at] for r in f.steps]
        usual_length = Counter(len(s.words) for s in runs).most_common(1)[0][0]
        alike = [s for s in runs if len(s.words) == usual_length]
        words = []
        for column in zip(*(s.words for s in alike), strict=True):
            values = list(dict.fromkeys(column))
            if len(values) == 1:
                words.append(_word(values[0]))
            else:
                names.append((f"value{len(names) + 1}", values))
                words.append(f'"${{{names[-1][0]}}}"')
        note = "" if len(alike) == len(runs) else f"  # {len(runs) - len(alike)} of {len(runs)} runs used other options"
        for why in sorted({danger(s.words) for s in runs} - {""}):
            lines.append(f"# WARNING: this {why}.")
        lines.append(" ".join(words) + note)
    out = ["#!/usr/bin/env bash", f"# Draft by danggol: these steps ran in this order {f.times} times in {f.sessions} sessions.",
           "# Not included: what came after a pipe, cd, redirections, sudo, variables set before a step, steps that",
           "# usually only look (ls, cat, sed, find and the like), and a step repeated right after itself.",
           "# Words with a dollar sign, braces or brackets are quoted and will not expand. A star or question mark will.",
           *(["# Some steps can delete things or send something out. They are marked WARNING."] if any(x.startswith("# WARNING") for x in lines) else []),
           *(["# [masked] stands for a secret. Read it from the environment, do not write it here."] if any("[masked]" in x for x in lines) else []),
           "set -euo pipefail", "",
           'echo "This is a draft. Read it, then delete this line and the next." >&2', "exit 1", ""]
    for n, values in names:
        out += [f"# {n} was for example: " + ", ".join(shlex.quote(_one_line(v, 60)) for v in values[:3]), f'{n}="${{{n}:?fill this in}}"']
    return "\n".join(out + ([""] if names else []) + lines) + "\n"


def context(f: Finding) -> str:
    return f.texts[-1].rstrip() + "\n"


def _in(folder: Path, claude: Path) -> bool:
    """Asks the file system, because one folder can be spelled in several ways (.claude and .CLAUDE on a Mac)."""
    claude = claude.expanduser().resolve()
    return any(p == claude or (p.exists() and claude.exists() and os.path.samefile(p, claude)) for p in (folder, *folder.parents))


def write(f: Finding, folder: Path, claude: Path, name: str = "") -> Path:
    """Write the draft into the folder the person named. Never into the Claude folder, never over a file."""
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise DraftError("A name may hold small letters, digits and hyphens, at most 64.")
    target = folder.expanduser().resolve()
    name = name or _name(f)
    path, body = {
        "request": lambda: (target / name / "SKILL.md", skill(f, name)),
        "correction": lambda: (target / f"rule-{f.id}.md", rule(f)),
        "commands": lambda: (target / f"{name}.sh", script(f)),
        "context": lambda: (target / f"context-{f.id}.md", context(f)),
    }[f.kind]()
    if any(_in(path.parent.resolve(), c) for c in (claude, Path.home() / ".claude")):
        raise DraftError("danggol does not write into the Claude folder. Name another folder, read the draft, then move it yourself.")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as out:  # x: fails when the file is there, also for two runs at once
            out.write(body)
    except FileExistsError:
        raise DraftError(f"{path} is already there and was left alone. Name another folder, or use --name.") from None
    return path
