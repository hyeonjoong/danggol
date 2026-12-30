"""Group short texts that ask for the same thing. Plain Python, no model, Korean and English."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict

SIZES = (2, 3, 4)
# Chosen by examples/choose_threshold.py, not by hand. See docs/planning.ko.md.
THRESHOLD = 0.28


def normal(text: str) -> str:
    """Drop what differs from one time to the next: links, paths, code, numbers."""
    text = unicodedata.normalize("NFC", text).lower()
    text = re.sub(r"```.*?(?:```|\Z)", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"(?<!\w)[~.]?/?(?:[\w.-]+/)+[\w.-]*", " ", text)
    text = re.sub(r"\b[\w-]+\.[a-z]{1,5}\b(?=[^\w]|$|[가-힣])", " ", text)
    text = re.sub(r"\d+", " ", text)
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def pieces(text: str) -> Counter:
    """Runs of two to four characters inside each word, with the word edges marked."""
    out: Counter = Counter()
    for word in normal(text).split():
        w = f" {word} "
        for n in SIZES:
            out.update(w[i : i + n] for i in range(len(w) - n + 1))
    return out


def vectors(texts: list[str]) -> list[dict[str, float]]:
    counts = [pieces(t) for t in texts]
    seen: Counter = Counter()
    for c in counts:
        seen.update(c.keys())
    out = []
    for c in counts:
        v = {g: (1 + math.log(k)) * (math.log((1 + len(texts)) / (1 + seen[g])) + 1) for g, k in c.items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1.0
        out.append({g: x / size for g, x in v.items()})
    return out


def similar(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b[g] for g, x in a.items() if g in b)


def added(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    out = dict(a)
    for g, x in b.items():
        out[g] = out.get(g, 0.0) + x
    return out


def groups(texts: list[str], threshold: float = THRESHOLD) -> list[list[int]]:
    """Average linkage: the closest pairs join first, and two groups join only while their members are alike on average."""
    first: dict[str, int] = {}
    same: dict[int, list[int]] = defaultdict(list)  # identical texts are one point, which keeps long histories quick
    for i, t in enumerate(texts):
        n = normal(t)
        if n:
            same[first.setdefault(n, i)].append(i)
    heads = list(same)
    vs = vectors([texts[i] for i in heads])
    index: dict[str, list[tuple[int, float]]] = defaultdict(list)
    pairs = []
    for i, v in enumerate(vs):
        score: dict[int, float] = defaultdict(float)
        for g, x in v.items():
            for j, y in index[g]:
                score[j] += x * y
            index[g].append((i, x))
        pairs += [(-s, j, i) for j, s in score.items() if s >= threshold]
    pairs.sort()
    where = list(range(len(heads)))
    member = {i: [i] for i in where}
    total = {i: v for i, v in enumerate(vs)}  # sum of the vectors in a group: the product of two sums is the sum over all pairs
    apart: set[tuple[int, int, int]] = set()  # compared before, and neither group has grown since
    for _, i, j in pairs:
        a, b = where[i], where[j]
        now = (min(a, b), max(a, b), len(member[a]) + len(member[b]))
        if a == b or now in apart:
            continue
        both = len(member[a]) * len(member[b])
        if both == 1 or similar(total[a], total[b]) / both >= threshold:
            for y in member[b]:
                where[y] = a
            member[a] += member.pop(b)
            total[a] = added(total[a], total.pop(b))
        else:
            apart.add(now)
    return sorted((sorted(i for x in m for i in same[heads[x]]) for m in member.values()), key=lambda g: (-len(g), g[0]))


def pair_scores(found: list[list[int]], labels: list[str]) -> tuple[float, float]:
    """Precision and recall over pairs: of the pairs put together, how many belong together, and the other way round."""
    together = {(a, b) for g in found for a in g for b in g if a < b}
    right = {(i, j) for i in range(len(labels)) for j in range(i + 1, len(labels)) if labels[i] and labels[i] == labels[j]}
    hit = len(together & right)
    return (hit / len(together) if together else 1.0), (hit / len(right) if right else 1.0)
