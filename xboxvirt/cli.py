"""Command line: `xboxvirt` starts the host, `xboxvirt check` diagnoses setup."""

import argparse
import logging
import os
import ssl
import sys

from xboxvirt import __version__
from xboxvirt import net

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8888


def build_parser():
    p = argparse.ArgumentParser(
        prog="xboxvirt",
        description="Use your phone as a virtual Xbox 360 controller. Open the "
                    "printed link (or scan the QR code) on a phone on the same Wi-Fi.")
    p.add_argument("--version", action="version", version="xboxvirt " + __version__)
    p.add_argument("--host", default=DEFAULT_HOST,
                   help="address to listen on (default %(default)s, every network)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT,
                   help="port to listen on (default %(default)s)")
    p.add_argument("--players", type=int, default=4, choices=range(1, 9), metavar="1-8",
                   help="how many phones may connect at once (default %(default)s)")
    p.add_argument("--no-tls", action="store_true",
                   help="serve plain HTTP. Tilt steering, fullscreen lock and keeping "
                        "the screen on will not work on the phone.")
    p.add_argument("--new-token", action="store_true",
                   help="make a new pairing link; phones paired before must scan again")
    p.add_argument("--no-qr", action="store_true", help="do not print the QR code")
    p.add_argument("-v", "--verbose", action="store_true", help="log every connection detail")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("check", help="check that virtual controllers can be created")
    return p


def print_qr(url, out=sys.stdout):
    try:
        import qrcode
    except ImportError:
        return
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii(out=out, invert=True)


def check():
    """Explain what is missing for /dev/uinput, if anything. Returns exit code."""
    ok = True
    if not os.path.exists("/dev/uinput"):
        print("✗ /dev/uinput does not exist. Load the module:  sudo modprobe uinput")
        print("  (the package loads it at boot via /usr/lib/modules-load.d/xboxvirt.conf)")
        return 1
    if not os.access("/dev/uinput", os.R_OK | os.W_OK):
        ok = False
        print("✗ You cannot write to /dev/uinput.")
        print("  The package installs a udev rule that gives the logged-in user access.")
        print("  Apply it without rebooting:")
        print("    sudo udevadm control --reload && sudo udevadm trigger --name-match=uinput")
        print("  then log out and back in if it still fails.")
    else:
        print("✓ /dev/uinput is writable")
    try:
        from xboxvirt.pad import open_uinput
        dev = open_uinput(0)
        dev.close()
        print("✓ created and removed a test controller")
    except Exception as exc:
        ok = False
        print("✗ could not create a controller: %s" % exc)
    return 0 if ok else 1


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "check":
        return check()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if not args.verbose:
        logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    from aiohttp import web
    from xboxvirt.pad import PadPool, UInputError, VirtualPad, open_uinput
    from xboxvirt.server import Host

    if not os.access("/dev/uinput", os.R_OK | os.W_OK):
        print("xboxvirt: cannot use /dev/uinput. Run `xboxvirt check` for the fix.",
              file=sys.stderr)
        return 1

    cfg = net.config_dir()
    addresses = net.lan_addresses()
    shown = net.pick_address(args.host, addresses)
    token = net.load_or_create_token(cfg, rotate=args.new_token)
    pin = net.new_pin()

    ssl_ctx = None
    if not args.no_tls:
        try:
            cert, key = net.ensure_certificate(cfg, addresses)
        except Exception as exc:
            print("xboxvirt: could not make the HTTPS certificate in %s: %s: %s\n"
                  "Use --no-tls to skip HTTPS for now." % (cfg, type(exc).__name__, exc),
                  file=sys.stderr)
            return 1
        ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_ctx.load_cert_chain(cert, key)

    scheme = "http" if args.no_tls else "https"
    base = "%s://%s:%d/" % (scheme, shown, args.port)
    link = "%s#t=%s" % (base, token)

    def factory(player):
        try:
            return VirtualPad(open_uinput(player), player=player)
        except UInputError as exc:
            raise RuntimeError(str(exc)) from exc

    pool = PadPool(factory, max_players=args.players)
    host = Host(pool, net.Guard(token, pin))

    print("xboxvirt %s: listening on %s:%d" % (__version__, args.host, args.port))
    if not args.no_qr:
        print_qr(link)
    print("Scan the QR code with your phone, or open this link on it:")
    print("  " + link)
    print("Or open %s and type the code  %s" % (base, pin))
    if len(addresses) > 1 and args.host in ("0.0.0.0", ""):
        print("Other addresses of this PC: " + ", ".join(addresses[1:]))
    if not args.no_tls:
        print("The first time, your phone warns about the certificate: choose "
              "Advanced → Proceed. It is this PC's own certificate.")
    print("Press Ctrl+C to stop.")
    sys.stdout.flush()

    try:
        web.run_app(host.app(), host=args.host or None, port=args.port, ssl_context=ssl_ctx,
                    print=None, access_log=None if not args.verbose else logging.getLogger("aiohttp.access"))
    except OSError as exc:
        print("xboxvirt: cannot listen on %s:%d (%s)" % (args.host, args.port, exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0
