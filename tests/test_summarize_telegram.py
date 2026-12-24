import unittest

from summarize_telegram import (
    MatchResult,
    MessageRecord,
    dedupe_matches,
    match_message,
    parse_group_ref,
    parse_group_refs,
    parse_query,
)


class ParseQueryTests(unittest.TestCase):
    def test_let_go_query(self):
        spec = parse_query("let go 19")

        self.assertEqual(spec.day_marker, "19")
        self.assertEqual(spec.intent, "court_release")
        self.assertIsNone(spec.level)

    def test_li_query(self):
        spec = parse_query("li 18")

        self.assertEqual(spec.day_marker, "18")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.level, "li")

    def test_mi_query(self):
        spec = parse_query("mi 18")

        self.assertEqual(spec.day_marker, "18")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.level, "mi")

    def test_mi_query_is_case_insensitive(self):
        spec = parse_query("MI 18")

        self.assertEqual(spec.day_marker, "18")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.level, "mi")

    def test_slash_mi_query(self):
        spec = parse_query("M/I 18")

        self.assertEqual(spec.day_marker, "18")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.level, "mi")

    def test_hi_query(self):
        spec = parse_query("hi 18")

        self.assertEqual(spec.day_marker, "18")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.level, "hi")

    def test_multiple_levels_preserve_query_order(self):
        spec = parse_query("mi or li 17")

        self.assertEqual(spec.day_marker, "17")
        self.assertEqual(spec.intent, "level_request")
        self.assertEqual(spec.levels, ("mi", "li"))

    def test_hb_or_li_query(self):
        spec = parse_query("hb or li 16")

        self.assertEqual(spec.levels, ("hb", "li"))

    def test_qualified_intermediate_query_has_one_level(self):
        self.assertEqual(parse_query("low intermediate 17").levels, ("li",))
        self.assertEqual(parse_query("high intermediate 17").levels, ("hi",))

    def test_bare_intermediate_query_means_mi(self):
        self.assertEqual(parse_query("intermediate 17").levels, ("mi",))

    def test_missing_day_number(self):
        spec = parse_query("let go")

        self.assertIsNone(spec.day_marker)
        self.assertEqual(spec.intent, "court_release")


class MatchMessageTests(unittest.TestCase):
    def test_release_court(self):
        spec = parse_query("let go 19")

        self.assertIsNotNone(match_message("Release court on 19 Apr", spec))

    def test_letting_go(self):
        spec = parse_query("let go 19")

        self.assertIsNotNone(match_message("Letting go court 19, 8pm", spec))

    def test_looking_for_li(self):
        spec = parse_query("li 18")

        self.assertIsNotNone(match_message("Looking for LI player on 18", spec))

    def test_need_mi(self):
        spec = parse_query("mi 18")

        self.assertIsNotNone(match_message("Need mi player for 18", spec))

    def test_need_uppercase_mi(self):
        spec = parse_query("mi 18")

        self.assertIsNotNone(match_message("Need MI player for 18", spec))

    def test_slash_mi(self):
        spec = parse_query("mi 18")

        self.assertIsNotNone(match_message("Need M/I player for 18", spec))

    def test_mi_does_not_match_inside_minute(self):
        spec = parse_query("mi 18")

        self.assertIsNone(match_message("Need one player for 18 minutes warmup", spec))

    def test_multiple_levels_match_intermediate_wording(self):
        spec = parse_query("li or mi 17")
        message = (
            "Looking for female/male for friendly game, Intermediate Level & above "
            "Singapore Badminton Hall (Geylang Lorong 23) Date: 17 Jul "
            "Time: 8-10 pm. (Courts D3&4&5)"
        )

        self.assertIsNotNone(match_message(message, spec))

    def test_li_alone_does_not_match_bare_intermediate(self):
        spec = parse_query("li 17")

        self.assertIsNone(match_message("Intermediate Level & above on 17 Jul", spec))

    def test_mi_does_not_match_low_or_high_intermediate(self):
        spec = parse_query("mi 17")

        self.assertIsNone(match_message("Low Intermediate game on 17 Jul", spec))
        self.assertIsNone(match_message("High-Intermediate game on 17 Jul", spec))

    def test_hb_or_li_matches_hb(self):
        spec = parse_query("hb or li 16")

        self.assertIsNotNone(match_message("High beginner game on 16 Jul", spec))

    def test_day_marker_required_when_present(self):
        spec = parse_query("mi 18")

        self.assertIsNone(match_message("Need MI player for 19", spec))

    def test_day_marker_matches_18_apr(self):
        spec = parse_query("li 18")

        self.assertIsNotNone(match_message("Looking for LI players on 18 Apr", spec))

    def test_day_marker_matches_18_slash_4(self):
        spec = parse_query("li 18")

        self.assertIsNotNone(match_message("Looking for LI players on 18/4", spec))

    def test_multi_date_post_rejects_non_matching_level_on_target_date(self):
        spec = parse_query("li or mi 5")
        text = (
            "📍 Kaki Bukit CC Date: 03/09 Thursday Time: 7.30-9.30pm, HB-LI "
            "📍 Tampines Safra Date: 05/09 Saturday Time: 5-7pm, MB-HB"
        )
        self.assertIsNone(match_message(text, spec))

    def test_multi_date_post_matches_matching_level_on_target_date(self):
        spec = parse_query("li or mi 3")
        text = (
            "📍 Kaki Bukit CC Date: 03/09 Thursday Time: 7.30-9.30pm, HB-LI "
            "📍 Tampines Safra Date: 05/09 Saturday Time: 5-7pm, MB-HB"
        )
        self.assertEqual(match_message(text, spec), "LI level mention")

    def test_single_date_post_with_tpy_venue(self):
        spec = parse_query("li or mi 2")
        text = (
            "Hi Everyone,\nLooking for LI players for the game below:\n"
            "Date: 2 Sep Wed\nTime：6-8pm\nVenue：Safra TPY\nLevel of play: LI\n\n"
            "Pm if keen. Thank you."
        )
        self.assertEqual(match_message(text, spec), "LI level mention")

    def test_query_with_month_name(self):
        spec = parse_query("li mi 2, i mean September 2")
        self.assertEqual(spec.month, 9)
        self.assertEqual(spec.day_marker, "2")
        self.assertEqual(spec.levels, ("li", "mi"))

        # Matches Sep 2
        text_sep = "2 Sep Wed 6-8pm Safra TPY LI"
        self.assertEqual(match_message(text_sep, spec), "LI level mention")

        # Does not match Apr 2
        text_apr = "2 Apr Wed 6-8pm Safra TPY LI"
        self.assertIsNone(match_message(text_apr, spec))


