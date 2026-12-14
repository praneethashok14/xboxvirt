import unittest

from xboxvirt.protocol import ALL_BITS, BIT, BUTTONS, PadState, stick, trigger


class ProtocolTest(unittest.TestCase):
    def test_stick_range_and_clamp(self):
        self.assertEqual(stick(0), 0)
        self.assertEqual(stick(1), 32767)
        self.assertEqual(stick(-1), -32767)
        self.assertEqual(stick(5), 32767)
        self.assertEqual(stick("junk"), 0)
        self.assertEqual(stick(float("nan")), 0)
        self.assertEqual(stick(None), 0)

    def test_trigger_range(self):
        self.assertEqual(trigger(0), 0)
        self.assertEqual(trigger(1), 255)
        self.assertEqual(trigger(-3), 0)
        self.assertEqual(trigger(0.5), 128)

    def test_from_message(self):
        s = PadState.from_message({"t": "s", "b": BIT["A"] | BIT["UP"], "lx": 0.5, "rt": 1})
        self.assertTrue(s.pressed("A"))
        self.assertFalse(s.pressed("B"))
        self.assertEqual(s.hat(), (0, -1))
        self.assertEqual(s.lx, 16384)
        self.assertEqual(s.rt, 255)

    def test_garbage_buttons_are_masked(self):
        s = PadState.from_message({"b": -1})
        self.assertEqual(s.buttons, ALL_BITS)
        self.assertEqual(PadState.from_message({"b": "x"}).buttons, 0)

    def test_opposite_dpad_cancels(self):
        s = PadState.from_message({"b": BIT["LEFT"] | BIT["RIGHT"] | BIT["DOWN"]})
        self.assertEqual(s.hat(), (0, 1))

    def test_fifteen_buttons(self):
        self.assertEqual(len(BUTTONS), 15)
        self.assertEqual(len(set(BUTTONS)), 15)


if __name__ == "__main__":
    unittest.main()
