"""Put the four kinds of repetition together, with how often, how widely and at what cost."""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .corrections import Theme, corrections, only_corrections
from .covered import Existing, covering
from .group import THRESHOLD, groups, normal, similar, vectors
from .shell import Step
from .transcripts import History, Message

KINDS = ("request", "correction", "commands", "context")
LONGEST_REQUEST = 600  # longer messages are material, and count as context
SHORTEST_BLOCK = 160
RUN = 8  # words in a row
SMALL_TALK = re.compile(
    r"(?:yes|yep|yeah|ok|okay|sure|thanks?|thank you|go|on|ahead|continue|next|proceed|please|do|it|good|great|perfect|nice|done|and|keep|going|resume|"
    r"응|네|넵|예|웅|ㅇㅇ|ㄱㄱ|ㅇㅋ|오케이|좋아\w*|그래\w*|계속\w*|진행\w*|고마워\w*|감사\w*|해줘|해주세요|부탁\w*|이어서|가자|됐어|끝)"
)


@dataclass
class Finding:
    kind: str
    title: str
    messages: list[Message]  # one for each time
    texts: list[str]  # what was said, or the steps, one for each message
    chars_again: int  # typed or pasted after the first time
    turns_again: int
    theme: Theme | None = None
    steps: list[list[Step]] = field(default_factory=list)
    by: Existing | None = None
    used: int = 0
    number: int = 0

    @property
    def times(self) -> int:
        return len(self.messages)

    @property
    def sessions(self) -> int:
        return len({m.session for m in self.messages})

    @property
    def days(self) -> int:
        return len({m.day for m in self.messages if m.day})

    @property
    def id(self) -> str:
        """Stays the same while the first occurrence does, unlike the number."""
        theme = f"|{self.theme.key}" if self.theme else ""  # one sentence can hold two instructions
        return hashlib.sha256(f"{self.kind}|{self.messages[0].session}|{self.texts[0]}{theme}".encode()).hexdigest()[:6]


def _typical(texts: list[str]) -> str:
    """The wording closest to all the others. The shorter one on a tie."""
    vs = vectors(texts)
    everything: dict[str, float] = defaultdict(float)
    for v in vs:
        for g, x in v.items():
            everything[g] += x
    total = [similar(v, everything) for v in vs]
    return texts[min(range(len(texts)), key=lambda i: (-round(total[i], 6), len(texts[i]), i))]


def _again(texts: list[str]) -> int:
    return sum(len(t) for t in texts[1:])


def is_request(text: str) -> bool:
    words = normal(text).split()
    return bool(words) and len("".join(words)) >= 4 and len(text) <= LONGEST_REQUEST and not all(SMALL_TALK.fullmatch(w) for w in words)


def find_requests(h: History, threshold: float) -> list[Finding]:
    ms = [m for m in h.messages if is_request(m.text) and not only_corrections(m.text)]
    out = []
    for g in groups([m.text for m in ms], threshold):
        texts = [ms[i].text for i in g]
        out.append(Finding("request", _typical(texts), [ms[i] for i in g], texts, _again(texts), len(g) - 1))
    return out


def find_corrections(h: History, threshold: float) -> list[Finding]:
    by_theme: dict[str, list[tuple[Message, str, Theme]]] = defaultdict(list)
    rest: list[tuple[Message, str]] = []
    for m in h.messages:
        if len(m.text) > 4 * LONGEST_REQUEST:
            continue  # a long document may hold rules that are not meant for the agent
        for c in corrections(m.text):
            if c.theme:
                by_theme[c.theme.key].append((m, c.text, c.theme))
            else:
                rest.append((m, c.text))
    out = []
    for key, rows in by_theme.items():
        out.append(_correction(key, [r[0] for r in rows], [r[1] for r in rows], rows[0][2]))
    for g in groups([t for _, t in rest], threshold):
        first = {}  # one for each message
        for i in g:
            first.setdefault(id(rest[i][0]), i)
        texts = [rest[i][1] for i in first.values()]
        out.append(_correction(_typical(texts), [rest[i][0] for i in first.values()], texts, None))
    return out


def _correction(title: str, ms: list[Message], texts: list[str], theme: Theme | None) -> Finding:
    # Said together with a request it costs typing. Said alone after an answer it costs a turn as well.
    turns = sum(m.after_reply and only_corrections(m.text) for m in ms)
    return Finding("correction", title, ms, texts, _again(texts), turns, theme)


