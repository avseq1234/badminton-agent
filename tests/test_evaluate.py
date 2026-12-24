import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import evaluate


def game(start="18:00", end="20:00", venue="Jurong East SH", levels=("LI",), fee="$8", organizer="A", **more):
    return {"organizer": organizer, "start": start, "end": end, "venue": venue, "level": "/".join(levels),
            "levels": list(levels), "fee": fee, "check": "", "unclear": not end, **more}


class ScoreTests(unittest.TestCase):
    def kinds(self, rows, answers):
        total, found, right, problems = evaluate.score(rows, answers, ["LI", "MI"])
        return total, found, right, sorted(p[0] for p in problems)

    def test_same_game_with_other_wording_is_right(self):
        self.assertEqual(self.kinds([game(venue="Jurong East Sports Hall", fee="$8.0/pax")], [game()]), (1, 1, 1, []))

    def test_game_length_is_not_a_price(self):
        self.assertEqual(evaluate.amounts("$8.5 female / $10.5 male (3h)"), {8.5, 10.5})
        self.assertEqual(evaluate.amounts("2 hours: $12"), {12.0})

    def test_combined_organizers_count_for_each(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.md"
            path.write_text("| 18:00-20:00 | Hougang CC | LI | $8 | Bob (B) (also: Roy; Zed (x)) |  |  | 6-8pm | 10-11 09:00 |\n", encoding="utf-8")
            self.assertEqual([r["organizer"] for r in evaluate.read_table(path)], ["Bob (B)", "Roy", "Zed (x)"])

    def test_missed_extra_and_wrong_venue(self):
        self.assertEqual(self.kinds([game(venue="OCBC Arena")], [game()]), (1, 0, 0, ["extra", "missed"]))

    def test_wrong_fields(self):
        self.assertEqual(self.kinds([game(end="21:00", levels=("HB", "LI"), fee="$9")], [game()]), (1, 1, 0, ["end", "fee", "level"]))

    def test_duplicate_row_is_extra_and_best_row_is_paired(self):
        self.assertEqual(self.kinds([game(levels=("HB", "LI")), game()], [game()]), (1, 1, 1, ["extra"]))

    def test_other_levels_are_not_counted_and_unclear_end_is_lenient(self):
        rows = [game(end="20:00"), game(end="21:00")]
        self.assertEqual(self.kinds(rows, [game(end=""), game(start="09:00", levels=("HB",))]), (1, 1, 1, ["unclear"]))


if __name__ == "__main__":
    unittest.main()
