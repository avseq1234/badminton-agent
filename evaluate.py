#!/usr/bin/env python3
"""Score games.py tables against the saved answers.

    python3 evaluate.py                          # output/*-li-mi.md against eval/answers-*.json
    python3 evaluate.py --tables some/folder

The answers are a model consensus (see "source" in each file), not a person's check.
"""

import argparse
import json
import re
from pathlib import Path

import games


def read_table(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [re.sub(r"\\(.)", r"\1", c).strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        if len(cells) == 9 and re.match(r"\d\d:\d\d-", cells[0]):
            start, end = cells[0].split("-", 1)
            levels, _ = games.read_levels(cells[2])
            # One text sent by several organizers is one row in the table and one answer for each of them.
            first, _, others = cells[4].partition(" (also: ")
            for organizer in [first, *(others.removesuffix(")").split("; ") if others else [])]:
                rows.append({"organizer": organizer, "start": start, "end": end if re.fullmatch(r"\d\d:\d\d", end) else "",
                             "venue": cells[1], "level": cells[2], "levels": levels, "fee": cells[3], "check": cells[6]})
    return rows


def same_venue(a, b):
    a, b = (set(games.venue_key(v).split()) for v in (a, b))
    return a <= b or b <= a


def amounts(fee):
    # "(3h)" and "2 hours" say how long the game is, not what it costs.
    return {float(n) for n in re.findall(r"\d+(?:\.\d+)?(?![\d.]|\s*(?:h|hrs?|hours?)\b)", fee)}


def score(rows, answers, wanted):
    """Problems as (kind, answer or None, row or None). Rows are paired one to one, best match first."""
    answers = [a for a in answers if set(a["levels"]) & set(wanted)]
    pairs = []
    for i, a in enumerate(answers):
        for j, r in enumerate(rows):
            if (a["organizer"], a["start"]) == (r["organizer"], r["start"]) and same_venue(a["venue"], r["venue"]):
                fits = (a["unclear"] or a["end"] == r["end"], a["levels"] == r["levels"], amounts(a["fee"]) == amounts(r["fee"]))
                pairs.append((-sum(fits), not fits[0], i, j))
    used_a, used_r, problems, right = {}, set(), [], 0
    for _, _, i, j in sorted(pairs):
        if i not in used_a and j not in used_r:
            used_a[i] = j
            used_r.add(j)
    for i, a in enumerate(answers):
        if i not in used_a:
            problems.append(("missed", a, None))
            continue
        r = rows[used_a[i]]
        wrong = [] if a["levels"] == r["levels"] else ["level"]
        if not a["unclear"]:
            wrong += ["end"] * (a["end"] != r["end"]) + ["fee"] * (amounts(a["fee"]) != amounts(r["fee"]))
        problems += [(kind, a, r) for kind in wrong]
        right += not wrong
    for j, r in enumerate(rows):
        if j not in used_r:
            # Several readings of a post that gives no end time are not mistakes.
            unclear = any(a["unclear"] and (a["organizer"], a["start"]) == (r["organizer"], r["start"]) for a in answers)
            problems.append(("unclear" if unclear else "extra", None, r))
    return len(answers), len(used_a), right, problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tables", type=Path, default=games.ROOT / "output")
    parser.add_argument("--answers", type=Path, default=games.ROOT / "eval", help="folder with answers-*.json")
    parser.add_argument("--level", type=games.parse_levels, default=["LI", "MI"])
    args = parser.parse_args()
    for path in sorted(args.answers.glob("answers-*.json")):
        key = json.loads(path.read_text(encoding="utf-8"))
        table = args.tables / f"{key['date']}-{'-'.join(args.level).lower()}.md"
        if not table.is_file():
            print(f"{key['date']}: no table {table}")
            continue
        total, found, right, problems = score(read_table(table), key["games"], args.level)
        extra = sum(kind == "extra" for kind, _, _ in problems)
        print(f"{key['date']}: found {found}/{total}, all fields right {right}/{total}, extra {extra}")
        for kind, a, r in problems:
            show = lambda g: f"{g['start']}-{g['end']} {g['venue']} | {g['level']} | {g['fee'] or '-'}"
            print(f"  {kind:7} {(a or r)['organizer']}: " + " -> ".join(filter(None, [a and "answer " + show(a), r and "table " + show(r) + (f" ({r['check']})" if r["check"] else "")])))


if __name__ == "__main__":
    main()