def find_commands(h: History, min_sessions: int) -> list[Finding]:
    """Runs of three to eight shell steps that come in the same order in several sessions."""
    seen: dict[tuple[str, ...], list[tuple[Message, list[Step]]]] = defaultdict(list)
    for m in h.messages:
        did = [s for i, s in enumerate(m.did) if i == 0 or s.key != m.did[i - 1].key]
        for n in range(3, 9):
            last: dict[tuple[str, ...], int] = {}
            for i in range(len(did) - n + 1):
                run = did[i : i + n]
                keys = tuple(s.key for s in run)
                if len(set(keys)) >= 3 and i >= last.get(keys, 0):  # runs may not overlap themselves
                    last[keys] = i + n
                    seen[keys].append((m, run))
    wide = {k: v for k, v in seen.items() if len({m.session for m, _ in v}) >= min_sessions}

    def inside(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
        return any(b[i : i + len(a)] == a for i in range(len(b) - len(a) + 1))

    kept: list[tuple[str, ...]] = []
    for k in sorted(wide, key=lambda k: (-len(k), -len(wide[k]), k)):
        reach = {m.session for m, _ in wide[k]}
        # A part of a longer run is worth its own line only if it reaches more sessions.
        if not any(inside(k, b) and reach <= {m.session for m, _ in wide[b]} for b in kept):
            kept.append(k)
    # Of runs made of mostly the same steps, the most widespread one stands for the others.
    shown: list[tuple[str, ...]] = []
    for k in sorted(kept, key=lambda k: (-len({m.session for m, _ in wide[k]}), -len(k), -len(wide[k]), k)):
        if all(len(set(k) & set(b)) * 2 <= min(len(set(k)), len(set(b))) for b in shown):
            shown.append(k)
    out = []
    for k in shown:
        rows = wide[k]
        out.append(Finding("commands", ", then ".join(k), [m for m, _ in rows], ["\n".join(" ".join(s.words) for s in r) for _, r in rows], 0, 0, steps=[r for _, r in rows]))
    return out


def _runs(text: str) -> set[str]:
    words = text.split()
    return {" ".join(words[i : i + RUN]) for i in range(max(1, len(words) - RUN + 1))}


def find_context(h: History) -> list[Finding]:
    """Blocks of text given more than once. Two are the same when half of the shorter one is in the other, eight words in a row at a time."""
    blocks: list[tuple[Message, str]] = []
    for m in h.messages:
        parts = list(m.pasted)
        if len(m.text) > LONGEST_REQUEST:
            parts.append(m.text)
        else:
            parts += [p.strip() for p in re.split(r"\n\s*\n", m.text) if len(p.strip()) >= SHORTEST_BLOCK and "\n" in p.strip()]
        blocks += [(m, p) for p in parts if len(p) >= SHORTEST_BLOCK]
    runs = [_runs(b) for _, b in blocks]
    index: dict[str, list[int]] = defaultdict(list)
    group: list[list[int]] = []
    home: dict[int, int] = {}
    for i, r in enumerate(runs):
        shared: Counter = Counter()
        for x in r:
            for j in index[x]:
                shared[j] += 1
        # Compared with the first block of each group only, so that a chain of small changes cannot join unlike texts.
        heads = [(n / min(len(r), len(runs[j])), -j) for j, n in shared.items() if n / min(len(r), len(runs[j])) >= 0.5]
        if heads:
            home[i] = home[-max(heads)[1]]
            group[home[i]].append(i)
            continue
        home[i] = len(group)
        group.append([i])
        for x in r:
            index[x].append(i)
    out = []
    for g in group:
        first = {}
        for i in g:
            first.setdefault(id(blocks[i][0]), i)
        texts = [blocks[i][1] for i in first.values()]
        out.append(Finding("context", " ".join(texts[0].split()), [blocks[i][0] for i in first.values()], texts, _again(texts), 0))
    return out


def find(h: History, known: list[Existing] = (), min_sessions: int = 3, threshold: float = THRESHOLD) -> list[Finding]:
    """Everything repeated in at least min_sessions sessions, most widespread first within each kind."""
    all_found = {
        "request": find_requests(h, threshold),
        "correction": find_corrections(h, threshold),
        "commands": find_commands(h, min_sessions),
        "context": find_context(h),
    }
    out = []
    for kind in KINDS:
        rows = [f for f in all_found[kind] if f.sessions >= min_sessions]
        out += sorted(rows, key=lambda f: (-f.sessions, -f.times, -f.chars_again, f.title))
    for n, f in enumerate(out, 1):
        f.number = n
        if f.kind == "request":
            f.by = covering(f.texts, list(known), ("skill", "command"))
        elif f.kind == "correction":
            f.by = covering(f.texts, list(known), ("rule",), f.theme)
        if f.by and f.by.kind != "rule":
            f.used = sum(n for name, n in h.used.items() if name.split(":")[-1] == f.by.name)
    return out
