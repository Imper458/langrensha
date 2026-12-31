"""One player, one filtered view. No game object, shared history or file/tool access."""
from __future__ import annotations

from collections import Counter
import random
import re

from .engine import TEXT_TURNS, validate_action

STYLES = [
    "逻辑派，关注发言前后矛盾", "惜字如金，直给结论", "外向健谈，喜欢向后置位提问",
    "谨慎多疑，习惯留一手", "擅长记票，重视票型", "强势带队，主动归票",
    "温和理性，愿意听辩解", "直觉敏锐，敢于反驳多数", "喜欢换位思考，分析动机",
    "幽默随和，善于化解压力", "行动果断，喜欢施压试探", "慢热细致，善于复盘",
]

_SEAT = r"(?<!\d)(1[0-2]|[1-9])(?!\d)\s*号?"
_CLAIM = re.compile(r"我(?:才|就|真|也)?(?:是|跳|来跳|起跳)(?:个|真|这局的)?预言家|预言家在我")
_REPORT = re.compile(_SEAT + r"\s*(?:是|为|一张|是张|是我的|这张牌是|，)?\s*(查杀|金水)")
_ACCUSATION = re.compile(r"(?:怀疑|我投|我会投|我想投|建议出|想出|先出|票给|票挂|重点看|先盯|归票到)\s*" + _SEAT)
_BLAME = re.compile(_SEAT + r"\s*(?:有问题|像狼|是狼|很可疑|不可信|匪面大|狼面大)")
_SUPPORT = re.compile(r"(?:我认同|我站|支持|我信|我保|跟票|我跟)\s*" + _SEAT)


