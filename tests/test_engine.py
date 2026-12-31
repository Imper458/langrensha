"""Exercising the public API (seeded deals; never inject a hand)."""

from random import Random
from unittest import TestCase

from game.engine import Game, MAX_DAY


def players(game, role):
    return [s for s in range(1, game.size + 1) if game.view(s)["role"] == role]


def first(game, role):
    return players(game, role)[0]


def current(game):
    return next(iter(game.pending().values()))["kind"] if game.pending() else None


def decide(game, **choice):
    batch = {}
    for seat, prompt in game.pending().items():
        kind = prompt["kind"]
        if kind in choice:
            value = choice[kind]
            batch[seat] = value if isinstance(value, dict) else {"target": value}
        elif prompt["targets"]:
            batch[seat] = {"target": 0 if 0 in prompt["targets"] else prompt["targets"][0]}
        else:
            batch[seat] = {"text": f"{seat}号的{kind}"}
    game.resolve(batch)


def night(game, kill=0, guard=0, witch=None):
    assert current(game) == "wolf_chat"
    decide(game)
    decide(game, kill=kill, guard=guard)
    if current(game) == "witch":
        decide(game, witch=witch or 0)


def skip_speeches(game):
    while current(game) in ("last_words", "speech", "pk"):
        decide(game)


def exile(game, target):
    skip_speeches(game)
    assert current(game) == "vote"
    game.resolve({s: {"target": target if s != target else 0} for s in game.pending()})


