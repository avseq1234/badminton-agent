import sys
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent
import bot
import games

DAY = date(2026, 12, 25)


def game(organizer="Roy", start="20:00", end="22:00", venue="Clementi Sports Hall", levels=("LI",), fee="$10", **more):
    return games.Game(organizer, datetime(2026, 12, 24, 9), start, end, venue, list(levels), False, "/".join(levels), fee, "",
                      more.pop("full", False), "", "8-10pm", **more)


def call(name, **args):
    return [{"functionCall": {"name": name, "args": args}, "thoughtSignature": "s"}]


class Script:
    """Stands in for the model: gives the prepared replies in order and keeps the requests."""

    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, body):
        self.bodies.append(body)
        return self.replies.pop(0)


def make(replies, found, now=datetime(2026, 12, 24, 15)):
    script = Script(*replies)
    return agent.Agent(script, lambda day, levels, progress: found, lambda: now), script


SEARCH = call("search_games", date="2026-12-25", levels=["LI"])


class AgentTests(unittest.TestCase):
    def test_search_then_recommend_uses_checked_facts(self):
        found = [game(link="https://t.me/c/1/2"), game("Bob", "18:00", "20:00", fee="")]
        a, script = make([SEARCH, call("recommend", summary="兩場", picks=[{"id": "g2", "reason": "離你近"}])], found)
        text = a.reply("25 號 LI")
        for part in ("12/25（五）20:00-22:00", "Clementi Sports Hall", "$10", "主揪 Roy", "離你近", "https://t.me/c/1/2"):
            self.assertIn(part, text)
        sent = str(script.bodies)
        self.assertNotIn("Roy", sent.split("'role': 'model'")[1])
        self.assertIn("thoughtSignature", sent)

    def test_unknown_ids_and_typed_facts_are_refused(self):
        a, script = make([SEARCH, call("recommend", summary="x", picks=[{"id": "g9", "reason": ""}]),
                          [{"text": "去 Bishan 20:00，$5"}], call("recommend", summary="只有一場", picks=[{"id": "g1", "reason": "只要 $5"}])], [game()])
        text = a.reply("25 號 LI")
        self.assertIn("unknown game ids", str(script.bodies[2]))
        self.assertNotIn("$5", text)
        self.assertNotIn("Bishan", text)

    def test_limits_and_what_they_hid(self):
        found = [game(), game("A", "09:00", "11:00"), game("B", fee="$16"), game("C", venue="Bedok"), game("D", full=True),
                 game("E", tournament=True), game("F", venue="Somewhere"), game("G", fee=""), game("H", levels=("HB",))]
        a, _ = make([], found)
        result = a._search({"date": "2026-12-25", "levels": ["LI"], "start_from": "18:00", "max_fee": 12, "areas": ["west"]}, None)
        self.assertEqual((result["matches"], result["hidden_by"]), (3, {"full": 1, "tournament": 1, "time": 1, "fee": 1, "area": 1}))
        today, _ = make([], [game(), game("A", "09:00", "11:00")], datetime(2026, 12, 25, 12))
        self.assertEqual(today._search({"date": "2026-12-25", "levels": ["LI"]}, None)["hidden_by"], {"already_started": 1})

    def test_probable_twins_are_marked_without_names(self):
        a, _ = make([], [game("Ann", warnings=["maybe the same game as Bob"]), game("Bob", venue="Clementi SH", warnings=["maybe the same game as Ann"]), game("Cy")])
        shown = a._search({"date": "2026-12-25", "levels": ["LI"]}, None)["games"]
        self.assertEqual([g.get("maybe_same") for g in shown], ["20:00 clementi LI", "20:00 clementi LI", None])
        self.assertNotIn("Bob", str(shown))

    def test_everything_is_listed_when_asked(self):
        found = [game(f"P{i}", fee="$9") for i in range(60)] + [game("Early", "09:00", "11:00")]
        a, script = make([call("list_games", date="2026-12-25", levels=["LI"], start_from="18:00")], found)
        text = a.reply("全部列出來")
        self.assertIn("共 60 場", text)
        self.assertTrue(all(f"｜P{i}" in text for i in range(60)))
        self.assertNotIn("Early", text)
        parts = bot.split(text)
        self.assertGreater(len(parts), 1 if len(text) > 3800 else 0)
        self.assertEqual("\n\n".join(parts), text)
        self.assertTrue(all(len(p) <= 3800 for p in parts))
        empty, _ = make([], [])
        self.assertIsNone(empty._run("list_games", {"date": "2026-12-25", "levels": ["LI"]}, None)[1])

    def test_long_text_is_split_between_games(self):
        self.assertEqual([len(p) for p in bot.split("\n\n".join(["x" * 1500] * 5))], [3002, 3002, 1500])
        self.assertEqual("".join(bot.split("y" * 9000)), "y" * 9000)

    def test_bad_arguments_go_back_to_the_model(self):
        a, _ = make([], [])
        for args in ({"date": "Friday", "levels": ["LI"]}, {"date": "2026-12-01", "levels": ["LI"]}, {"date": "2026-12-25", "levels": ["MB"]},
                     {"date": "2026-12-25", "levels": ["LI"], "start_from": "8pm"}):
            self.assertIn("error", a._run("search_games", args, None)[0], args)

    def test_question_is_remembered_and_a_failed_turn_is_not(self):
        a, script = make([call("ask_user", question="從哪裡出發？"), SEARCH], [])
        self.assertEqual(a.reply("週五 LI 不要太遠 9123 4567"), "從哪裡出發？")
        self.assertNotIn("9123", str(script.bodies))
        with self.assertRaises(IndexError):
            a.reply("Clementi")
        self.assertEqual(len(a.turns), 1)
        self.assertIn("從哪裡出發", str(script.bodies[1]["contents"]))

    def test_it_stops_after_a_fixed_number_of_steps(self):
        a, script = make([SEARCH] * 20, [game()])
        with self.assertRaises(agent.AgentError):
            a.reply("25 號 LI")
        self.assertEqual(len(script.bodies), agent.MAX_STEPS)
        self.assertNotIn("toolConfig", script.bodies[-2])
        self.assertEqual(script.bodies[-1]["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"], ["ask_user", "recommend"])

    def test_language_follows_the_person(self):
        said = lambda text: [{"role": "user", "parts": [{"text": text}]}]
        for text, earlier, expected in (("Any LI games on Friday?", [], "English"), ("週五 LI", [], "Trad"), ("Clementi", [said("週五 LI")], "Trad"),
                                        ("Clementi", [said("find me a game near home")], "English"), ("LI", [], "Trad")):
            self.assertTrue(agent.language_of(text, earlier).startswith(expected), text)

    def test_typical_fee(self):
        a, _ = make([], [game(fee=f) for f in ("$8", "$10", "$30", "")])
        self.assertEqual(a._search({"date": "2026-12-25", "levels": ["LI"]}, None)["typical_fee"], 10)
        a, _ = make([], [game(fee="")])
        self.assertNotIn("typical_fee", a._search({"date": "2026-12-25", "levels": ["LI"]}, None))

    def test_a_date_is_read_once(self):
        from unittest import mock
        read, clock = [], [0]
        finder = agent.Finder(clock=lambda: clock[0])
        with mock.patch.multiple(games, api_key=lambda: "", fetch_posts=lambda day, levels, limit: read.append(levels) or [], extract=lambda *a: []):
            for levels in (["LI"], ["MI"], ["LI", "MI"], ["HB"], ["HB", "LI"]):
                finder(DAY, levels, lambda note: None)
            self.assertEqual(read, [["LI", "MI"], ["HB", "LI", "MI"]])
            clock[0] = agent.CACHE_SECONDS + 1
            finder(DAY, ["LI"], lambda note: None)
            self.assertEqual(len(read), 3)

    def test_areas(self):
        for venue, expected in {"SBH East Coast @ Expo": "east", "SBH Geylang": "central", "CCK SH": "west", "Chua Chu Kang Sports Hall": "west",
                                "TSA Jalan Kayu": "northeast", "Bukit Canberra": "north", "KFF": "unknown"}.items():
            self.assertEqual(agent.area_of(venue), expected, venue)