class _Table:
    """Interpret only facts and claims this seat has heard. Claims can be lies."""

    def __init__(self, view: dict, bias: dict[int, float], style: int):
        self.seat, self.day, self.role = view["seat"], view["day"], view["role"]
        self.alive = set(view["alive"])
        self.team = set(view["wolves"]) if self.role == "wolf" else set()
        self.prompt = view["prompt"]
        self.kind = self.prompt["kind"]
        self.checks: dict[int, bool] = {}  # private inspection => is wolf
        self.saved = None
        self.claims: set[int] = set()
        self.reports: dict[tuple[int, int], bool] = {}
        self.accusations: dict[int, int] = {}
        self.support: dict[int, int] = {}
        self.votes: dict[int, int] = {}
        self.election: dict[int, int] = {}
        self.badges: dict[int, int] = {}
        self.night_deaths: set[int] = set()
        self.plans: list[int] = []
        self.speakers: list[int] = []
        self.style = style
        self.bias = bias
        for event in view["events"]:
            self._read(event)
        self.score = self._suspicion()

    def _read(self, event: dict):
        text, seat, kind = event["text"], event["seat"], event["kind"]
        if kind == "private":
            match = re.search(r"查验结果：" + _SEAT + r"是(狼人|好人)", text)
            if match and self.role == "seer":
                self.checks[int(match[1])] = match[2] == "狼人"
            saved = re.search(r"你救了" + _SEAT, text)
            if saved and self.role == "witch":
                self.saved = int(saved[1])
        elif kind == "wolf" and event["day"] == self.day and seat in self.team:
            plan = re.search(r"(?:刀|袭击|带走)\s*" + _SEAT, text)
            if plan:
                self.plans.append(int(plan[1]))
        elif kind == "judge" and (deaths := re.search(r"昨夜([\d号、]+)出局", text)):
            self.night_deaths.update(map(int, re.findall(r"\d+", deaths[1])))
        elif kind == "judge" and (transfer := re.search(r"(\d+)号将警徽交给(\d+)号", text)):
            self.badges[int(transfer[1])] = int(transfer[2])
        elif kind == "vote":
            votes = {int(a): int(b or 0) for a, b in re.findall(r"(\d+)号→(?:(\d+)号|弃票)", text)}
            if text.startswith("警长"):
                self.election = votes
            else:
                self.votes = votes
        elif kind == "speech":
            if event["day"] == self.day:
                self.speakers.append(seat)
            self.accusations.pop(seat, None)
            self.support.pop(seat, None)
            if _CLAIM.search(text):
                self.claims.add(seat)
            if seat in self.claims:
                for number, result in _REPORT.findall(text):
                    self.reports[seat, int(number)] = result == "查杀"
                for result, number in re.findall(r"(查杀|金水)\s*" + _SEAT, text):
                    self.reports[seat, int(number)] = result == "查杀"
            attack = _ACCUSATION.search(text) or _BLAME.search(text)
            if attack:
                self.accusations[seat] = int(attack[1])
            support = _SUPPORT.search(text)
            if support:
                self.support[seat] = int(support[1])

    def _suspicion(self) -> Counter:
        # A private tendency breaks ties independently for each player. Concrete
        # inspections outrank the table's claims and a mob's accumulated votes.
        scores = Counter(self.bias)
        fallen = self.claims & self.night_deaths
        for claimant in self.claims:
            if self.role == "seer" and claimant != self.seat:
                scores[claimant] += 6
            elif self.role != "wolf":
                scores[claimant] -= 1 if len(self.claims) == 1 else .1
                if fallen and claimant in self.alive:
                    scores[claimant] += 2.7
        for (source, target), red in self.reports.items():
            if source in self.checks and self.checks[source]:
                continue
            if target in {self.seat, self.saved} and red and not self.team:
                scores[source] += 7
            elif target == self.seat and not red and not self.team:
                scores[source] -= 1
            elif red and target in self.night_deaths and not self.team:
                scores[source] += 2.4
            elif target in self.checks and self.checks[target] != red:
                scores[source] += 5
            elif target not in self.team:
                weight = 3.5 if len(self.claims) == 1 else .9 + self.bias.get(source, 0)
                if fallen and not self.team:
                    weight = 4.5 if source in fallen else .1
                scores[target] += weight if red else -weight * .7
        for source, target in self.accusations.items():
            if target == self.seat or target == self.saved:
                scores[source] += 1.1
            elif source not in self.team:
                scores[target] += -.2 if self.style == 7 else .25
        for source, target in self.support.items():
            if self.checks.get(target) or (self.role == "seer" and target in self.claims - {self.seat}):
                scores[source] += 1.2
        for voter, target in self.votes.items():
            if target == self.seat or target == self.saved or self.checks.get(target) is False or target in fallen:
                scores[voter] += 2.3 if self.style in (4, 11) else .95
            if self.checks.get(target):
                scores[voter] -= 1
        if fallen and not self.team:
            for voter, candidate in self.election.items():
                if candidate in self.claims - fallen:
                    scores[voter] += 1.1
                if candidate in fallen:
                    scores[voter] -= .7
            for source, target in self.badges.items():
                if source in self.claims - fallen:
                    scores[target] += 1.5
            for voter, target in self.votes.items():
                if target in self.claims - fallen:
                    scores[voter] -= .8
        if self.saved:
            scores[self.saved] -= 3
        for target, red in self.checks.items():
            scores[target] = 100 if red else -100
        return scores

    def suspect(self, options: set[int]) -> int:
        avoid = {self.seat, *self.team}
        choices = options - avoid - {0}
        if not choices:
            return 0 if 0 in options else min(options)
        return max(sorted(choices), key=self.score.__getitem__)

    def threat(self, options: set[int]) -> int:
        """Wolves prioritize a claimed seer or an opponent pushing a teammate."""
        choices = options - self.team - {0}
        return max(sorted(choices), key=lambda n: (
            n in self.claims, self.accusations.get(n) in self.team, self.bias[n]
        ), default=0)

    def decide_target(self) -> tuple[dict, str]:
        options = set(self.prompt["targets"])
        kind = self.kind
        if kind == "run":
            run = self.role == "seer" or self._wolf_lead() or self.style in (0, 5, 10)
            return {"target": self.seat if run else 0}, "上警争取警徽" if run else "警下听发言"
        if kind == "withdraw":
            stay = self.seat in self.claims or not self.claims
            return {"target": 0 if stay else self.seat}, "继续竞选" if stay else "退水，让预言家争警徽"
        if kind == "direction":
            direction = 1 if self.bias[self.seat] < .5 else 2
            return {"target": direction}, "顺时针发言" if direction == 1 else "逆时针发言"
        if kind in ("elect", "transfer"):
            candidates = options - {0}
            preferred = (self.team & candidates) or (self.claims & candidates)
            if self.role == "seer":
                preferred = {n for n in candidates if self.checks.get(n) is False}
            chosen = min(preferred or candidates, key=self.score.__getitem__, default=0)
            return {"target": chosen}, "把警徽交给有利于本阵营的位置"
        if kind == "kill":
            votes = Counter(n for n in self.plans if n in options - self.team - {0})
            if votes:
                popular = {n for n in votes if votes[n] == max(votes.values())}
                return {"target": self.threat(popular)}, "按狼队夜聊的集中意见投刀"
            return {"target": self.threat(options)}, "优先处理跳预言家或点到队友的人"
        if kind == "guard":
            picks = options - {0}
            target = min(picks, key=lambda n: self.score[n] - (n in self.claims), default=0)
            return {"target": target}, "优先守护可信的预言家或好人"
        if kind == "witch" and self.prompt.get("save"):
            return {"save": True}, f"用解药救下{self.prompt['save']}号"
        target = self.suspect(options)
        if kind == "witch" and (self.day == 1 or self.score[target] < 1.7):
            return {"target": 0}, "线索还不够，暂时不用毒药"
        if kind == "inspect":
            return {"target": target}, "核实未验过的可疑身份"
        if target == 0:
            return {"target": 0}, "没有合适的目标，选择放弃"
        if self.checks.get(target):
            reason = "查验已确认对方是狼"
        elif self.team:
            reason = "避开队友，尝试把票引向好人"
        elif self.votes.get(target) == self.seat:
            reason = "上轮对方投了我"
        else:
            reason = "根据报验、发言和票型，当前最怀疑这个位置"
        return {"target": target}, reason

    def _wolf_lead(self) -> bool:
        candidates = sorted(self.alive & self.team)
        if self.claims & self.team:
            return self.seat in self.claims
        return bool(candidates) and self.day == 1 and self.seat == candidates[sum(self.team) % len(candidates)]

    def _wolf_chat(self) -> str:
        target = self.threat(self.alive)
        if self._wolf_lead() and self.day == 1:
            plan = "我来跳预言家，你们别一起站我这边。"
        elif self._wolf_lead():
            plan = "我接着报验人，有人质疑我就往对跳的人身上打。"
        else:
            plan = (
                "白天我先跟着好人盘，别急着互保。",
                "如果有人接查杀，先看看能不能把票分开。",
                "我明天适当踩一下队友，拉开关系。",
                "我观察一下谁像女巫，有线索明晚再说。",
                "明天分开聊票型，别让人看出绑票。",
            )[(self.style + self.day) % 5]
        if target in self.claims:
            return f"建议刀{target}号，不能让预言家再报一天验人。{plan}"
        return f"我想刀{target}号。{plan}"

    def _seer_speech(self, fake: bool) -> str:
        checks = self.checks.copy()
        if fake:
            checks = {n: red for (s, n), red in self.reports.items() if s == self.seat}
            if len(checks) < self.day:
                picks = self.alive - self.team - checks.keys()
                if picks:
                    target = self.suspect(picks)
                    checks[target] = self.bias[self.seat] > .5 if not checks else not list(checks.values())[-1]
                elif teammates := (self.alive & self.team) - {self.seat} - checks.keys():
                    checks[min(teammates)] = False
        reports = "，".join(f"{n}号{'查杀' if red else '金水'}" for n, red in checks.items())
        reds = [n for n, red in checks.items() if red and n in self.alive]
        others = (self.claims & self.alive) - {self.seat}
        if self.kind == "last_words":
            follow = "记住我留下的验人信息，翻翻之前的票。"
        elif self.kind == "election_pk":
            follow = "再争取一次警徽，警下的朋友看看谁在抱团投票。"
        elif self.kind == "campaign":
            follow = ("警徽请投给我，我会先查站边摇摆的位置。", "我想拿警徽，下一轮从警下验起。",
                      "我上警就是要带队，警下的朋友看清谁在跟我抢警徽。")[self.style % 3]
        elif reds:
            follow = f"今天我建议出{reds[0]}号，别让其他人把票分散了。"
        elif others:
            follow = f"{min(others)}号和我对跳，我会投{min(others)}号。"
        else:
            follow = "谁对我的验人有疑问就直接问，别急着认我。"
        return f"我是预言家，{reports or '这轮没新结果'}。{follow}"

    def _response(self, target: int) -> str:
        """Cite a specific previous move without repeating arbitrary user text."""
        if self.kind == "last_words":
            if self.role == "witch" and self.saved:
                return f"我是女巫，救过{self.saved}号，这条信息留给你们。"
            return "最后留一句，下一轮别只看谁声音大。"
        if self.kind == "pk":
            return "既然平票了，先说清楚我哪句话有问题，别靠跟票把我投出去。"
        if self.reports.get((target, self.seat)):
            return f"我不认这个查杀，{target}号是假的。"
        if target in self.claims and (dead := self.claims & self.night_deaths):
            other = min(dead)
            return (
                f"{other}号跳过预言家，夜里就倒了。跟他对跳的{target}号怎么说？",
                f"{other}号没了，另一个预言家还活着。",
                f"我更信夜里倒牌的{other}号，这个刀口说明问题。",
                f"要盘{other}号是自刀，得有点站得住的依据吧？",
                f"我回看了一下{other}号和{target}号的对跳，夜里倒牌的是{other}号。",
                f"先把预言家的事弄清，{other}号夜里出局这件事很关键。",
            )[self.style % 6]
        for source, holder in self.badges.items():
            if holder == target and source in self.claims - self.night_deaths:
                return f"{source}号出局把警徽给了{target}号，这两人有可能是队友。"
        if self.election.get(target) in self.claims - self.night_deaths and self.night_deaths & self.claims:
            return f"竞选时{target}号给{self.election[target]}号上过票，我想听听理由。"
        if self.votes.get(target) == self.seat:
            return f"上轮{target}号投了我，这一票得解释一下。"
        if self.accusations.get(target) == self.seat:
            return f"{target}号，你点我可以，但不能只给个结论。"
        if target in self.claims and len(self.claims) > 1:
            return f"预言家有对跳，{target}号得再聊聊验人的理由。"
        for (s, t), red in reversed(self.reports.items()):
            if t == target and red:
                return (
                    f"{s}号说{t}号是狼，先看{t}号接下来怎么聊。",
                    f"{s}号这条验人信息我记下了。",
                    f"如果{t}号真是查杀，谁一直在保他？",
                    f"在没听完{t}号的辩解前，我不打算完全相信{s}号。",
                    f"等会儿看看谁跟着{s}号投了。",
                    f"我站{s}号，先处理查杀。",
                )[self.style % 6]
        for seat in reversed(self.speakers):
            if seat == self.seat:
                continue
            if seat in self.accusations:
                suspect = self.accusations[seat]
                if suspect == self.seat:
                    return f"接一下{seat}号的话，你怀疑我，具体是觉得我在保谁？"
                if suspect == target:
                    return f"{seat}号刚才点的{target}号，我也想听听。"
                return f"{seat}号提到的{suspect}号，我先不急着下结论。"
            if seat in self.claims:
                return f"{seat}号这张预言家牌，我想再听一轮。"
            if seat in self.support:
                return f"{seat}号为什么这么快就站了{self.support[seat]}号？"
        return ""

    def speech(self) -> str:
        if self.kind == "wolf_chat":
            return self._wolf_chat()
        if self.role == "seer" or self._wolf_lead():
            return self._seer_speech(self.role == "wolf")
        if self.kind in ("campaign", "election_pk"):
            if self.claims:
                return f"我没验人信息，想听听{min(self.claims)}号接下来的查验计划再决定退不退水。"
            return "我上警是想听听谁有验人信息。没人跳的话，警徽给我，我来梳理票型。"
        n = self.suspect(self.alive)
        response = self._response(n)
        # A player's mannerisms follow their seat for a game, independent of role.
        endings = (
            f"我先盯{n}号，听听他的理由和最后的投票能不能对上。",
            f"重点看{n}号。过。",
            f"我想问问{n}号，你现在最信谁，最不信谁？",
            f"我对{n}号有点疑虑，先留个问号，票还没定。",
            f"我先记下{n}号，等投完票再对一下谁在帮谁。",
            f"我建议出{n}号。有其他意见的，把理由摆出来。",
            f"我想再听听{n}号怎么解释，能说服我的话我会改票。",
            f"我倒想反过来看，{n}号有没有可能是那张狼牌？",
            f"我怀疑{n}号。要是他在狼队，他会想把谁投出去？",
            f"先给{n}号打个问号，有人愿意替他担保吗？",
            f"我先给{n}号一点压力，别光点评，报一个想投的人。",
            f"我暂时把{n}号放进怀疑名单，下一轮再核对。",
        )
        if self.kind == "last_words":
            return response + f"我最放心不下的是{n}号，帮我再看看他。"
        if self.day > 1 and self.votes and self.kind == "speech":
            count = sum(t == n for t in self.votes.values())
            if count and self.style in (0, 4, 8):
                return response + f"上轮{n}号吃了{count}票，这次我想投他。"
            if self.votes.get(n) and self.style in (2, 6, 11) and self.votes[n] != self.seat:
                return response + f"{n}号上次投了{self.votes[n]}号，这票我存疑。"
            if self.style in (1, 5, 10):
                return response + f"今天我票给{n}号。"
        return response + endings[self.style]

    def speak_or_explode(self) -> tuple[dict, str]:
        if self.kind == "wolf_chat":
            return {"text": self.speech()}, f"夜聊建议袭击{self.threat(self.alive)}号"
        exposed = any(t == self.seat and red for (_, t), red in self.reports.items())
        if self.prompt.get("explode") and exposed and self.kind == "pk" and len(self.team & self.alive) > 1:
            return {"explode": True}, "已接查杀且进入平票，自爆阻断讨论"
        if self.role == "seer":
            note = "公布验人，争取信任"
        elif self._wolf_lead():
            note = "悍跳预言家，争夺话语权"
        elif self.kind in ("campaign", "election_pk"):
            note = "试探其他竞选者是否有验人信息"
        else:
            n = self.suspect(self.alive)
            note = f"向{n}号施压，替队友转移注意力" if self.team else f"暂时重点观察{n}号"
        return {"text": self.speech()}, note


class Player:
    """Create a fresh instance for each seat on each deal."""

    def __init__(self, seat: int, style: str, *, seed: int | None = None):
        self.seat = seat
        self.style = style
        self.notes: list[str] = []
        rng = random.Random(seed)
        self._style = STYLES.index(style) if style in STYLES else rng.randrange(len(STYLES))
        self._bias = {i: rng.random() for i in range(1, 13)}

    async def decide(self, view: dict) -> dict:
        if view["seat"] != self.seat or not view["prompt"] or view["phase"] == "over":
            raise ValueError("座位不符或未轮到该玩家")
        prompt = view["prompt"]
        table = _Table(view, self._bias, self._style)
        if table.kind in TEXT_TURNS:
            action, note = table.speak_or_explode()
        else:
            action, note = table.decide_target()
        validate_action(prompt, action)
        self._remember(view, action, note)
        return action

    def _remember(self, view: dict, action: dict, note: str):
        turn = "夜" if view["phase"] == "night" else "天"
        choice = ""
        if "target" in action and view["prompt"]["kind"] not in ("run", "withdraw", "direction"):
            choice = f"，选择{action['target']}号" if action["target"] else "，跳过"
        self.notes.append(f"第{view['day']}{turn} · {note}{choice}")
