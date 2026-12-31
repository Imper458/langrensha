"""狼人杀法官。单次 resolve 是一个完整行动批次，玩家只能持有自己的 view。"""

from collections import Counter
from random import Random
from secrets import randbits


TEXT_TURNS = {"speech", "last_words", "pk", "wolf_chat", "campaign", "election_pk"}
MAX_DAY = 12


def _numbers(seats):
    return "、".join(f"{seat}号" for seat in seats)


def _tally(actions, sheriff=0):
    counts = Counter()
    for seat, action in actions.items():
        if target := action["target"]:
            counts[target] += 1.5 if seat == sheriff else 1
    most = max(counts.values(), default=0)
    return sorted(seat for seat, votes in counts.items() if votes == most)


def validate_action(prompt: dict, action: dict) -> None:
    if type(action) is not dict:
        raise ValueError("行动格式不正确")
    if prompt.get("explode") and action.keys() == {"explode"} and action["explode"] is True:
        return
    if prompt["kind"] in TEXT_TURNS:
        text = action.get("text")
        if (action.keys() != {"text"} or type(text) is not str or len(text) > 500
                or not text.strip() or any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)):
            raise ValueError("请输入 1 到 500 字的发言")
        return
    if "save" in prompt and action.keys() == {"save"} and action["save"] is True:
        return
    if (action.keys() != {"target"} or type(action["target"]) is not int
            or action["target"] not in prompt["targets"]):
        raise ValueError("此时不能选择该目标")


