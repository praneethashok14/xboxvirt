import unittest
from types import SimpleNamespace

from evdev import ecodes as e
from evdev import ff

from tests.fakes import FakeDevice, event
from xboxvirt.pad import NAME, PRODUCT, VENDOR, PadPool, VirtualPad, capabilities
from xboxvirt.protocol import BIT, PadState


class CapabilitiesTest(unittest.TestCase):
    def test_looks_like_xbox_360_pad(self):
        self.assertEqual((VENDOR, PRODUCT), (0x045E, 0x028E))
        self.assertEqual(NAME, "Microsoft X-Box 360 pad")
        caps = capabilities()
        keys = set(caps[e.EV_KEY])
        for code in (e.BTN_A, e.BTN_B, e.BTN_X, e.BTN_Y, e.BTN_TL, e.BTN_TR,
                     e.BTN_SELECT, e.BTN_START, e.BTN_MODE, e.BTN_THUMBL, e.BTN_THUMBR):
            self.assertIn(code, keys)
        axes = dict(caps[e.EV_ABS])
        self.assertEqual((axes[e.ABS_X].min, axes[e.ABS_X].max), (-32768, 32767))
        self.assertEqual((axes[e.ABS_Z].min, axes[e.ABS_Z].max), (0, 255))
        self.assertEqual((axes[e.ABS_HAT0X].min, axes[e.ABS_HAT0X].max), (-1, 1))
        self.assertIn(e.FF_RUMBLE, caps[e.EV_FF])


class VirtualPadTest(unittest.TestCase):
    def setUp(self):
        self.dev = FakeDevice()
        self.rumbles = []
        self.pad = VirtualPad(self.dev, on_rumble=lambda *a: self.rumbles.append(a))

    def test_only_changes_are_written(self):
        self.pad.apply(PadState.from_message({"b": BIT["A"], "lx": 1}))
        self.assertIn((e.EV_KEY, e.BTN_A, 1), self.dev.events)
        self.assertIn((e.EV_ABS, e.ABS_X, 32767), self.dev.events)
        self.assertEqual(len(self.dev.events), 2)
        self.assertEqual(self.dev.syns, 1)

        self.dev.events.clear()
        self.assertFalse(self.pad.apply(PadState.from_message({"b": BIT["A"], "lx": 1})))
        self.assertEqual(self.dev.events, [])
        self.assertEqual(self.dev.syns, 1)

    def test_face_buttons_follow_xpad_codes(self):
        self.pad.apply(PadState.from_message({"b": BIT["X"] | BIT["Y"]}))
        self.assertIn((e.EV_KEY, e.BTN_NORTH, 1), self.dev.events)  # == BTN_X
        self.assertIn((e.EV_KEY, e.BTN_WEST, 1), self.dev.events)   # == BTN_Y

    def test_dpad_is_a_hat(self):
        self.pad.apply(PadState.from_message({"b": BIT["UP"] | BIT["RIGHT"]}))
        self.assertIn((e.EV_ABS, e.ABS_HAT0X, 1), self.dev.events)
        self.assertIn((e.EV_ABS, e.ABS_HAT0Y, -1), self.dev.events)

    def test_triggers(self):
        self.pad.apply(PadState.from_message({"lt": 1, "rt": 0.5}))
        self.assertIn((e.EV_ABS, e.ABS_Z, 255), self.dev.events)
        self.assertIn((e.EV_ABS, e.ABS_RZ, 128), self.dev.events)

    def test_release_all(self):
        self.pad.apply(PadState.from_message({"b": BIT["B"], "ry": -1, "rt": 1}))
        self.dev.events.clear()
        self.pad.release_all()
        self.assertIn((e.EV_KEY, e.BTN_B, 0), self.dev.events)
        self.assertIn((e.EV_ABS, e.ABS_RY, 0), self.dev.events)
        self.assertIn((e.EV_ABS, e.ABS_RZ, 0), self.dev.events)

    def test_close_releases_and_closes(self):
        self.pad.apply(PadState.from_message({"b": BIT["A"]}))
        self.pad.close()
        self.assertIn((e.EV_KEY, e.BTN_A, 0), self.dev.events)
        self.assertTrue(self.dev.closed)

    def _upload(self, request_id, effect_id, strong, weak, length):
        effect = ff.Effect(e.FF_RUMBLE, effect_id, 0, ff.Trigger(0, 0), ff.Replay(length, 0),
                           ff.EffectType(ff_rumble_effect=ff.Rumble(strong, weak)))
        upload = ff.UInputUpload()
        upload.request_id = request_id
        upload.effect = effect
        self.dev.uploads[request_id] = upload
        self.dev.pending.append(event(e.EV_UINPUT, e.UI_FF_UPLOAD, request_id))

    def test_rumble_upload_play_stop_erase(self):
        self._upload(1, 3, 0xFFFF, 0x8000, 250)
        self.pad.handle_ff_events()
        self.assertEqual(self.dev.ended, [("upload", 0)])

        self.dev.pending.append(event(e.EV_FF, 3, 1))
        self.pad.handle_ff_events()
        strong, weak, ms = self.rumbles[-1]
        self.assertAlmostEqual(strong, 1.0)
        self.assertAlmostEqual(weak, 0x8000 / 0xFFFF)
        self.assertEqual(ms, 250)

        self.dev.pending.append(event(e.EV_FF, 3, 0))
        self.pad.handle_ff_events()
        self.assertEqual(self.rumbles[-1], (0.0, 0.0, 0))

        erase = SimpleNamespace(request_id=2, retval=-1, effect_id=3)
        self.dev.erases[2] = erase
        self.dev.pending.append(event(e.EV_UINPUT, e.UI_FF_ERASE, 2))
        self.pad.handle_ff_events()
        self.assertEqual(self.dev.ended[-1], ("erase", 0))
        self.assertNotIn(3, self.pad._effects)

    def test_gain_scales_rumble(self):
        self._upload(1, 0, 0xFFFF, 0, 100)
        self.dev.pending.append(event(e.EV_FF, e.FF_GAIN, 0x7FFF))
        self.dev.pending.append(event(e.EV_FF, 0, 1))
        self.pad.handle_ff_events()
        self.assertAlmostEqual(self.rumbles[-1][0], 0.5, places=2)

    def test_infinite_effect_gets_a_length(self):
        self._upload(1, 0, 0xFFFF, 0xFFFF, 0)
        self.dev.pending.append(event(e.EV_FF, 0, 1))
        self.pad.handle_ff_events()
        self.assertEqual(self.rumbles[-1][2], 1000)

    def test_no_events_is_fine(self):
        self.pad.handle_ff_events()
        self.assertEqual(self.rumbles, [])


class PadPoolTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.made = []

        def factory(player):
            pad = VirtualPad(FakeDevice(), player=player)
            self.made.append(pad)
            return pad

        self.pool = PadPool(factory, max_players=2, grace=10, clock=lambda: self.now)

    def test_slots_fill_and_refuse(self):
        a, b, c = object(), object(), object()
        self.assertEqual(self.pool.claim("a", a)[0], 1)
        self.assertEqual(self.pool.claim("b", b)[0], 2)
        self.assertEqual(self.pool.claim("c", c), (None, None))

    def test_same_phone_gets_same_pad_back(self):
        first, second = object(), object()
        player, pad = self.pool.claim("phone", first)
        self.pool.release(player, first)
        self.now = 5
        player2, pad2 = self.pool.claim("phone", second)
        self.assertEqual((player2, pad2), (player, pad))
        self.assertIs(self.pool.owner_of(player), second)
        self.assertEqual(len(self.made), 1)

    def test_pad_closed_after_grace(self):
        owner = object()
        player, pad = self.pool.claim("phone", owner)
        self.pool.release(player, owner)
        self.now = 11
        self.pool.reap()
        self.assertNotIn(player, self.pool.slots)
        self.assertTrue(pad.device.closed)

    def test_stale_owner_cannot_release(self):
        old, new = object(), object()
        player, _ = self.pool.claim("phone", old)
        self.pool.claim("phone", new)
        self.pool.release(player, old)
        self.assertIs(self.pool.owner_of(player), new)

    def test_close_all(self):
        self.pool.claim("a", object())
        self.pool.claim("b", object())
        self.pool.close_all()
        self.assertEqual(self.pool.slots, {})
        self.assertTrue(all(p.device.closed for p in self.made))


if __name__ == "__main__":
    unittest.main()
