"""How the grouping threshold was chosen, and how well it does on topics it was not chosen on.

Rule, fixed before looking at the held-out half: among thresholds whose pair precision on the tuning topics is at
least 0.95, take the one with the highest recall, and the higher threshold on a tie. A wrong merge produces a skill
draft about two different things, a missed one only a lower count, so precision comes first.
"""

import json
from pathlib import Path

from danggol.group import THRESHOLD, groups, pair_scores

PRECISION = 0.95


def main() -> float:
    data = json.loads(Path(__file__).with_name("labelled.json").read_text(encoding="utf-8"))
    rows = []
    for n in range(10, 61, 2):
        t = n / 100
        found = groups([x[1] for x in data["tune"]], t)
        p, r = pair_scores(found, [x[0] for x in data["tune"]])
        rows.append((t, p, r))
    print("threshold  precision  recall   (tuning topics)")
    for t, p, r in rows:
        print(f"{t:9.2f}  {p:9.2f}  {r:6.2f}")
    best = max((x for x in rows if x[1] >= PRECISION), key=lambda x: (x[2], x[0]))[0]
    print(f"\nchosen: {best:.2f}, in the code: {THRESHOLD:.2f}")
    p, r = pair_scores(groups([x[1] for x in data["held_out"]], best), [x[0] for x in data["held_out"]])
    print(f"held-out topics: precision {p:.2f}, recall {r:.2f}")
    exact_p, exact_r = pair_scores(groups([x[1] for x in data["held_out"]], 0.999), [x[0] for x in data["held_out"]])
    print(f"same-wording matching on the same topics: precision {exact_p:.2f}, recall {exact_r:.2f}")
    return best


if __name__ == "__main__":
    main()
