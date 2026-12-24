import sys
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import games
from games import Post

DAY = date(2026, 10, 15)
TEXT = "Venue: Hougang CC\nDate: 15 Oct\nTime: 3.30 pm to 5.30 pm\nLevel: HB / HB-LI\n$9/pax PM 9123 4567"


def post(id=1, organizer="Roy", day=11, hour=9, text=TEXT):
    return Post(id, organizer, datetime(2026, 10, day, hour), text)


def row(**changes):
    return {"post": 1, "start": "15:30", "end": "17:30", "venue": "Hougang CC", "levels": ["HB"], "and_above": False,
            "level_text": "HB / HB-LI", "fee": "$9/pax", "slots": "", "full": False, "notes": "",
            "quote": "Time: 3.30 pm to 5.30 pm", **changes}


class GamesTests(unittest.TestCase):
    def test_levels(self):
        cases = {"HB-LI": "HB LI", "HB ~ LI": "HB LI", "HB to LI": "HB LI", "MB-MI (separate courts)": "MB HB LI MI",
                 "HB+/- / HB-LI": "HB LI", "HB+/-": "HB", "Mb-Hb,Hb ,Li Mi": "MB HB LI MI", "LI or MI": "LI MI",
                 "MB, HB, LI, LI ++": "MB HB LI", "Low Intermediate": "LI", "high beginner to low intermediate": "HB LI",
                 "intermediate": "MI", "Female: MB-LI / Male: HB-LI": "MB HB LI", "HB, HB+, HB-Li, Li-Mi": "HB LI MI",
                 "HB - LI, MI or HI also welcome": "HB LI MI HI", "hi all": "HI", "Friendly": "", "All Levels": "LB MB HB LI MI HI",
                 "Hb -Li (Strictly No MB/Mb+)": "HB LI", "MB to HB only, strictly no LI": "MB HB",
                 "HB to LI (strictly no beginner)": "HB LI", "MBHB;HBLI": "MB HB LI", "HBLI": "HB LI"}
        for text, expected in cases.items():
            self.assertEqual(games.read_levels(text), (expected.split(), False), text)
        self.assertEqual(games.read_levels("LI & above"), (["LI"], True))
        self.assertEqual(games.read_levels("low intermediate and above"), (["LI"], True))

    def test_open_from_lower_level_is_separate(self):
        made = {t: games.to_game(row(level_text=t), post()) for t in ("LI & above", "MB & above", "HB-LI", "HB", "HI", "Friendly")}
        made["Friendly"].levels = []
        chosen, lower, unknown = games.split_by_level(list(made.values()), ["LI", "MI"])
        self.assertEqual([g.level_text for g in chosen], ["LI & above", "HB-LI"])
        self.assertEqual([g.level_text for g in lower], ["MB & above"])
        self.assertEqual([g.level_text for g in unknown], ["Friendly"])

    def test_private_details_are_masked_but_venues_stay(self):
        text = games.mask("PM @some_user or 9123 4567, +65 81234567, wa.me/6591234567 https://x.co/a at Sbh@Geylang @GEYLANG 15/10 730pm - 930pm $10")
        for secret in ("some_user", "9123", "8123", "wa.me", "x.co"):
            self.assertNotIn(secret, text)
        self.assertIn("Sbh@Geylang @GEYLANG 15/10 730pm - 930pm $10", text)
        self.assertNotIn("9123", games.prompt([post()], DAY))

    def test_rows_are_checked_against_the_post(self):
        self.assertEqual(games.to_game(row(), post()).warnings, [])
        for change, warning in (({"quote": "Time: 8pm"}, "quote not in post"), ({"start": "19:00"}, "time not in quote"),
                                ({"end": "18:30"}, "end time inferred"),
                                ({"venue": "OCBC Arena"}, "venue not in post"), ({"fee": "$12"}, "fee not in post"),
                                ({"venue": ""}, "no venue"), ({"levels": [], "level_text": ""}, "no level")):
            self.assertIn(warning, games.to_game(row(**change), post()).warnings, change)
        self.assertIsNone(games.to_game(row(start="evening"), post()))
        for clock, text in (("19:30", "730pm - 930pm"), ("20:00", "8-10pm"), ("00:30", "12.30am"), ("20:00", "2000-2200")):
            self.assertTrue(games.hour_in(clock, text), text)
        self.assertFalse(games.hour_in("19:30", "830pm - 1030pm"))

    def test_merge_keeps_newest_and_flags_dropped_games(self):
        old, new = post(day=9), post(day=11)
        made = [games.to_game(row(), old), games.to_game(row(venue="Hougang Community Club", slots="1 slots"), new),
                games.to_game(row(start="20:00", quote="x"), old), games.to_game(row(level_text="", levels=[]), old),
                games.to_game(row(), post(organizer="Bob"))]
        result = games.merge(made)
        self.assertEqual([(g.organizer, g.start) for g in result], [("Bob", "15:30"), ("Roy", "15:30"), ("Roy", "20:00")])
        self.assertEqual(result[1].slots, "1 slots")
        self.assertIn("only in an older post", result[2].warnings)

    def test_edited_level_is_one_game_but_two_levels_in_one_post_stay(self):
        old = [games.to_game(row(level_text="LI"), post(day=9))]
        new = [games.to_game(row(level_text=t), post(day=11)) for t in ("HB-LI", "MI")]
        result = games.merge(old + new[:1])
        self.assertEqual([(g.level_text, g.warnings) for g in result], [("HB-LI", ["older post says LI"])])
        self.assertEqual(sorted(g.level_text for g in games.merge(new)), ["HB-LI", "MI"])

    def test_fee_matches_the_length_of_the_game(self):
        text = "15 Oct\n9am-12pm\n9am-11am\n💎$ 6 👩🏻‍🦰 $7.50 👦🏻 (2h)\n💎$8.5 👩🏻‍🦰 $10.5 👦🏻 (3h)\nLevel: LI"
        fee = lambda end, value, body=text: games.to_game(row(start="09:00", end=end, fee=value, quote="9am-12pm"), post(text=body))
        self.assertEqual(fee("12:00", "$7.50 men / $6 women").fee, "$8.5 women / $10.5 men")
        self.assertEqual(fee("11:00", "$7.50 men / $6 women").fee, "$7.50 men / $6 women")
        self.assertEqual(fee("12:00", "$9").fee, "$9")
        split = "3 hours🙎‍♂️- $10\n3 hours 🙎‍♀️- $9\n\n2 hours 🙎‍♂️- $8\n2 hours 🙎‍♀️- $7"
        self.assertEqual(fee("12:00", "$8", split).fee, "$10 men / $9 women")
        far = "A\n2h $6\n3h $8\n\n\nB\n2h $7\n3h $9"
        self.assertIn("fee may be for another length", fee("12:00", "$7", far).warnings)

    def test_price_list_follows_the_list_of_lengths(self):
        text = "15 Oct\n8pm-10pm\nMB-HB: $11.5/$16 | HB-LI: $12/$17 (2hrs/3hrs)"
        fee = lambda end: games.to_game(row(start="20:00", end=end, fee="$12/$17", quote="8pm-10pm"), post(text=text)).fee
        self.assertEqual((fee("22:00"), fee("23:00"), fee("21:00")), ("$12", "$17", "$12/$17"))
        text = text.replace("2hrs/3hrs", "2/3 hours")
        self.assertEqual((fee("22:00"), fee("23:00")), ("$12", "$17"))

    def test_time_lines(self):
        for line, expected in {"🕓 6-8pm": ("18:00", "20:00"), "• 11am-1pm*": ("11:00", "13:00"), "11-1pm": ("11:00", "13:00"),
                               "7.30-9.30pm": ("19:30", "21:30"), "730pm - 930pm": ("19:30", "21:30"), "10pm to 12am": ("22:00", "00:00"),
                               "8-10pm $9": None, "8-10": None, "15/10": None}.items():
            self.assertEqual(games.time_line(line), expected, line)

    def test_skipped_time_line_is_added_for_the_right_date_only(self):
        text = "📅 14 Oct\n🕓 5-7pm\n🕓 8-10pm\n⚖ LI\n\n📅 15 Oct (Thu)\n🕓 6-8pm\n🕓 8-10pm\n⚖ HB-LI\n\n📅 16 Oct\n🕓 7-9pm\n🕓 8-10pm"
        found = [row(start="20:00", end="22:00", venue="", level_text="HB-LI", fee="", quote="🕓 8-10pm")]
        result = games.extract([post(text=text)], DAY, lambda prompt: {"sessions": found})
        self.assertEqual([(g.start, g.end, g.level_text) for g in result], [("20:00", "22:00", "HB-LI"), ("18:00", "20:00", "HB-LI")])
        self.assertIn("added by program", result[1].warnings[0])

    def test_venue_typo_is_the_same_place(self):
        for a, b, same in (("Hearbeat@Bedok", "Heartbeat @ Bedok", True), ("Bedok Heartbeat", "Heartbeat Bedok", True),
                           ("Jurong East SH", "Jurong West SH", False), ("Clementi Sports Hall", "Clementi SH", True), ("Sengkang", "Hougang", False)):
            self.assertEqual(games.same_place(a, b), same, (a, b))
        made = [games.to_game(row(venue=v), post(day=d)) for v, d in (("Hougang CC", 11), ("Hougagn CC", 9), ("Houggang CC", 10))]
        self.assertEqual(sorted(g.venue for g in games.merge(made)), ["Hougagn CC", "Hougang CC"])

    def test_same_text_from_two_organizers_is_one_row(self):
        other = TEXT + "\nCome early"
        made = [games.to_game(row(), post(organizer=o, text=t)) for o, t in (("Bob", TEXT), ("Roy", TEXT.replace("9123", "8123")), ("Zed", other))]
        result = games.combine(games.merge(made))
        self.assertEqual([(g.organizer, g.also) for g in result], [("Bob", ["Roy"]), ("Zed", [])])
        self.assertEqual([g.warnings for g in result], [["maybe the same game as Zed"], ["maybe the same game as Bob"]])
        self.assertIn("Bob (also: Roy)", games.markdown(result, "T"))

    def test_tournament_needs_an_entry_fee_or_prizes(self):
        for extra, expected in (("\nDOUBLES TOURNAMENT\n$55 per pair", True), ("\nCoach, tournament player", False), ("", False)):
            game = games.to_game(row(), post(text=TEXT + extra))
            self.assertEqual(game.tournament, expected)
        self.assertNotIn("## Tournaments", games.markdown([game], "T"))
        self.assertIn("## Tournaments", games.markdown([], "T", [game]))

    def test_a_post_the_model_passed_over_is_asked_again(self):
        posts = [post(id=1, text="15 Oct, FRIDAY\n8-10pm\nLI"), post(id=2, text="Stringing $20, 15 Oct"), post(id=3, text="16 Oct\n8-10pm")]
        calls = []

        def ask(prompt):
            calls.append(prompt)
            return {"sessions": [row(quote="8-10pm", start="20:00", end="22:00")] if len(calls) == 2 else []}
        self.assertEqual([g.start for g in games.extract(posts, DAY, ask)], ["20:00"])
        self.assertEqual(len(calls), 2)
        self.assertNotIn("Stringing", calls[1])
        self.assertNotIn("16 Oct\\n", calls[1])

    def test_same_text_on_one_day_is_read_once(self):
        posts = [post(id=1), post(id=2), post(id=3, day=10), post(id=4, organizer="Bob")]
        self.assertEqual([p.id for p in games.recent(posts, DAY)], [1, 3, 4])

    def test_extract_batches_and_ignores_foreign_rows(self):
        posts = [post(id=i) for i in range(1, games.BATCH + 3)]
        calls = []

        def ask(prompt):
            calls.append(prompt)
            return {"sessions": [row(post=99), "junk", row(post=1 if '"post": 1,' in prompt else games.BATCH + 1)]}
        self.assertEqual(len(games.extract(posts, DAY, ask)), 2)
        self.assertEqual(len(calls), 3)  # two batches, then the posts that gave nothing
        with self.assertRaises(games.GamesError):
            games.extract(posts, DAY, lambda prompt: {})

    def test_raw_posts_and_age(self):
        raw = ("Found 2 matches\n\n1. [🏸 Group [SG]] A (x) at 2026-10-11 20:42 (LI level mention)\nline\n1. not a post\n\n"
               "2. [G] B at 2026-05-13 14:05 (MI level mention)\nold")
        posts = games.parse_raw(raw)
        self.assertEqual([(p.organizer, p.text) for p in posts], [("A (x)", "line\n1. not a post"), ("B", "old")])
        self.assertEqual([p.organizer for p in games.recent(posts, DAY)], ["A (x)"])

    def test_chat_table_has_every_game(self):
        made = [games.to_game(row(fee="" if i else "$9/pax", end="" if i else "17:30"), post(organizer=f"P|{i}")) for i in range(70)]
        text = games.chat_table(made, DAY, "li")
        self.assertIn("On `li`".replace("On", "For") + " on Thursday, October 15, I found 70 games.", text)
        self.assertEqual(sum(line.startswith("| P\\|") for line in text.splitlines()), 70)
        self.assertIn("| P\\|0 | October 15 | 15:30-17:30 | Hougang CC | HB / HB-LI | $9/pax |", text)
        self.assertIn("15:30-not shown", text)
        self.assertNotIn("Tournaments", text)

    def test_output_escapes_and_aligns(self):
        game = games.to_game(row(notes="a|b <i>"), post(organizer="❤️ 名字"))
        self.assertIn("a\\|b \\<i\\>", games.markdown([game], "T"))
        self.assertIn("15:30-17:30", games.text_table([game]))


if __name__ == "__main__":
    unittest.main()
