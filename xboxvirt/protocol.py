"""Message format shared by the phone page and the host.

The phone sends its whole controller state on every change:

    {"t": "s", "b": <button bitmask>, "lx": -1..1, "ly": -1..1,
     "rx": -1..1, "ry": -1..1, "lt": 0..1, "rt": 0..1}

Stick Y is screen-style: up is negative, like the Linux xpad driver.
"""

# Bit order of the "b" field. Must match BUTTONS in web/app.js.
BUTTONS = (
    "A", "B", "X", "Y",
    "LB", "RB",
    "BACK", "START", "GUIDE",
    "LS", "RS",
    "UP", "DOWN", "LEFT", "RIGHT",
)
BIT = {name: 1 << i for i, name in enumerate(BUTTONS)}
ALL_BITS = (1 << len(BUTTONS)) - 1

STICK_MAX = 32767
TRIGGER_MAX = 255


def _clamp(value, low, high):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    if value != value:  # NaN
        return 0.0
    return max(low, min(high, value))


def stick(value):
    """-1..1 float to a signed 16-bit stick value."""
    return int(round(_clamp(value, -1.0, 1.0) * STICK_MAX))


def trigger(value):
    """0..1 float to an 8-bit trigger value."""
    return int(round(_clamp(value, 0.0, 1.0) * TRIGGER_MAX))


class PadState:
    """Normalised controller state in kernel units."""

    __slots__ = ("buttons", "lx", "ly", "rx", "ry", "lt", "rt")

    def __init__(self, buttons=0, lx=0, ly=0, rx=0, ry=0, lt=0, rt=0):
        self.buttons = buttons
        self.lx, self.ly, self.rx, self.ry = lx, ly, rx, ry
        self.lt, self.rt = lt, rt

    @classmethod
    def from_message(cls, msg):
        try:
            buttons = int(msg.get("b", 0)) & ALL_BITS
        except (TypeError, ValueError):
            buttons = 0
        return cls(
            buttons=buttons,
            lx=stick(msg.get("lx", 0)), ly=stick(msg.get("ly", 0)),
            rx=stick(msg.get("rx", 0)), ry=stick(msg.get("ry", 0)),
            lt=trigger(msg.get("lt", 0)), rt=trigger(msg.get("rt", 0)),
        )

    def pressed(self, name):
        return bool(self.buttons & BIT[name])

    def hat(self):
        """D-pad as (x, y) in -1..1, with opposite directions cancelling."""
        x = int(self.pressed("RIGHT")) - int(self.pressed("LEFT"))
        y = int(self.pressed("DOWN")) - int(self.pressed("UP"))
        return x, y

    def as_tuple(self):
        return (self.buttons, self.lx, self.ly, self.rx, self.ry, self.lt, self.rt)

    def __eq__(self, other):
        return isinstance(other, PadState) and self.as_tuple() == other.as_tuple()

    def __repr__(self):
        return "PadState%r" % (self.as_tuple(),)
