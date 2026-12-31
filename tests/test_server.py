"""Play through the local HTTP contract without starting a CLI or accessing the network."""
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from game import server
from game.engine import Game
from game.players import Player, STYLES


ORIGIN = "http://127.0.0.1"
POST = {"X-Moon": "play", "Origin": ORIGIN}
DEAL = {"mode": "practice", "size": 9, "sheriff": False, "seat": 1}


def fixed_deck(size, human, **options):
    return Game(size, human, seed=0, **options)


def seat_for(role):
    game = fixed_deck(9, 1)
    return next(n for n in game.view(1)["alive"] if game.view(n)["role"] == role)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(server.rooms, clear=True))
        self.enterContext(patch.object(server, "Game", fixed_deck))
        self.logged_in = self.enterContext(patch.object(server.codex_player, "status", return_value=False))
        self.cli = self.enterContext(patch.object(
            server.codex_player, "_invoke", AsyncMock(side_effect=AssertionError("test attempted a CLI call"))
        ))
        self.client = self.enterContext(TestClient(server.app, base_url=ORIGIN))

    def tearDown(self):
        self.cli.assert_not_called()

    def deal(self, **options):
        response = self.client.post("/api/deal", headers=POST, json=DEAL | options)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        return POST | {"X-Table": data["key"]}, data["state"]

    def step(self, headers, turn=0, action=None):
        return self.client.post("/api/step", headers=headers, json={"turn": turn, "action": action})

    def test_practice_all_modes_resume_and_postgame_reveal(self):
        for size in (9, 12):
            for sheriff in (True, False):
                with self.subTest(size=size, sheriff=sheriff):
                    seat = seat_for("wolf") if sheriff else 1
                    headers, state = self.deal(size=size, sheriff=sheriff, seat=seat)
                    human = Player(seat, STYLES[0], seed=0)
                    self.assertEqual(state["sheriff_enabled"], sheriff)
                    self.assertEqual(state["speaker"], 0)
                    for turn in range(350):
                        self.assertEqual(state["turn"], turn)
                        if state["winner"]:
                            break
                        if turn in (0, 4, 10):
                            # A fresh request can only recover the original human's projection.
                            resumed = self.client.get("/api/table?seat=9", headers=headers)
                            self.assertEqual(resumed.json(), state)
                            self.assertEqual(resumed.headers["cache-control"], "no-store")
                        self.assertEqual(state["seat"], seat)
                        for key in ("roles", "review", "players", "ready", "bots", "notes"):
                            self.assertIsNone(state.get(key), key)
                        if state["role"] != "wolf":
                            self.assertEqual(state["wolves"], [])
                        for event in state["events"]:
                            if event["kind"] == "private":
                                self.assertEqual(event["seat"], seat)
                            if event["kind"] == "wolf":
                                self.assertEqual(state["role"], "wolf")
                        if state["phase"] == "night":
                            self.assertEqual(state["speaker"], 0)
                        action = asyncio.run(human.decide(state)) if state["prompt"] else None
                        result = self.step(headers, turn, action)
                        self.assertEqual(result.status_code, 200, result.text)
                        previous = len(state["events"])
                        state = result.json()
                        self.assertTrue(state["prompt"] or state["winner"] or len(state["events"]) > previous)
                    self.assertIn(state["winner"], {"wolves", "good", "draw"})
                    self.assertEqual(len(state["roles"]), size)
                    self.assertEqual(state["roles"][str(seat)], state["role"])
                    self.assertTrue(any(e["kind"] == "wolf" for e in state["review"]))
                    self.assertEqual(set(state["players"]), {str(n) for n in range(1, size + 1) if n != seat})
                    self.assertEqual(self.step(headers, state["turn"]).json(), state)
                    self.assertTrue(self.client.post("/api/leave", headers=headers, json={}).json()["ok"])
                    self.assertEqual(self.client.get("/api/table", headers=headers).status_code, 410)
        self.logged_in.assert_not_awaited()

    def test_deal_requires_valid_size_seat_mode_and_login(self):
        for override in ({"size": 11}, {"seat": 10}, {"seat": True}, {"sheriff": "yes"},
                         {"role": "seer"}, {"mode": "remote"}):
            response = self.client.post("/api/deal", headers=POST, json=DEAL | override)
            self.assertEqual(response.status_code, 422, override)
        denied = self.client.post("/api/deal", headers=POST, json=DEAL | {"mode": "codex"})
        self.assertEqual(denied.status_code, 503)
        self.assertFalse(server.rooms)

    def test_local_origin_and_request_size_checks(self):
        for extra in ({"Origin": "https://other.invalid"}, {"Origin": "null"},
                      {"Sec-Fetch-Site": "cross-site"}, {"X-Moon": ""},
                      {"Host": "other.invalid", "Origin": "http://other.invalid"}):
            denied = self.client.post("/api/deal", headers=POST | extra, json=DEAL)
            self.assertEqual(denied.status_code, 403, extra)
        large = self.client.post("/api/deal", headers=POST, content=b"x" * 8193)
        self.assertEqual(large.status_code, 413)
        self.assertFalse(server.rooms)

    def test_speech_status_type_size_and_model_availability(self):
        pcm = bytes(3200)
        headers = POST | {"Content-Type": "application/octet-stream"}
        with patch.object(server.asr, "available", return_value=False):
            self.assertEqual(self.client.get("/api/status").json(), {"codex": False, "asr": False})
            self.assertEqual(self.client.post("/api/asr", headers=POST, json={}).status_code, 415)
            self.assertEqual(self.client.post("/api/asr", headers=headers, content=pcm).status_code, 503)
        with patch.object(server.asr, "available", return_value=True), \
                patch.object(server.asr, "transcribe", return_value="3号过麦") as recognize:
            oversized = self.client.post("/api/asr", headers=headers, content=bytes(2_880_001))
            self.assertEqual(oversized.status_code, 413)
            result = self.client.post("/api/asr", headers=headers, content=pcm)
            self.assertEqual(result.json(), {"text": "3号过麦"})
            recognize.assert_called_once_with(pcm)
            recognize.side_effect = ValueError("无效音频")
            self.assertEqual(self.client.post("/api/asr", headers=headers, content=b"x").status_code, 422)

    def test_invalid_actions_and_tokens_do_not_advance_room(self):
        wolf, initial = self.deal(seat=seat_for("wolf"))
        villager, waiting = self.deal(seat=seat_for("villager"))
        self.assertEqual(self.client.get("/api/table").status_code, 422)
        self.assertEqual(self.step(POST | {"X-Table": "unknown"}).status_code, 410)
        self.assertEqual(self.step(villager, action={"text": "替别人发言"}).status_code, 422)
        for action in (None, {"target": 1}, {"text": " "}, {"text": "说" * 501},
                       {"text": "我来发言", "seat": 2}, {"explode": True}):
            self.assertEqual(self.step(wolf, action=action).status_code, 422, action)
        self.assertEqual(self.client.get("/api/table", headers=wolf).json(), initial)
        self.assertEqual(self.client.get("/api/table", headers=villager).json(), waiting)
        knife = self.step(wolf, action={"text": "我想刀3号。"}).json()
        self.assertEqual(knife["prompt"]["kind"], "kill")
        for action in ({"target": True}, {"target": 50}, {"save": True}):
            self.assertEqual(self.step(wolf, 1, action).status_code, 422)
        self.assertEqual(self.client.get("/api/table", headers=wolf).json(), knife)

    def test_simultaneous_clicks_and_late_replay_resolve_only_once(self):
        headers, _ = self.deal(seat=seat_for("wolf"))
        started, release = Event(), Event()
        calls = Counter()

        async def paused(player, view):
            calls[player.seat] += 1
            started.set()
            while not release.is_set():
                await asyncio.sleep(.01)
            return {"text": "同步讨论"}

        with patch.object(server.Player, "decide", paused), ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.step, headers, 0, {"text": "第一条"})
            try:
                self.assertTrue(started.wait(3))
                second = pool.submit(self.step, headers, 0, {"text": "第二条"})
            finally:
                release.set()
            initial = first.result(timeout=5).json()
            self.assertEqual(second.result(timeout=5).json(), initial)
        self.assertEqual(initial["turn"], 1)
        self.assertEqual(list(calls.values()), [1, 1])
        self.assertEqual(self.step(headers, action={"text": "第三条"}).json(), initial)
        self.assertIn("第一条", [e["text"] for e in initial["events"]])
        self.assertNotIn("第二条", [e["text"] for e in initial["events"]])

    def test_failed_batch_preserves_completed_choices_and_retries_failed_seat_only(self):
        self.logged_in.return_value = True
        headers, initial = self.deal(seat=seat_for("seer"), mode="codex")
        wolves = list(server.rooms[headers["X-Table"]].game.pending())
        fails_once = wolves[-1]
        calls = Counter()
        finished = asyncio.Event()

        async def decide(player, view):
            calls[player.seat] += 1
            self.assertEqual(view["seat"], player.seat)
            self.assertEqual(view["events"], initial["events"])
            if player.seat == fails_once and calls[player.seat] == 1:
                await asyncio.wait_for(finished.wait(), 2)
                raise server.codex_player.CodexError("暂时不可用")
            if len(calls.keys() - {fails_once}) == len(wolves) - 1:
                finished.set()
            player.notes.append("私人笔记")
            return {"text": "仅狼队可听"}

        with patch.object(server.codex_player.CodexPlayer, "decide", decide):
            failed = self.step(headers)
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(self.client.get("/api/table", headers=headers).json(), initial)
            resumed = self.step(headers).json()
            self.assertEqual(resumed["turn"], 1)
            self.assertEqual(resumed["prompt"]["kind"], "inspect")
            self.assertEqual(resumed["events"], initial["events"])
            self.assertNotIn("players", resumed)
            self.assertEqual(self.step(headers).json(), resumed)
        self.assertEqual(calls, Counter(wolves + [fails_once]))

    def test_night_is_one_step_for_villagers_with_or_without_a_witch(self):
        headers, state = self.deal(seat=seat_for("villager"))
        calls = Counter()
        witch = seat_for("witch")

        async def scripted(player, view):
            kind = view["prompt"]["kind"]
            calls[kind] += 1
            if kind in {"wolf_chat", "speech", "last_words"}:
                return {"text": "过。"}
            if kind == "kill" and view["day"] == 1:
                return {"target": witch}
            if kind == "inspect":
                return {"target": view["prompt"]["targets"][0]}
            return {"target": 0}

        with patch.object(server.Player, "decide", scripted):
            for day in (1, 2):
                self.assertEqual((state["phase"], state["day"]), ("night", day))
                calls.clear()
                start = state["turn"]
                state = self.step(headers, start).json()
                self.assertEqual((state["phase"], state["turn"]), ("day", start + 1))
                self.assertNotIn(witch, state["alive"])
                self.assertEqual(calls, Counter(wolf_chat=3, kill=3, inspect=1, witch=int(day == 1)))
                if day == 2:
                    break
                # One visible speech per browser acknowledgement. Abstain through the day.
                for _ in range(15):
                    prompt = state["prompt"]
                    action = None
                    if prompt:
                        action = {"target": 0} if prompt["kind"] == "vote" else {"text": "过。"}
                    seen = len(state["events"])
                    state = self.step(headers, state["turn"], action).json()
                    self.assertLessEqual(sum(e["kind"] == "speech" for e in state["events"][seen:]), 1)
                    if state["phase"] == "night":
                        break

    def test_merged_night_stops_at_human_witch_and_sheriff_signup(self):
        headers, _ = self.deal(seat=seat_for("witch"), sheriff=True)
        state = self.step(headers).json()
        self.assertEqual(state["prompt"]["kind"], "witch")
        self.assertEqual(state["phase"], "night")
        self.assertNotIn("wolf", [e["kind"] for e in state["events"]])
        state = self.step(headers, 1, {"target": 0}).json()
        self.assertEqual((state["phase"], state["turn"]), ("day", 2))
        self.assertEqual(state["prompt"]["kind"], "run")

    def test_retry_after_human_inspection_resumes_last_hidden_batch(self):
        self.logged_in.return_value = True
        for reload in (True, False):
            with self.subTest(reload=reload):
                headers, _ = self.deal(seat=seat_for("seer"), mode="codex")
                calls = Counter()
                target = seat_for("villager")

                async def decide(player, view):
                    kind = view["prompt"]["kind"]
                    calls[kind] += 1
                    if kind == "wolf_chat":
                        return {"text": "仅狼队可见"}
                    if kind == "kill":
                        return {"target": target}
                    self.assertEqual(kind, "witch")
                    if calls[kind] == 1:
                        raise server.codex_player.CodexError("暂时不可用")
                    return {"save": True}

                with patch.object(server.codex_player.CodexPlayer, "decide", decide):
                    before = self.step(headers).json()
                    self.assertEqual(before["prompt"]["kind"], "inspect")
                    choice = {"target": target}
                    error = self.step(headers, 1, choice)
                    self.assertEqual(error.status_code, 503)
                    self.assertEqual(error.json(), {"detail": "暂时不可用"})
                    self.assertEqual(calls, Counter(wolf_chat=3, kill=3, witch=1))
                    waiting = self.client.get("/api/table", headers=headers).json()
                    self.assertEqual(waiting, before | {"prompt": None})
                    self.assertEqual(self.step(headers, 1, {"target": seat_for("wolf")}).status_code, 422)
                    done = self.step(headers, 1, None if reload else choice).json()
                    self.assertEqual((done["phase"], done["turn"]), ("day", 2))
                    checks = [e["text"] for e in done["events"] if e["kind"] == "private"]
                    self.assertEqual(checks, [f"查验结果：{target}号是好人。"])
                    self.assertEqual(self.step(headers, 1, choice).json(), done)
                    self.assertEqual(calls, Counter(wolf_chat=3, kill=3, witch=2))

    def test_leaving_while_thinking_cancels_bot_tasks(self):
        headers, _ = self.deal(seat=seat_for("villager"))
        started, stopped = Event(), Event()

        async def paused(player, view):
            started.set()
            try:
                await asyncio.sleep(5)
            finally:
                stopped.set()

        with patch.object(server.Player, "decide", paused), ThreadPoolExecutor(1) as pool:
            inflight = pool.submit(self.step, headers)
            self.assertTrue(started.wait(3))
            leave = self.client.post("/api/leave", headers=headers, json={})
            self.assertEqual(leave.status_code, 200)
            self.assertEqual(inflight.result(timeout=3).status_code, 410)
            self.assertTrue(stopped.is_set())
        self.assertEqual(self.step(headers).status_code, 410)