class DedupeTests(unittest.TestCase):
    def test_repeated_same_sender_message_is_deduped(self):
        matches = [
            self.result("1", "Alice", "Need MI player for 18, 8pm."),
            self.result("1", "Alice", "Need MI player for 18 8pm"),
        ]

        deduped = dedupe_matches(matches)

        self.assertEqual(len(deduped), 1)

    def test_same_message_from_different_senders_is_kept(self):
        matches = [
            self.result("1", "Alice", "Need MI player for 18, 8pm."),
            self.result("2", "Bob", "Need MI player for 18, 8pm."),
        ]

        deduped = dedupe_matches(matches)

        self.assertEqual(len(deduped), 2)

    def test_same_sender_same_message_from_different_groups_is_kept(self):
        matches = [
            self.result("1", "Alice", "Need MI player for 18, 8pm.", "Group A"),
            self.result("1", "Alice", "Need MI player for 18, 8pm.", "Group B"),
        ]

        deduped = dedupe_matches(matches)

        self.assertEqual(len(deduped), 2)

    def test_distinct_details_from_same_sender_are_kept(self):
        matches = [
            self.result("1", "Alice", "Need MI player for 18, 8pm."),
            self.result("1", "Alice", "Need MI player for 18, 9pm."),
        ]

        deduped = dedupe_matches(matches)

        self.assertEqual(len(deduped), 2)

    def result(self, sender_id, sender_name, text, group_name="Test Group"):
        return MatchResult(
            message=MessageRecord(
                group_name=group_name,
                sender_id=sender_id,
                sender_name=sender_name,
                date_text="2026-04-19 18:00",
                text=text,
            ),
            reason="test",
        )


class GroupConfigTests(unittest.TestCase):
    def test_parse_web_telegram_supergroup_id(self):
        self.assertEqual(parse_group_ref("-1234567890"), -1001234567890)

    def test_parse_multiple_group_refs(self):
        refs = parse_group_refs("examplebadminton, Example doubles games, -100123")

        self.assertEqual(refs, ["examplebadminton", "Example doubles games", -100123])

    def test_parse_quoted_group_with_comma(self):
        refs = parse_group_refs('"Badminton, East Group",examplebadminton')

        self.assertEqual(refs, ["Badminton, East Group", "examplebadminton"])


if __name__ == "__main__":
    unittest.main()
