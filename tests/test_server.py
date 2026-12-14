import asyncio
import unittest

from aiohttp.test_utils import TestClient, TestServer
from evdev import ecodes as e

from tests.fakes import FakeDevice
from xboxvirt.net import Guard
from xboxvirt.pad import PadPool, VirtualPad
from xboxvirt.protocol import BIT
from xboxvirt.server import Host

TOKEN = "k" * 24
PIN = "424242"


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pads = []

        def factory(player):
            pad = VirtualPad(FakeDevice(), player=player)
            self.pads.append(pad)
            return pad

        self.pool = PadPool(factory, max_players=2, grace=0.2)
        self.host = Host(self.pool, Guard(TOKEN, PIN, max_failures=2), loop_reader=False)
        self.client = TestClient(TestServer(self.host.app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def hello(self, secret=TOKEN, client="phone-1"):
        ws = await self.client.ws_connect("/ws")
        await ws.send_json({"t": "hello", "token": secret, "client": client})
        return ws, await ws.receive_json(timeout=2)

    async def settle(self, pad, check):
        for _ in range(100):
            if check(pad):
                return True
            await asyncio.sleep(0.01)
        return False

    async def test_page_and_files(self):
        r = await self.client.get("/")
        self.assertEqual(r.status, 200)
        body = await r.text()
        self.assertIn("app.js", body)
        self.assertNotIn("{{VERSION}}", body)
        self.assertIn("Content-Security-Policy", r.headers)
        for name in ("app.js", "style.css", "manifest.webmanifest", "icon.svg"):
            self.assertEqual((await self.client.get("/" + name)).status, 200, name)
        self.assertEqual((await self.client.get("/secret.txt")).status, 404)
        self.assertEqual((await self.client.get("/../pyproject.toml")).status, 404)

    async def test_input_reaches_pad(self):
        ws, welcome = await self.hello()
        self.assertEqual(welcome["t"], "welcome")
        self.assertEqual(welcome["player"], 1)
        self.assertNotIn("token", welcome)
        await ws.send_json({"t": "s", "b": BIT["A"], "lx": -1, "rt": 1})
        pad = self.pads[0]
        self.assertTrue(await self.settle(pad, lambda p: p.state.pressed("A")))
        self.assertIn((e.EV_ABS, e.ABS_X, -32767), pad.device.events)
        self.assertIn((e.EV_ABS, e.ABS_RZ, 255), pad.device.events)

        await ws.send_json({"t": "ping", "id": 7})
        self.assertEqual(await ws.receive_json(timeout=2), {"t": "pong", "id": 7})
        await ws.close()

    async def test_pin_pairing_hands_over_token(self):
        ws, welcome = await self.hello(PIN)
        self.assertEqual(welcome["t"], "welcome")
        self.assertEqual(welcome["token"], TOKEN)
        await ws.close()

    async def test_wrong_code_denied_then_locked(self):
        ws, msg = await self.hello("000000")
        self.assertEqual(msg["t"], "denied")
        await ws.close()
        ws, msg = await self.hello("111111")
        await ws.close()
        ws, msg = await self.hello(TOKEN)
        self.assertEqual(msg["t"], "denied")
        self.assertIn("Too many", msg["reason"])
        await ws.close()
        self.assertEqual(self.pads, [])

    async def test_no_input_before_hello(self):
        ws = await self.client.ws_connect("/ws")
        await ws.send_json({"t": "s", "b": BIT["A"]})
        msg = await ws.receive_json(timeout=2)
        self.assertEqual(msg["t"], "denied")
        self.assertEqual(self.pads, [])
        await ws.close()

    async def test_players_and_full(self):
        ws1, w1 = await self.hello(client="a")
        ws2, w2 = await self.hello(client="b")
        ws3, w3 = await self.hello(client="c")
        self.assertEqual((w1["player"], w2["player"]), (1, 2))
        self.assertEqual(w3["t"], "denied")
        for ws in (ws1, ws2, ws3):
            await ws.close()

    async def test_disconnect_releases_and_reconnect_reuses(self):
        ws, _ = await self.hello()
        await ws.send_json({"t": "s", "b": BIT["B"]})
        pad = self.pads[0]
        self.assertTrue(await self.settle(pad, lambda p: p.state.pressed("B")))
        await ws.close()
        self.assertTrue(await self.settle(pad, lambda p: not p.state.pressed("B")))
        ws, welcome = await self.hello()
        self.assertEqual(welcome["player"], 1)
        self.assertEqual(len(self.pads), 1)
        await ws.close()
        # after the grace time the controller is removed
        self.assertTrue(await self.settle(pad, lambda p: p.device.closed))

    async def test_rumble_is_forwarded(self):
        ws, _ = await self.hello()
        self.pads[0].on_rumble(1.0, 0.5, 300)
        msg = await ws.receive_json(timeout=2)
        self.assertEqual(msg, {"t": "rumble", "strong": 1.0, "weak": 0.5, "ms": 300})
        await ws.close()

    async def test_bad_messages_are_ignored(self):
        ws, _ = await self.hello()
        await ws.send_str("not json")
        await ws.send_json([1, 2])
        await ws.send_json({"t": "s", "b": "zzz", "lx": "nan"})
        await ws.send_json({"t": "ping", "id": 1})
        self.assertEqual((await ws.receive_json(timeout=2))["t"], "pong")
        await ws.close()


if __name__ == "__main__":
    unittest.main()
