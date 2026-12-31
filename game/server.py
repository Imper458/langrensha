"""One human per table. The browser acknowledges each public step at audio speed."""
from __future__ import annotations

import asyncio
import secrets
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import asr, codex_player
from .engine import Game, TEXT_TURNS, validate_action
from .players import Player, STYLES

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
TableKey = Annotated[str, Header(alias="X-Table")]
Mode = Literal["codex", "practice"]


class Deal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    size: Literal[9, 12]
    seat: int = Field(default=0, ge=0, le=12)
    sheriff: bool
    mode: Mode


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    turn: int = Field(ge=0)
    action: dict | None = None


class Room:
    def __init__(self, deal: Deal):
        human = deal.seat or 1 + secrets.randbelow(deal.size)
        self.game = Game(deal.size, human, sheriff=deal.sheriff)
        self.mode = deal.mode
        self.turn = 0
        self.lock = asyncio.Lock()
        self.touched = time.monotonic()
        self.closed = False
        self.running: set[asyncio.Task] = set()
        self.ready: dict[int, dict] = {}
        # A human night action may resolve before the last hidden batch succeeds.
        self.submitted: tuple[dict, dict] | None = None
        styles = secrets.SystemRandom().sample(STYLES, deal.size)
        actor = codex_player.CodexPlayer if self.mode == "codex" else Player
        self.bots = {i: actor(i, style) for i, style in enumerate(styles, 1) if i != human}

    def state(self):
        if self.submitted:
            # A reconnect resumes the unfinished turn without asking for a second
            # choice or leaking a partially resolved night.
            return {**self.submitted[1], "prompt": None}
        v = self.game.view(self.game.human)
        # Only public speaking order may identify an upcoming bot.
        public = [n for n, p in self.game.pending().items()
                  if p["kind"] in TEXT_TURNS - {"wolf_chat"}]
        v.update(mode=self.mode, turn=self.turn, speaker=public[0] if public else 0)
        if v["winner"]:
            if self.mode == "codex":
                v["usage"] = {k: sum(getattr(b, "usage", {}).get(k, 0) for b in self.bots.values())
                              for k in ("calls", "input", "cached", "output")}
            v["players"] = {s: {"style": b.style, "notes": b.notes} for s, b in self.bots.items()}
        return v

    async def think(self, seat: int):
        # Fresh projections for a simultaneous round. No partial ballots in the input.
        view = self.game.view(seat)
        choice = await self.bots[seat].decide(view)
        validate_action(view["prompt"], choice)
        self.ready[seat] = choice

    async def resolve_batch(self, action: dict | None):
        # A batch failure keeps completed decisions private and reusable on retry.
        human = self.game.human
        self.running = {asyncio.create_task(self.think(s))
                        for s in self.game.pending() if s != human and s not in self.ready}
        try:
            await asyncio.gather(*self.running)
        except BaseException:
            for task in self.running:
                task.cancel()
            await asyncio.gather(*self.running, return_exceptions=True)
            if self.closed:
                raise HTTPException(410, "本局已关闭")
            raise
        finally:
            self.running.clear()
        if action is not None:
            self.ready[human] = action
        self.game.resolve(self.ready)
        self.ready = {}

    async def step(self, req: Step):
        async with self.lock:
            if self.closed:
                raise HTTPException(410, "本局已关闭")
            if req.turn != self.turn or self.game.winner:
                # A delayed/double submission must not consume another turn.
                return self.state()
            before = self.state()
            action = req.action
            if self.submitted:
                # Retry sends the original choice, while reload sends no action.
                if action is not None:
                    original, snapshot = self.submitted
                    validate_action(snapshot["prompt"], action)
                    if action != original:
                        raise HTTPException(422, "本轮操作已经提交，不能更改")
                action = None
            elif before["prompt"]:
                if action is None:
                    raise HTTPException(422, "请先完成本轮操作")
                validate_action(before["prompt"], action)
            elif action is not None:
                raise HTTPException(422, "还没有轮到你行动")

            while True:
                await self.resolve_batch(action)
                after = self.game.view(self.game.human)
                if after["prompt"] or after["winner"]:
                    break
                # Bundle a private result with dawn so the number of turns
                # doesn't reveal whether a witch still has an action.
                same_night = before["phase"] == after["phase"] == "night"
                if not same_night and len(after["events"]) > len(before["events"]):
                    break
                if action is not None:
                    self.submitted = (action, before)
                    action = None

            self.submitted = None
            self.turn += 1
            return self.state()

    def close(self):
        self.closed = True
        for task in self.running:
            task.cancel()


rooms: dict[str, Room] = {}


def lookup(key: str) -> Room:
    room = rooms.get(key)
    if not room:
        raise HTTPException(410, "对局已结束或服务已重启，请返回大厅")
    room.touched = time.monotonic()
    return room


@app.middleware("http")
async def local_only(req: Request, call_next):
    # Protect the local Codex session against cross-site requests and DNS rebinding.
    host = req.headers.get("host", "")
    origin = req.headers.get("origin")
    if (req.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or (origin is not None and origin != f"http://{host}")
            or req.headers.get("sec-fetch-site") == "cross-site"):
        return JSONResponse({"detail": "仅供本机同源访问"}, 403)
    if req.url.path.startswith("/api/") and req.method != "GET":
        max_bytes = 2_880_000 if req.url.path == "/api/asr" else 8192
        length = req.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 8 or int(length) > max_bytes:
            return JSONResponse({"detail": "请求超出长度限制"}, 413)
        if req.url.path != "/api/asr" and req.headers.get("x-moon") != "play":
            return JSONResponse({"detail": "请从游戏页面操作"}, 403)
    res = await call_next(req)
    res.headers["Cache-Control"] = "no-store" if req.url.path.startswith("/api/") else "no-cache"
    res.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                               "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


@app.get("/api/status")
async def status():
    return {"codex": await codex_player.status(), "asr": asr.available()}


@app.post("/api/deal")
async def deal(req: Deal):
    if req.mode == "codex" and not await codex_player.status():
        raise HTTPException(503, "未检测到 Codex 的 ChatGPT 登录，请先执行 codex login")
    for k, r in list(rooms.items()):
        if not r.lock.locked() and time.monotonic() - r.touched > 6 * 3600:
            rooms.pop(k).close()
    if len(rooms) >= 32:
        raise HTTPException(429, "对局已满，请关闭闲置对局")
    key = secrets.token_urlsafe(32)
    try:
        room = Room(req)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
    rooms[key] = room
    return {"key": key, "state": room.state()}


@app.get("/api/table")
async def state(key: TableKey):
    room = lookup(key)
    async with room.lock:
        return lookup(key).state()


@app.post("/api/step")
async def step(req: Step, key: TableKey):
    try:
        return await lookup(key).step(req)
    except codex_player.CodexError as ex:
        raise HTTPException(503, str(ex)) from ex
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex


@app.post("/api/leave")
async def leave(key: TableKey):
    if room := rooms.pop(key, None):
        room.close()
    return {"ok": True}


@app.post("/api/asr")
async def recognize(request: Request):
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(415, "需要 PCM 音频")
    if not asr.available():
        raise HTTPException(503, "离线识别未安装，请使用浏览器语音或打字")
    try:
        return {"text": await asyncio.to_thread(asr.transcribe, await request.body())}
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex


if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="game")
