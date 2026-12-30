"""What is already written down: skills, commands and rule files."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .corrections import Theme
from .group import pieces, vectors

# Share of what a group has in common that must appear in a skill's name and description.
# Chosen by the same rule as the grouping threshold: examples/choose_coverage.py.
COVERED = 0.85


@dataclass(frozen=True)
class Existing:
    kind: str  # skill, command or rule
    name: str
    text: str
    where: str


def _head(text: str) -> dict[str, str]:
    """The name and description of a SKILL.md or command file. Enough YAML for that, no more."""
    m = re.match(r"\ufeff?---\s*\n(.*?)\n---", text, re.S)
    out: dict[str, str] = {}
    key = ""
    for line in m[1].split("\n") if m else []:
        if k := re.match(r"([\w-]+):\s*(.*)", line):
            key = k[1]
            out[key] = "" if re.fullmatch(r"[>|][+-]?", k[2]) else k[2].strip().strip("\"'")
        elif key and line.startswith((" ", "\t")):
            out[key] = f"{out[key]} {line.strip()}".strip()
    return out


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _files(folder: Path, name: str) -> list[Path]:
    """Below a folder at any depth. Skills are often links to folders kept elsewhere, and rglob does not follow links."""
    if not folder.is_dir():
        return []
    found = {*folder.rglob(name), *folder.glob(f"*/{name}")}
    return sorted(p for p in found if "marketplaces" not in p.relative_to(folder).parts)  # a catalogue, not what is installed


def _with_parents(folders: Iterable[str]) -> list[Path]:
    """Claude Code also reads the rule files above the folder it runs in."""
    home = Path.home()
    out = set()
    for f in map(Path, folders):
        if f.is_absolute():
            out |= {f, *(p for p in f.parents if p != home and p not in home.parents)}
    return sorted(out, key=lambda p: (-len(p.parts), p))


def existing(claude: Path, folders: Iterable[str] = ()) -> list[Existing]:
    """Skills, commands and rules for this person and for the folders the sessions ran in."""
    roots = [(claude, "~/.claude")] + [(f / ".claude", f"{f.name}/.claude") for f in _with_parents(folders)]
    out: dict[tuple[str, str], Existing] = {}
    for root, label in roots:
        for sub in ("skills", "plugins"):
            for p in _files(root / sub, "SKILL.md"):
                h = _head(_read(p))
                name = h.get("name") or p.parent.name
                out.setdefault(("skill", name), Existing("skill", name, f"{name.replace('-', ' ')} {h.get('description', '')} {h.get('when_to_use', '')}", f"{label}/{sub}"))
        for p in _files(root / "commands", "*.md"):
            body = _read(p)
            text = _head(body).get("description") or body[:500]
            out.setdefault(("command", p.stem), Existing("command", p.stem, f"{p.stem.replace('-', ' ')} {text}", f"{label}/commands"))
        files = [root / "CLAUDE.md", *_files(root / "rules", "*.md")]
        if root != claude:
            files += [root.parent / n for n in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")]
        for p in files:
            for n, line in enumerate(_read(p).split("\n"), 1):
                line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
                if len(line) >= 4 and not line.startswith(("#", "```", "|", "@")):
                    folder = label if p.parent != root.parent or root == claude else root.parent.name
                    out.setdefault(("rule", f"{p}:{n}"), Existing("rule", f"{p.name}:{n}", line, folder))
    return list(out.values())


@cache
def _pieces(text: str) -> frozenset[str]:
    return frozenset(pieces(text))


def best_match(texts: list[str], options: list[Existing]) -> tuple[float, Existing | None]:
    """The entry that holds most of what the texts have in common. Letter runs found in many entries weigh less."""
    vs = vectors(texts)
    count: Counter = Counter(g for v in vs for g in v)
    common = {g: sum(v.get(g, 0.0) for v in vs) for g, n in count.items() if 2 * n >= len(texts)}
    have = [_pieces(e.text) for e in options]
    spread = {g: sum(g in h for h in have) for g in common}
    weight = {g: x * (math.log((1 + len(options)) / (1 + spread[g])) + 1) for g, x in common.items()}
    total = sum(weight.values())
    if not total or not options:
        return 0.0, None
    shares = [sum(x for g, x in weight.items() if g in h) / total for h in have]
    at = max(range(len(options)), key=lambda i: (shares[i], -i))
    return shares[at], options[at]


def covering(texts: list[str], known: list[Existing], kinds: tuple[str, ...], theme: Theme | None = None) -> Existing | None:
    """The best match among what exists, or None."""
    options = [e for e in known if e.kind in kinds]
    if theme:
        return next((e for e in options if theme.topic.search(e.text)), None)
    score, found = best_match(texts, options)
    return found if score >= COVERED else None