class Game:
    def __init__(self, size: int, human: int, seed: int | None = None, sheriff: bool | None = None):
        if type(size) is not int or size not in (9, 12):
            raise ValueError("仅支持 9 人或 12 人局")
        if type(human) is not int or not 1 <= human <= size:
            raise ValueError("座位号超出范围")
        if sheriff is not None and type(sheriff) is not bool:
            raise ValueError("警长模式参数不正确")

        self.size = size
        self.human = human
        self.sheriff_enabled = size == 12 if sheriff is None else sheriff
        self.sheriff = 0
        self._rng = Random(randbits(128) if seed is None else seed)
        deck = ["wolf", "villager"] * (size // 3) + ["seer", "witch", "hunter"]
        if size == 12:
            deck.append("guard")
        self._rng.shuffle(deck)
        self._roles = dict(enumerate(deck, 1))
        self._alive = list(self._roles)
        self._history = []
        self._prompts = {}
        self._checked = set()
        self._antidote = self._poison = True
        self._guarded = 0
        self.day = 0
        self.winner = None
        self._night()

    def _with_role(self, role):
        return [s for s in self._alive if self._roles[s] == role]

    def _event(self, text, kind="judge", seat=0):
        audience = None
        if kind == "private":
            audience = (seat,)
        elif kind == "wolf":
            audience = tuple(self._with_role("wolf"))
        event = dict(day=self.day, kind=kind, seat=seat, text=text)
        self._history.append((audience, event))

    def _ask(self, seat, kind, text, targets=(), **extra):
        self._prompts[seat] = dict(kind=kind, text=text, targets=list(targets), **extra)

    @staticmethod
    def _copy_prompt(prompt):
        return {**prompt, "targets": prompt["targets"].copy()}

    def pending(self) -> dict[int, dict]:
        return {s: self._copy_prompt(p) for s, p in self._prompts.items()}

    def view(self, seat: int) -> dict:
        if type(seat) is not int or seat not in self._roles:
            raise ValueError("座位号不正确")
        role = self._roles[seat]
        events = [e.copy() for audience, e in self._history if audience is None or seat in audience]
        wolves = [s for s, r in self._roles.items() if r == "wolf"] if role == "wolf" else []
        prompt = self._prompts.get(seat)
        return dict(
            size=self.size, seat=seat, role=role, day=self.day, phase=self.phase,
            sheriff=self.sheriff, sheriff_enabled=self.sheriff_enabled,
            alive=self._alive.copy(), wolves=wolves, events=events,
            prompt=self._copy_prompt(prompt) if prompt else None, winner=self.winner,
            roles=self._roles.copy() if self.winner else None,
            review=[e.copy() for _, e in self._history] if self.winner else None,
        )

    def resolve(self, actions: dict[int, dict]) -> None:
        if (not self._prompts or type(actions) is not dict or actions.keys() != self._prompts.keys()
                or any(type(s) is not int for s in actions)):
            raise ValueError("请仅提交当前所有待行动玩家的决定")
        # Check every decision before changing any game state, including random state.
        for s, p in self._prompts.items():
            validate_action(p, actions[s])
        prompts, self._prompts = self._prompts, {}
        match self._turn:
            case "wolf_chat":
                self._wolf_chat(actions)
            case "skills":
                self._skills(actions, prompts)
            case "witch":
                seat, action = next(iter(actions.items()))
                self._witch(seat, action)
            case "shoot":
                seat, action = next(iter(actions.items()))
                target = action["target"]
                if target:
                    self._event(f"猎人{seat}号开枪，{target}号出局。")
                    self._alive.remove(target)
                    self._deaths.append(target)
                else:
                    self._event("你放弃了开枪。", "private", seat)
                self._after_deaths()
            case "vote":
                self._vote(actions)
            case "run":
                self._signups(actions)
            case "withdraw":
                self._withdrawals(actions)
            case "elect":
                self._election_result(actions)
            case "transfer":
                former = self.sheriff
                self.sheriff = actions[former]["target"]
                self._event(f"{former}号将警徽交给{self.sheriff}号。" if self.sheriff else f"{former}号撕毁警徽。")
                self._after_deaths()
            case "direction":
                self._discussion(actions[self.sheriff]["target"])
            case "speech" | "last_words" | "pk" | "campaign" | "election_pk":
                seat, action = next(iter(actions.items()))
                if action.get("explode"):
                    self._explode(seat)
                    return
                self._event(action["text"].strip(), "speech", seat)
                self._next_speaker()

    def _night(self):
        if self.day >= MAX_DAY:
            self._end("draw", f"已满{MAX_DAY}天，双方平局。")
            return
        self.day += 1
        self.phase = "night"
        self._exploded = False
        self._event(f"第{self.day}夜，天黑请闭眼。")
        self._turn = "wolf_chat"
        for s in self._with_role("wolf"):
            self._ask(s, "wolf_chat", "狼人夜聊，和队友商量战术。所有人发言后一起投刀。")

    def _wolf_chat(self, actions):
        self._turn = "skills"
        for s in self._with_role("wolf"):
            self._event(actions[s]["text"].strip(), "wolf", s)
            self._ask(s, "kill", "请选择今晚的袭击目标，可以自刀或弃票。", self._alive + [0])
        for s in self._with_role("seer"):
            targets = [t for t in self._alive if t != s and t not in self._checked]
            if targets:
                self._ask(s, "inspect", "请选择一名未查验过的玩家，查验其阵营。", targets)
        for s in self._with_role("guard"):
            targets = [t for t in self._alive if t != self._guarded]
            self._ask(s, "guard", "请选择守护目标或空守，不可连续两晚守护同一人。", targets + [0])

    def _skills(self, actions, prompts):
        # All decisions use the same pre-resolution snapshot.
        leaders = _tally({s: actions[s] for s in self._with_role("wolf")})
        self._victim = self._rng.choice(leaders) if leaders else 0
        self._event(f"狼队决定袭击{self._victim}号。" if self._victim else "狼队选择空刀。", "wolf")
        self._guarded = 0
        for s, prompt in prompts.items():
            target = actions[s]["target"]
            if prompt["kind"] == "inspect":
                self._checked.add(target)
                team = "狼人" if self._roles[target] == "wolf" else "好人"
                self._event(f"查验结果：{target}号是{team}。", "private", s)
            elif prompt["kind"] == "guard":
                self._guarded = target
                self._event(f"你守护了{target}号。" if target else "你选择了空守。", "private", s)

        witches = self._with_role("witch")
        if not witches or not (self._antidote or self._poison):
            self._dawn()
            return
        self._turn = "witch"
        witch = witches[0]
        save = {}
        if self._antidote:
            if not self._victim:
                info = "今晚无人被袭击。"
            elif self._victim == witch and self.day > 1:
                info = "今晚你被袭击，仅首夜可自救。"
            else:
                info = f"今晚{self._victim}号被袭击。"
                save["save"] = self._victim
        else:
            info = "解药已用完，今晚无法获知刀口。"
        self._event(info, "private", witch)
        targets = [t for t in self._alive if t != witch] if self._poison else []
        hint = "请选择用药或跳过，每晚限用一瓶药。" if self._poison else "毒药已用完。"
        self._ask(witch, "witch", info + hint, targets + [0], **save)

    def _witch(self, seat, action):
        if action.get("save"):
            self._event(f"你救了{self._victim}号。", "private", seat)
            self._antidote = False
            self._dawn(saved=True)
        elif target := action["target"]:
            self._event(f"你毒了{target}号。", "private", seat)
            self._poison = False
            self._dawn(poisoned=target)
        else:
            self._event("你没有用药。", "private", seat)
            self._dawn()

    def _dawn(self, saved=False, poisoned=0):
        self.phase = "day"
        deaths = {poisoned} if poisoned else set()
        if self._victim and (self._victim == self._guarded) == saved:
            # No protection, or both guard and antidote.
            deaths.add(self._victim)
        self._night_deaths = sorted(deaths)
        self._poisoned = poisoned
        if self.day == 1 and self.sheriff_enabled:
            # Nobody, including the people about to die, sees deaths before the election.
            self._turn = "run"
            self._event("天亮了。公布昨夜结果前，请决定是否上警。")
            for s in self._alive:
                self._ask(s, "run", "是否参加警长竞选？选择自己上警，选 0 不上警。", [s, 0])
        else:
            self._announce_dawn()

    def _announce_dawn(self):
        deaths = self._night_deaths
        self._event(f"第{self.day}天。" + (f"昨夜{_numbers(deaths)}出局。" if deaths else "昨夜是平安夜。"))
        self._eliminate(deaths.copy(), by_night=True, poisoned=self._poisoned)

    def _signups(self, actions):
        candidates = [s for s in self._alive if actions[s]["target"]]
        self._electors = [s for s in self._alive if s not in candidates]
        if not candidates:
            self._event("无人上警，警徽流失。")
            self._announce_dawn()
        else:
            self._rng.shuffle(candidates)
            self._candidates = candidates
            self._queue = candidates.copy()
            self._turn = "campaign"
            self._event(f"上警玩家按{_numbers(candidates)}的顺序发言。")
            self._next_speaker()

    def _withdrawals(self, actions):
        withdrawn = [s for s in self._candidates if actions[s]["target"]]
        if withdrawn:
            self._event(f"{_numbers(withdrawn)}退水。")
        remaining = [s for s in self._candidates if s not in withdrawn]
        if len(remaining) == 1:
            self._award(remaining[0])
        elif not remaining or not self._electors:
            self._event(("无人继续竞选" if not remaining else "无人可投票") + "，警徽流失。")
            self._announce_dawn()
        else:
            self._candidates = remaining
            self._poll_sheriff(runoff=False)

    def _poll_sheriff(self, runoff):
        self._turn = "elect"
        self._runoff = runoff
        self._event("请警下玩家" + ("复投。" if runoff else "投票选出警长。"))
        for s in self._electors:
            self._ask(s, "elect", "请选择警长或弃票。", sorted(self._candidates) + [0])

    def _election_result(self, actions):
        self._ballots("警长复投" if self._runoff else "警长投票", actions)
        leaders = _tally(actions)
        if len(leaders) == 1:
            self._award(leaders[0])
        elif leaders and not self._runoff:
            self._turn = "election_pk"
            self._event(f"警长竞选平票，请{_numbers(leaders)}依次发言。")
            self._candidates = leaders
            self._queue = leaders.copy()
            self._next_speaker()
        else:
            self._event(("警长复投平票" if leaders else "全员弃票") + "，警徽流失。")
            self._announce_dawn()

    def _award(self, seat):
        self.sheriff = seat
        self._event(f"{seat}号当选警长，放逐票计一点五票。")
        self._announce_dawn()

    def _explode(self, seat):
        self._exploded = True
        self._event(f"{seat}号狼人自爆，结束今天的讨论。")
        if self._turn in ("campaign", "election_pk"):
            self._event("警长竞选中止，警徽流失。")
            self._alive.remove(seat)
            self._announce_dawn()
        else:
            if self.sheriff == seat:
                self.sheriff = 0
                self._event("警长自爆，警徽流失。")
            self._eliminate([seat])

    def _eliminate(self, deaths, by_night=False, poisoned=0):
        self._by_night = by_night
        self._deaths = deaths
        self._alive = [s for s in self._alive if s not in deaths]
        for seat in deaths:
            if self._roles[seat] == "hunter" and seat != poisoned and self._alive:
                self._turn = "shoot"
                self._ask(seat, "shoot", "你已出局，选择一名存活玩家开枪或放弃。", self._alive + [0])
                return
        self._after_deaths()

    def _end(self, winner, text):
        self.phase = "over"
        self.winner = winner
        self._event(text)

    def _after_deaths(self):
        if not self._with_role("wolf"):
            self._end("good", "所有狼人已出局，好人阵营获胜。")
        elif not self._with_role("villager"):
            self._end("wolves", "所有平民已出局，狼人阵营获胜。")
        elif not any(self._roles[s] not in {"wolf", "villager"} for s in self._alive):
            self._end("wolves", "所有神职已出局，狼人阵营获胜。")
        elif self._exploded:
            self._night()
        elif self.sheriff and self.sheriff not in self._alive:
            self._turn = "transfer"
            self._event("警长出局，请移交或撕毁警徽。")
            self._ask(self.sheriff, "transfer", "请选择继任警长或撕毁警徽。", self._alive + [0])
        else:
            self._turn = "last_words"
            self._queue = self._deaths.copy() if self.day == 1 or not self._by_night else []
            if self._queue:
                self._event(f"请{_numbers(self._queue)}留遗言。")
            self._next_speaker()

    def _next_speaker(self):
        if self._queue:
            seat = self._queue.pop(0)
            hint = {
                "last_words": "请留下你的遗言。",
                "speech": "轮到你发言，请说明你的判断。",
                "pk": "平票发言，请为自己辩护。",
                "campaign": "请进行警长竞选发言。",
                "election_pk": "警长竞选平票，请再次发言。",
            }[self._turn]
            if self._turn == "speech" and seat == self.sheriff:
                hint = "警长最后发言，请给出归票建议。"
            can_explode = self._roles[seat] == "wolf" and self._turn != "last_words"
            self._ask(seat, self._turn, hint, **({"explode": True} if can_explode else {}))
        elif self._turn == "campaign":
            self._turn = "withdraw"
            self._event("竞选发言结束，请上警玩家决定是否退水。")
            for s in self._candidates:
                self._ask(s, "withdraw", "选择自己退水，选 0 继续竞选。退水后不能投警长票。", [s, 0])
        elif self._turn == "election_pk":
            self._poll_sheriff(runoff=True)
        elif self._turn == "last_words":
            if not self._by_night:
                self._night()
            elif self.sheriff:
                self._turn = "direction"
                self._event("请警长选择发言方向。")
                self._ask(self.sheriff, "direction", "请选择发言方向，1 为顺时针，2 为逆时针。你将最后发言。", [1, 2])
            else:
                self._discussion()
        else:
            self._start_vote(runoff=self._turn == "pk")

    def _discussion(self, direction=1):
        seats = self._alive if direction == 1 else self._alive[::-1]
        start = seats.index(self.sheriff) + 1 if self.sheriff else self._rng.randrange(len(seats))
        self._queue = seats[start:] + seats[:start]
        self._turn = "speech"
        order = "顺时针" if direction == 1 else "逆时针"
        self._event(f"从{self._queue[0]}号开始，按{order}方向发言。")
        self._next_speaker()

    def _start_vote(self, runoff):
        self._turn = "vote"
        self._runoff = runoff
        targets = self._tied if runoff else self._alive
        self._event("请非平票玩家复投。" if runoff else "发言结束，请投票放逐。")
        for s in self._alive:
            if not runoff or s not in targets:
                self._ask(s, "vote", "请选择要放逐的玩家或弃票。", [t for t in targets if t != s] + [0])

    def _ballots(self, label, actions):
        ballots = []
        for s in sorted(actions):
            target = actions[s]["target"]
            ballots.append(f"{s}号→" + (f"{target}号" if target else "弃票"))
        self._event(f"{label}：{'，'.join(ballots)}。", "vote")

    def _vote(self, actions):
        self._ballots("平票复投" if self._runoff else "放逐投票", actions)
        leaders = _tally(actions, self.sheriff)
        if len(leaders) == 1:
            self._event(f"{leaders[0]}号被放逐。")
            self._eliminate(leaders)
        elif not self._runoff and 1 < len(leaders) < len(self._alive):
            self._tied = leaders
            self._queue = leaders.copy()
            self._turn = "pk"
            self._event(f"{_numbers(leaders)}平票，请依次进行平票发言。")
            self._next_speaker()
        else:
            self._event(("平票" if leaders else "全员弃票") + "，今日无人被放逐。")
            self._night()