class BotTests(unittest.TestCase):
    def run_bot(self, message, reply):
        sent = []

        class Fake:
            def __call__(self, method, **data): return None
            def send(self, chat, text): sent.append((chat, text))

        class FakeAgent:
            def reset(self): sent.append("reset")
            def reply(self, text, progress): return reply(text, progress)
        log, bot.log = bot.log, lambda message: None
        try:
            bot.handle({"update_id": 1, "message": message}, 7, Fake(), FakeAgent())
        finally:
            bot.log = log
        return sent

    def message(self, sender=7, kind="private", text="hi"):
        return {"from": {"id": sender}, "chat": {"id": 70, "type": kind}, "text": text}

    def test_only_the_owner_in_private_is_answered(self):
        answer = lambda text, progress: "ok"
        self.assertEqual(self.run_bot(self.message(), answer), [(70, "ok")])
        for other in (self.message(sender=8), self.message(kind="group"), {"chat": {"id": 70, "type": "private"}, "text": "x"}, {}):
            self.assertEqual(self.run_bot(other, answer), [])

    def test_commands_and_failures(self):
        self.assertIn("/new", self.run_bot(self.message(text="/start"), None)[0][1])
        self.assertEqual(self.run_bot(self.message(text="/new"), None)[0], "reset")
        for error in (games.GamesError("x"), agent.AgentError("x"), SystemExit("x"), RuntimeError("secret")):
            def fail(text, progress): raise error
            sent = self.run_bot(self.message(), fail)
            self.assertEqual(len(sent), 1)
            self.assertNotIn("secret", sent[0][1])


if __name__ == "__main__":
    unittest.main()
