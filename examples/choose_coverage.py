"""How the limit for "a skill seems to cover it" was chosen: the same rule and the same halves as choose_threshold.py."""

import json
from collections import defaultdict
from pathlib import Path

from danggol.covered import COVERED, Existing, best_match

PRECISION = 0.95


def scores(half: str) -> list[tuple[float, bool, bool]]:
    """For each group: the best score, whether the best skill is the right one, and whether a right one exists."""
    here = Path(__file__).parent
    data = json.loads((here / "skills.json").read_text(encoding="utf-8"))
    known = [Existing("skill", n, f"{n.replace('-', ' ')} {d}", "") for n, d in data["skills"].items()]
    texts = defaultdict(list)
    for label, text in json.loads((here / "labelled.json").read_text(encoding="utf-8"))[half]:
        texts[label or text].append(text)
    out = []
    for label, group in texts.items():
        right = data["covers"][half].get(label)
        score, skill = best_match(group, known)
        out.append((score, skill is not None and skill.name == right, right is not None))
    return out


def judge(rows: list[tuple[float, bool, bool]], limit: float) -> tuple[float, float]:
    said = [ok for s, ok, _ in rows if s >= limit]
    return (sum(said) / len(said) if said else 1.0), sum(said) / sum(exists for _, _, exists in rows)


def main() -> float:
    tune, rest = scores("tune"), scores("held_out")
    rows = [(n / 100, *judge(tune, n / 100)) for n in range(10, 96, 5)]
    print("limit  precision  recall   (tuning groups)")
    for t, p, r in rows:
        print(f"{t:5.2f}  {p:9.2f}  {r:6.2f}")
    best = max((x for x in rows if x[1] >= PRECISION), key=lambda x: (x[2], x[0]))[0]
    p, r = judge(rest, best)
    print(f"\nchosen: {best:.2f}, in the code: {COVERED:.2f}\nheld-out groups: precision {p:.2f}, recall {r:.2f}, {len(rest)} groups, {sum(x[2] for x in rest)} with a skill")
    return best


if __name__ == "__main__":
    main()
