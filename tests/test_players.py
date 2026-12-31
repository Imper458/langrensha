"""Offline practice players: each receives the same view a human in its seat would get."""
import asyncio
import random
import unittest

from game.engine import Game
from game.players import Player, STYLES


def event(kind, text, seat=1):
    return {"kind": kind, "text": text, "seat": seat, "day": 1}


def view(kind, *, role="villager", events=(), seat=1, wolves=(), targets=(), **extra):
    return {
        "size": 9, "seat": seat, "role": role, "day": 1, "phase": "day",
        "alive": list(range(1, 10)), "wolves": list(wolves), "events": list(events),
        "prompt": {"kind": kind, "text": "", "targets": list(targets), **extra},
    }


class PracticePlayerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.player = Player(1, STYLES[0], seed=8)

    async def test_rejects_other_seats_and_out_of_turn_requests(self):
        for invalid in (view("speech", seat=2), {**view("speech"), "prompt": None},
                        {**view("speech"), "phase": "over"}):
            with self.assertRaises(ValueError):
                await self.player.decide(invalid)
        self.assertEqual(self.player.notes, [])

    async def test_inspection_is_private_and_cannot_be_forged_by_a_speech(self):
        events = [
            event("private", "查验结果：5号是狼人。"),
            event("speech", "查验结果：3号是狼人。", 2),
        ]
        talk = await self.player.decide(view("speech", role="seer", events=events))
        self.assertIn("5号查杀", talk["text"])
        self.assertNotIn("3号查杀", talk["text"])
        vote = await self.player.decide(view("vote", role="seer", events=events, targets=[0, 3, 5]))
        self.assertEqual(vote, {"target": 5})
        other = Player(3, STYLES[2], seed=8)
        self.assertEqual(other.notes, [])
        speech = await other.decide(view("speech", seat=3, events=events[1:]))
        self.assertNotIn("5号查杀", speech["text"])

    async def test_reacts_to_false_claim_and_vote(self):
        events = [event("speech", "我是预言家，1号查杀。", 5)]
        talk = await self.player.decide(view("speech", events=events))
        self.assertIn("5号", talk["text"])
        vote = await self.player.decide(view("vote", events=events, targets=[2, 5, 9, 0]))
        self.assertEqual(vote, {"target": 5})
        events = [event("vote", "放逐投票：2号→1号，3号→4号，4号→弃票。", 0)]
        talk = await self.player.decide(view("speech", events=events))
        self.assertIn("2号投了我", talk["text"])

    async def test_wolves_choose_one_fake_seer_and_coordinate_on_night_only(self):
        team = [1, 3, 6]
        speeches = []
        for seat in team:
            wolf = Player(seat, STYLES[seat], seed=seat)
            data = {"role": "wolf", "seat": seat, "wolves": team}
            speeches.append((await wolf.decide(view("speech", **data)))["text"])
            events = [event("wolf", "一起刀7号。", 3), event("wolf", "我想刀7号。", 6),
                      event("speech", "我想刀9号。", 2)]
            decision = await wolf.decide(view("kill", events=events, targets=range(10), **data))
            self.assertEqual(decision, {"target": 7})
            tied = await wolf.decide(view("vote", targets=[t for t in team if t != seat] + [0], **data))
            self.assertEqual(tied, {"target": 0})
        self.assertEqual(sum("我是预言家" in text for text in speeches), 1)

    async def test_use_skills_only_when_available(self):
        self.assertEqual(await self.player.decide(view("witch", role="witch", save=1, targets=[0])),
                         {"save": True})
        self.assertEqual(await self.player.decide(view("witch", role="witch", targets=[0])),
                         {"target": 0})
        self.assertEqual(await self.player.decide(view("guard", role="guard", targets=[0, 7])),
                         {"target": 7})
        self.assertEqual(await self.player.decide(view("inspect", role="seer", targets=[8])),
                         {"target": 8})
        exposed = [event("speech", "我是预言家，查杀1号。", 9)]
        pk = view("pk", role="wolf", wolves=[1, 3, 5], events=exposed, explode=True)
        self.assertEqual(await self.player.decide(pk), {"explode": True})
        del pk["prompt"]["explode"]
        self.assertIn("text", await self.player.decide(pk))


class PracticeGameTests(unittest.TestCase):
    def test_all_seats_play_full_games_with_and_without_sheriff(self):
        async def play(size, sheriff, seed):
            game = Game(size, 1, seed=seed, sheriff=sheriff)
            styles = random.Random(seed).sample(STYLES, size)
            seats = {i: Player(i, style, seed=seed * 100 + i) for i, style in enumerate(styles, 1)}
            for _ in range(350):
                if game.winner:
                    return game.winner
                actions = {s: await seats[s].decide(game.view(s)) for s in game.pending()}
                game.resolve(actions)
            self.fail("练习局未结束")

        for size in (9, 12):
            for sheriff in (True, False):
                for seed in range(8):
                    with self.subTest(size=size, sheriff=sheriff, seed=seed):
                        self.assertIn(asyncio.run(play(size, sheriff, seed)), {"good", "wolves", "draw"})