class Rules(TestCase):
    def setUp(self):
        self.g = Game(9, 6, seed=51)
        self.wolf = first(self.g, "wolf")
        self.seer = first(self.g, "seer")
        self.witch = first(self.g, "witch")
        self.hunter = first(self.g, "hunter")
        self.civilian = first(self.g, "villager")

    def test_deals_and_initial_knowledge(self):
        for size in (9, 12):
            g = Game(size, 1)
            wolves = players(g, "wolf")
            self.assertEqual(len(wolves), size // 3)
            self.assertEqual(len(players(g, "villager")), size // 3)
            self.assertEqual(len(players(g, "guard")), size == 12)
            for seat in range(1, size + 1):
                view = g.view(seat)
                self.assertEqual(view["wolves"], wolves if seat in wolves else [])
                self.assertIsNone(view["roles"])
                self.assertIsNone(view["review"])
                self.assertEqual(view["prompt"], g.pending().get(seat))
                self.assertNotIn("human", view)
        for args in ((10, 1), (9, 0), (9, True), (12, 13)):
            with self.assertRaises(ValueError):
                Game(*args)

    def test_secrets_are_sent_only_to_their_audiences(self):
        g = self.g
        snapshot = g.view(self.civilian)
        decide(g, wolf_chat={"text": "狼队密码"})
        self.assertEqual(g.view(self.civilian), snapshot)
        decide(g, kill=self.hunter, inspect=self.wolf)
        self.assertEqual(g.view(self.civilian), snapshot)
        for seat in range(1, 10):
            text = str(g.view(seat)["events"])
            self.assertEqual("狼队密码" in text, seat in players(g, "wolf"))
            self.assertEqual("查验结果" in text, seat == self.seer)
            self.assertEqual("被袭击" in text, seat == self.witch)
        decide(g, witch={"save": True})
        self.assertNotIn("你救了", str(g.view(self.wolf)))
        self.assertEqual(len(g.view(self.witch)["alive"]), 9)
        exile(g, 0)
        decide(g)
        self.assertNotIn(self.wolf, g.pending()[self.seer]["targets"])
        decide(g, kill=self.civilian)
        self.assertNotIn("save", g.pending()[self.witch])
        self.assertNotIn(f"{self.civilian}号", g.pending()[self.witch]["text"])

    def test_views_are_copies_and_bad_batches_are_atomic(self):
        g = self.g
        g.view(self.wolf)["events"][0]["text"] = "forged"
        g.view(self.wolf)["alive"].clear()
        g.pending()[self.wolf]["targets"].append(99)
        self.assertNotIn("forged", str(g.view(self.wolf)))
        self.assertEqual(len(g.view(self.wolf)["alive"]), 9)
        self.assertEqual(g.pending()[self.wolf]["targets"], [])
        before = g.view(self.wolf)
        actions = {s: {"text": "准备好了"} for s in g.pending()}
        for bad in ({}, {**actions, self.civilian: {"text": "偷听"}},
                    {**actions, self.wolf: {"text": "  "}},
                    {**actions, self.wolf: {"text": "狼" * 501}},
                    {**actions, self.wolf: {"text": "好", "target": 1}}):
            with self.assertRaises(ValueError):
                g.resolve(bad)
            self.assertEqual(g.view(self.wolf), before)
        decide(g)
        before = g.view(self.wolf)
        for bad in ({"target": False}, {"target": 1.0}, {"target": 0, "save": True},
                    {"target": self.seer}, {"target": 14}, {"target": 0}):
            with self.assertRaises(ValueError):
                decide(g, inspect=bad)
            self.assertEqual(g.view(self.wolf), before)
        decide(g, kill=self.seer)
        for invalid_save in (1, False, None):
            with self.assertRaises(ValueError):
                decide(g, witch={"save": invalid_save})

    def test_guard_antidote_and_poison(self):
        for guard, save, poison, survives in [
            (True, True, False, False), (True, False, False, True),
            (False, True, False, True), (False, False, False, False),
            (True, False, True, False)
        ]:
            g = Game(12, 2, seed=6, sheriff=False)
            seat = first(g, "villager")
            night(g, seat, seat if guard else 0, {"save": True} if save else seat if poison else 0)
            self.assertEqual(seat in g.view(1)["alive"], survives)
            if guard and survives:
                exile(g, 0)
                decide(g)
                self.assertNotIn(seat, g.pending()[first(g, "guard")]["targets"])

    def test_self_save_only_first_night(self):
        g = self.g
        night(g, self.witch, witch={"save": True})
        self.assertIn(self.witch, g.view(1)["alive"])
        g = Game(9, 6, seed=51)
        night(g)
        exile(g, 0)
        decide(g)
        decide(g, kill=self.witch)
        with self.assertRaises(ValueError):
            decide(g, witch={"save": True})

    def test_hunter_shot_and_last_words_timing(self):
        g = self.g
        night(g, self.hunter)
        self.assertEqual(current(g), "shoot")
        decide(g, shoot=self.wolf)
        for seat in (self.hunter, self.wolf):
            self.assertEqual(g.pending()[seat]["kind"], "last_words")
            decide(g)
        exile(g, self.civilian)
        self.assertEqual(current(g), "last_words")
        decide(g)
        night(g, self.seer)
        self.assertEqual(current(g), "speech")

    def test_poison_disables_shot_even_if_also_attacked(self):
        g = self.g
        night(g, self.hunter, witch=self.hunter)
        self.assertEqual(current(g), "last_words")
        self.assertEqual(len(g.view(1)["alive"]), 8)
        exile(g, 0)
        decide(g)
        decide(g, kill=self.seer)
        self.assertEqual(g.pending()[self.witch]["targets"], [0])
        self.assertEqual(g.pending()[self.witch]["save"], self.seer)

    def test_tie_runoff_and_abstention(self):
        g = self.g
        night(g)
        skip_speeches(g)
        self.assertEqual(current(g), "vote")
        for seat, prompt in g.pending().items():
            self.assertNotIn(seat, prompt["targets"])
        g.resolve({s: {"target": {4: 1, 5: 2}.get(s, 0)} for s in g.pending()})
        event = g.view(3)["events"][-2]
        self.assertEqual(event["kind"], "vote")
        self.assertIn("4号→1号，5号→2号", event["text"])
        self.assertEqual(current(g), "pk")
        skip_speeches(g)
        self.assertEqual(set(g.pending()), set(range(3, 10)))
        self.assertEqual(g.pending()[3]["targets"], [1, 2, 0])
        g.resolve({s: {"target": {4: 1, 5: 2}.get(s, 0)} for s in g.pending()})
        self.assertEqual(current(g), "wolf_chat")
        self.assertEqual(g.view(1)["alive"], list(range(1, 10)))

    def test_win_conditions_and_review(self):
        for side, victims in [("wolves", players(self.g, "villager")),
                              ("wolves", [self.seer, self.witch, self.hunter]),
                              ("good", players(self.g, "wolf"))]:
            g = Game(9, 6, seed=51)
            for seat in victims:
                night(g)
                exile(g, seat)
                if current(g) == "shoot":
                    decide(g)
                while current(g) == "last_words":
                    decide(g)
            view = g.view(6)
            self.assertEqual(view["phase"], "over")
            self.assertEqual(view["winner"], side)
            self.assertEqual(view["roles"][self.seer], "seer")
            self.assertIn("查验结果", str(view["review"]))
            self.assertFalse(g.pending())
            with self.assertRaises(ValueError):
                g.resolve({})

    def test_no_progress_ends_in_a_draw(self):
        for _ in range(MAX_DAY):
            night(self.g)
            exile(self.g, 0)
        self.assertEqual(self.g.winner, "draw")

    def test_badge_vote_direction_and_transfer(self):
        g = Game(12, 2, seed=58)
        night(g)
        self.assertEqual(current(g), "run")
        g.resolve({s: {"target": s if s in (1, 2, 3) else 0} for s in g.pending()})
        while current(g) == "campaign":
            decide(g)
        g.resolve({s: {"target": 3 if s == 3 else 0} for s in g.pending()})
        self.assertEqual(set(g.pending()), set(range(4, 13)))
        self.assertEqual(g.pending()[4]["targets"], [1, 2, 0])
        g.resolve({s: {"target": {4: 1, 5: 2}.get(s, 0)} for s in g.pending()})
        self.assertEqual(current(g), "election_pk")
        decide(g)
        decide(g)
        decide(g, elect=2)
        self.assertEqual(g.view(3)["sheriff"], 2)
        self.assertEqual(g.pending()[2]["kind"], "direction")
        decide(g, direction=2)
        order = []
        while current(g) == "speech":
            order.extend(g.pending())
            decide(g)
        self.assertEqual(order, [1, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2])
        # Two votes for separate candidates. The sheriff breaks the tie.
        g.resolve({s: {"target": {2: 1, 5: 3}.get(s, 0)} for s in g.pending()})
        self.assertNotIn(1, g.view(2)["alive"])
        if current(g) == "shoot":
            decide(g)
        skip_speeches(g)
        night(g, kill=2)
        if current(g) == "shoot":
            decide(g)
        self.assertEqual(g.pending()[2]["kind"], "transfer")
        self.assertNotIn(2, g.pending()[2]["targets"])
        decide(g, transfer=12)
        self.assertEqual(g.pending()[12]["kind"], "direction")
        decide(g, direction=1)
        self.assertEqual(list(g.pending()), [3])

    def test_first_night_deaths_stay_hidden_until_sheriff_election(self):
        g = Game(12, 2, seed=5)
        victim = first(g, "villager")
        night(g, kill=victim)
        self.assertIn(victim, g.view(victim)["alive"])
        g.resolve({s: {"target": victim if s == victim else 0} for s in g.pending()})
        self.assertEqual(g.pending()[victim]["kind"], "campaign")
        decide(g)
        decide(g, withdraw=0)
        self.assertEqual(g.pending()[victim]["kind"], "transfer")
        decide(g, transfer=0)
        self.assertEqual(g.view(victim)["sheriff"], 0)
        self.assertEqual(g.pending()[victim]["kind"], "last_words")
        self.assertNotIn("explode", g.pending()[victim])

    def test_explode_skips_vote_but_does_not_erase_overnight_deaths(self):
        g = Game(12, 1, seed=19)
        wolf, victim = first(g, "wolf"), first(g, "villager")
        night(g, kill=victim)
        g.resolve({s: {"target": s if s == wolf else 0} for s in g.pending()})
        self.assertTrue(g.pending()[wolf]["explode"])
        g.resolve({wolf: {"explode": True}})
        self.assertEqual(g.day, 2)
        self.assertEqual(current(g), "wolf_chat")
        self.assertEqual(g.view(wolf)["sheriff"], 0)
        alive = g.view(wolf)["alive"]
        self.assertNotIn(wolf, alive)
        self.assertNotIn(victim, alive)
        old = g.view(wolf)
        decide(g, wolf_chat={"text": "第二夜偷偷商量"})
        self.assertEqual(old, g.view(wolf))

    def test_cannot_explode_for_another_seat_or_as_nonwolf(self):
        g = self.g
        night(g)
        while True:
            seat, prompt = next(iter(g.pending().items()))
            if seat in players(g, "wolf"):
                self.assertTrue(prompt["explode"])
                with self.assertRaises(ValueError):
                    g.resolve({seat: {"explode": 1}})
                g.resolve({seat: {"explode": True}})
                self.assertNotIn(seat, g.view(1)["alive"])
                self.assertEqual(g.day, 2)
                break
            self.assertNotIn("explode", prompt)
            with self.assertRaises(ValueError):
                g.resolve({seat: {"explode": True}})
            decide(g)

    def test_multiple_complete_games(self):
        rng = Random(42)
        for seed in range(32):
            g = Game(rng.choice([9, 12]), 6, seed)
            for _ in range(500):
                if g.winner:
                    break
                self.assertTrue(g.pending())
                g.resolve({s: {"target": rng.choice(p["targets"])} if p["targets"]
                           else {"text": "过"} for s, p in g.pending().items()})
            self.assertIn(g.winner, {"good", "wolves", "draw"})
