"""A virtual Xbox 360 controller made with Linux uinput.

The device copies what the kernel's xpad driver exposes for a wired Xbox 360
pad (same name, USB ids, buttons and axis ranges), so Steam, SDL games and
Proton see a normal Xbox controller. It also accepts rumble (FF_RUMBLE), which
is passed back to the phone as vibration.
"""

import logging
import time

from xboxvirt.protocol import PadState

log = logging.getLogger(__name__)

NAME = "Microsoft X-Box 360 pad"
VENDOR = 0x045E
PRODUCT = 0x028E
VERSION = 0x0110

# evdev button code name for every protocol button (the D-pad is a hat).
BUTTON_CODES = {
    "A": "BTN_SOUTH",
    "B": "BTN_EAST",
    "X": "BTN_NORTH",
    "Y": "BTN_WEST",
    "LB": "BTN_TL",
    "RB": "BTN_TR",
    "BACK": "BTN_SELECT",
    "START": "BTN_START",
    "GUIDE": "BTN_MODE",
    "LS": "BTN_THUMBL",
    "RS": "BTN_THUMBR",
}

# xpad reports X/Y swapped relative to the face labels:
# BTN_NORTH is "X" and BTN_WEST is "Y" on an Xbox 360 pad.


class UInputError(RuntimeError):
    """/dev/uinput is missing or not writable."""


def _ecodes():
    from evdev import ecodes
    return ecodes


def capabilities():
    """The uinput capability dict for an Xbox 360 pad."""
    from evdev import AbsInfo
    e = _ecodes()
    stick = AbsInfo(value=0, min=-32768, max=32767, fuzz=16, flat=128, resolution=0)
    trig = AbsInfo(value=0, min=0, max=255, fuzz=0, flat=0, resolution=0)
    hat = AbsInfo(value=0, min=-1, max=1, fuzz=0, flat=0, resolution=0)
    return {
        e.EV_KEY: [getattr(e, code) for code in BUTTON_CODES.values()],
        e.EV_ABS: [
            (e.ABS_X, stick), (e.ABS_Y, stick),
            (e.ABS_RX, stick), (e.ABS_RY, stick),
            (e.ABS_Z, trig), (e.ABS_RZ, trig),
            (e.ABS_HAT0X, hat), (e.ABS_HAT0Y, hat),
        ],
        e.EV_FF: [e.FF_RUMBLE, e.FF_PERIODIC, e.FF_SQUARE, e.FF_TRIANGLE,
                  e.FF_SINE, e.FF_GAIN],
    }


def open_uinput(player):
    """Create the kernel device. Raises UInputError with a helpful message."""
    try:
        from evdev import UInput
    except ImportError as exc:  # pragma: no cover - packaging problem
        raise UInputError("python-evdev is not installed") from exc

    class _UInput(UInput):
        # We never read the created /dev/input/eventN ourselves. Skipping the
        # lookup avoids a 2 s wait and a PermissionError on systems where only
        # the game (via the seat's uaccess rules) may open it.
        def _find_device(self, fd):
            return None

    e = _ecodes()
    try:
        return _UInput(
            events=capabilities(),
            name=NAME,
            vendor=VENDOR,
            product=PRODUCT,
            version=VERSION,
            bustype=e.BUS_USB,
            phys="xboxvirt/player%d" % player,
            max_effects=16,
        )
    except Exception as exc:  # evdev raises its own UInputError or OSError
        raise UInputError(
            "Could not create a virtual controller (%s). Run `xboxvirt check` "
            "for help with /dev/uinput permissions." % exc) from exc


