"""No network, CLI launches or account usage. Match codex exec --json events."""

import asyncio
import json
import os
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from game import codex_player as cli
from game.engine import Game


def packet(action, note="留意2号", before=()):
    payload = json.dumps(dict(action=action, note=note))
    events = [
        {"type": "thread.started"},
        *before,
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": payload}},
        {"type": "turn.completed", "usage": {
            "input_tokens": 666, "cached_input_tokens": 333, "output_tokens": 32,
        }},
    ]
    return 0, b"\n".join(json.dumps(e).encode() for e in events), b""


def view():
    g = Game(9, 5, seed=33)
    return g.view(next(iter(g.pending())))


class CodexTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.v = view()
        self.agent = cli.CodexPlayer(self.v["seat"], "善于辨别真假")
        # Every test, including failures, must remain unable to spawn Codex.
        self.launch = self.enterContext(patch.object(asyncio, "create_subprocess_exec"))
        self.enterContext(patch.object(cli, "_SLOTS", asyncio.Semaphore(3)))

    async def test_authenticates_chatgpt_only(self):
        with patch.object(cli, "_invoke") as invoke:
            invoke.return_value = 0, b"", b"Warning\nLogged in using ChatGPT\n"
            self.assertTrue(await cli.status())
            invoke.assert_awaited_once()
            for code, out in ((1, b"Logged in using ChatGPT"), (0, b"Not logged in"),
                              (0, b"Logged in using an API key"), (0, b"unexpected")):
                invoke.reset_mock()
                invoke.return_value = code, out, b""
                with self.assertRaisesRegex(cli.CodexError, "ChatGPT"):
                    await self.agent.decide(self.v)
                self.assertEqual(invoke.await_count, 1)
                self.assertEqual(invoke.call_args.args[1], ["login", "status"])

    async def test_only_filtered_stdin_in_clean_dir(self):
        self.v["roles"] = {5: "NO_ROLE_TABLE"}
        self.v["review"] = ["NO_REVIEW"]
        self.v["events"].append(dict(day=1, seat=99, kind="private", text="NO_OTHER_SECRET"))
        self.v["events"].append(dict(day=1, seat=2, kind="speech", text="我认3号"))
        invocation_dirs = []

        async def launch(*args, **kw):
            process = MagicMock(returncode=0)
            cwd, env = Path(kw["cwd"]), kw["env"]
            self.assertEqual(list(cwd.iterdir()), [])
            self.assertNotIn(cwd, invocation_dirs)
            invocation_dirs.append(cwd)
            self.assertEqual(set(env), {"PATH", "CODEX_HOME", "HOME", "TMPDIR", "LANG"})
            self.assertEqual(args[0], "codex")
            if args[1] == "login":
                process.communicate = AsyncMock(return_value=(b"", b"Logged in using ChatGPT\n"))
            else:
                self.assertEqual(args[1], "exec")
                self.assertEqual(args[-1], "-")
                self.assertNotIn("我认3号", " ".join(args))
                for arg in ("--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                            "read-only", 'forced_login_method="chatgpt"', 'web_search="disabled"',
                            "memories.use_memories=false", "skills.include_instructions=false",
                            "skip_host_skill_discovery", "mcp_servers={}"):
                    self.assertIn(arg, args)
                for feature in ("shell_tool", "plugins", "browser_use", "computer_use",
                                "multi_agent", "apps", "view_image", "hooks", "memories"):
                    self.assertEqual(args[args.index(feature)-1], "--disable")
                schema = Path(args[args.index("--output-schema")+1])
                self.assertFalse(json.loads(schema.read_text())["additionalProperties"])
                async def answer(data):
                    text = data.decode()
                    self.assertIn("我认3号", text)
                    self.assertNotIn("NO_", text)
                    self.assertEqual("留意2号" in text, bool(self.agent.notes))
                    return packet({"text": "过"}, before=[{
                        "type": "item.completed", "item": {"type": "error", "message": "unstable flag"},
                    }])[1:]
                process.communicate = answer
            return process

        self.launch.side_effect = launch
        with patch.dict(os.environ, OPENAI_API_KEY="DO_NOT_PASS", CUSTOM_TOKEN="DO_NOT_PASS"):
            for _ in range(2):
                self.assertEqual(await self.agent.decide(self.v), {"text": "过"})
        self.assertTrue(all(not folder.exists() for folder in invocation_dirs))
        self.assertEqual(self.agent.usage, dict(calls=2, input=1332, cached=666, output=64))
        self.assertEqual(self.agent.warnings, ["CLI 实验性功能提示"])

    async def test_invalid_action_or_tool_does_not_fallback(self):
        outcomes = [
            packet({"target": 0}), packet({"text": " "}), packet({"text": "过"}, note=""),
            packet({"text": "过"}, before=[{
                "type": "item.started", "item": {"type": "command_execution"},
            }]),
            (1, b"quota exceeded", b"secret"), (1, b"", b"secret"),
            (0, b"secret", b""), (0, b'{"type":"turn.started"}', b""),
        ]
        with patch.object(cli, "status", return_value=True), patch.object(cli, "_invoke") as call:
            for result in outcomes:
                call.return_value = result
                with self.assertRaises(cli.CodexError) as exc:
                    await self.agent.decide(self.v)
                self.assertNotIn("secret", str(exc.exception))
                if b"quota" in result[1]:
                    self.assertIn("额度", str(exc.exception))
                self.assertFalse(self.agent.notes)

    async def test_target_save_and_explosion(self):
        with patch.object(cli, "status", return_value=True), patch.object(cli, "_invoke") as call:
            for prompt, action in (
                ({"kind": "kill", "targets": [1, 2, 0]}, {"target": 2}),
                ({"kind": "witch", "targets": [0], "save": 4}, {"save": True}),
                ({"kind": "pk", "targets": [], "explode": True}, {"explode": True}),
            ):
                call.return_value = packet(action)
                self.assertEqual(await self.agent.decide({**self.v, "prompt": prompt}), action)

    async def test_timeout_and_cancellation_stop_child(self):
        for err, expected in ((TimeoutError, cli.CodexError), (asyncio.CancelledError, asyncio.CancelledError)):
            proc = MagicMock()
            proc.communicate = AsyncMock(side_effect=err)
            proc.wait = AsyncMock()
            proc.returncode = None
            self.launch.return_value = proc
            with patch.object(cli, "status", return_value=True), self.assertRaises(expected):
                await self.agent.decide(self.v)
            proc.kill.assert_called_once()
            proc.wait.assert_awaited_once()

    async def test_three_calls_at_a_time(self):
        active = peak = 0

        async def run(*_):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(.01)
            active -= 1
            return packet({"text": "过"})

        with patch.object(cli, "status", return_value=True), patch.object(cli, "_invoke", side_effect=run):
            await asyncio.gather(*(cli.CodexPlayer(self.v["seat"], "风格").decide(self.v) for _ in range(11)))
        self.assertEqual(peak, 3)

    async def test_rejects_wrong_seat_without_spawning(self):
        with self.assertRaises(cli.CodexError):
            await self.agent.decide({**self.v, "seat": 0})
        self.launch.assert_not_awaited()