class VirtualPad:
    """One player's controller.

    `device` is anything with write(type, code, value), syn() and close().
    Tests pass a fake; real use passes an evdev UInput from open_uinput().
    `on_rumble(strong, weak, ms)` is called when a game plays a rumble effect
    (strong/weak in 0..1, ms 0 means stop).
    """

    def __init__(self, device, player=1, on_rumble=None):
        self.device = device
        self.player = player
        self.on_rumble = on_rumble
        self.state = PadState()
        self._effects = {}
        self._gain = 1.0
        self._e = _ecodes()
        self._codes = {name: getattr(self._e, code) for name, code in BUTTON_CODES.items()}

    # ---- input from the phone -------------------------------------------

    def apply(self, new):
        """Send only what changed since the last state, then one SYN."""
        e, old = self._e, self.state
        changed = False
        for name, code in self._codes.items():
            if new.pressed(name) != old.pressed(name):
                self.device.write(e.EV_KEY, code, int(new.pressed(name)))
                changed = True
        (ox, oy), (nx, ny) = old.hat(), new.hat()
        for code, before, after in (
            (e.ABS_HAT0X, ox, nx), (e.ABS_HAT0Y, oy, ny),
            (e.ABS_X, old.lx, new.lx), (e.ABS_Y, old.ly, new.ly),
            (e.ABS_RX, old.rx, new.rx), (e.ABS_RY, old.ry, new.ry),
            (e.ABS_Z, old.lt, new.lt), (e.ABS_RZ, old.rt, new.rt),
        ):
            if before != after:
                self.device.write(e.EV_ABS, code, after)
                changed = True
        if changed:
            self.device.syn()
        self.state = new
        return changed

    def release_all(self):
        """Let go of everything (phone disconnected or app backgrounded)."""
        self.apply(PadState())

    def close(self):
        try:
            self.release_all()
        finally:
            self.device.close()

    # ---- force feedback from the game -----------------------------------

    def fileno(self):
        return self.device.fileno()

    def handle_ff_events(self):
        """Read pending uinput events and answer force-feedback requests.

        Must be called whenever the device fd is readable: the game's
        upload/erase ioctl blocks until we answer it.
        """
        e = self._e
        try:
            events = list(self.device.read())
        except BlockingIOError:
            return
        for ev in events:
            if ev.type == e.EV_UINPUT:
                if ev.code == e.UI_FF_UPLOAD:
                    upload = self.device.begin_upload(ev.value)
                    upload.retval = 0
                    self._store_effect(upload.effect)
                    self.device.end_upload(upload)
                elif ev.code == e.UI_FF_ERASE:
                    erase = self.device.begin_erase(ev.value)
                    erase.retval = 0
                    self._effects.pop(erase.effect_id, None)
                    self.device.end_erase(erase)
            elif ev.type == e.EV_FF:
                if ev.code == e.FF_GAIN:
                    self._gain = max(0.0, min(1.0, ev.value / 0xFFFF))
                else:
                    self.play_effect(ev.code, ev.value)

    def _store_effect(self, effect):
        e = self._e
        length = int(effect.ff_replay.length) or 0
        if effect.type == e.FF_RUMBLE:
            r = effect.u.ff_rumble_effect
            strong, weak = r.strong_magnitude / 0xFFFF, r.weak_magnitude / 0xFFFF
        elif effect.type == e.FF_PERIODIC:
            mag = abs(effect.u.ff_periodic_effect.magnitude) / 0x7FFF
            strong = weak = min(1.0, mag)
        else:
            strong = weak = 0.0
        self._effects[effect.id] = (strong, weak, length)

    def play_effect(self, effect_id, count):
        strong, weak, length = self._effects.get(effect_id, (0.0, 0.0, 0))
        if count <= 0:
            strong = weak = 0.0
            length = 0
        elif length == 0:
            length = 1000  # "infinite" effects: refreshed by the game
        if self.on_rumble:
            self.on_rumble(strong * self._gain, weak * self._gain, length)


class PadPool:
    """Gives each phone a player slot and keeps a pad alive briefly after a
    disconnect, so a Wi-Fi hiccup does not make the game drop the controller."""

    def __init__(self, factory, max_players=4, grace=10.0, clock=time.monotonic):
        self.factory = factory  # factory(player) -> VirtualPad
        self.max_players = max_players
        self.grace = grace
        self.clock = clock
        self.slots = {}  # player -> {"pad", "client", "owner", "left_at"}

    def claim(self, client_id, owner):
        """Get a pad for client_id. Returns (player, pad) or (None, None) if full."""
        self.reap()
        for player, slot in self.slots.items():
            if client_id and slot["client"] == client_id:
                slot["owner"], slot["left_at"] = owner, None
                return player, slot["pad"]
        for player in range(1, self.max_players + 1):
            if player not in self.slots:
                pad = self.factory(player)
                self.slots[player] = {"pad": pad, "client": client_id,
                                      "owner": owner, "left_at": None}
                return player, pad
        return None, None

    def release(self, player, owner):
        """The phone went away: let go of inputs and start the grace timer."""
        slot = self.slots.get(player)
        if slot and slot["owner"] is owner:
            slot["pad"].release_all()
            slot["owner"], slot["left_at"] = None, self.clock()

    def reap(self):
        """Close pads whose phone has been gone longer than the grace time."""
        now = self.clock()
        for player in [p for p, s in self.slots.items()
                       if s["left_at"] is not None and now - s["left_at"] >= self.grace]:
            self._close(player)

    def close_all(self):
        for player in list(self.slots):
            self._close(player)

    def _close(self, player):
        slot = self.slots.pop(player)
        try:
            slot["pad"].close()
        except Exception:  # pragma: no cover - best effort on shutdown
            log.exception("closing pad %d", player)

    def owner_of(self, player):
        slot = self.slots.get(player)
        return slot["owner"] if slot else None
