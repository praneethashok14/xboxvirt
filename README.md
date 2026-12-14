# xboxvirt

Use your phone as an Xbox controller for your Linux PC, over Wi-Fi.

Run `xboxvirt` on the PC, scan the QR code with your phone, tap **Play**. The PC
now has a wired **Xbox 360 controller** plugged in, as far as Steam, SDL, Proton
and every other game can tell. No app to install on the phone: it is a web page
served by the PC.

![controller](screenshots/controller.png)

## Features

- Full Xbox layout: two analog sticks, D-pad, A/B/X/Y, LB/RB, LT/RT,
  View/Guide/Menu and LS/RS stick clicks. Multi-touch, and you can slide a thumb
  across the face buttons like on a real pad.
- Shows up as `Microsoft X-Box 360 pad` (045e:028e), the most widely supported
  controller there is, through the kernel's uinput.
- **Rumble**: when a game vibrates the controller, your phone vibrates.
- **Tilt to steer** for racing games, with range, invert and "set straight".
- **Up to 8 players** (4 by default): each phone is its own controller.
- **Pairing**: the QR link is remembered on the phone; or type the 6-digit code
  the PC prints. Other devices on the Wi-Fi cannot send input without it, and
  wrong codes lock that device out for a minute.
- Wi-Fi hiccups: the controller stays plugged in for 10 seconds while the phone
  reconnects, so the game does not drop it.
- Keeps the phone screen on while playing; fullscreen and landscape lock.

## Install

From the AUR:

```sh
paru -S xboxvirt      # or yay -S xboxvirt
```

The package loads the `uinput` module and installs a udev rule that lets the
logged-in user create controllers. If `xboxvirt` says it cannot use
`/dev/uinput` right after installing, run `xboxvirt check` for the fix (or
reboot once).

## Use

```sh
xboxvirt
```

It listens on `0.0.0.0:8888`, prints a QR code, a link and a 6-digit code:

1. Phone and PC on the same Wi-Fi.
2. Scan the QR code (or open the link and type the code).
3. The first time, the phone warns about the certificate. Tap **Advanced →
   Proceed**: it is your PC's own certificate, made on first run.
4. Tap **Play**. Turn the phone sideways.

Tip: in Chrome's menu, **Add to Home screen** gives you a fullscreen icon.

**iPhone:** use Safari. On the certificate warning tap **Show Details → visit
this website**. Allow motion access when asked if you use tilt. iPhones cannot
vibrate from web pages, so there is no rumble there. Share → **Add to Home
Screen** gives fullscreen.

You can also start it from the app menu (opens a terminal), or keep it running
in the background:

```sh
systemctl --user enable --now xboxvirt
journalctl --user -u xboxvirt -n 20     # shows the link and code
```

### Options

| Option | What it does |
| --- | --- |
| `--port 8888` | port to listen on |
| `--host 0.0.0.0` | address to listen on (`0.0.0.0` = every network) |
| `--players 4` | how many phones may connect at once (1–8) |
| `--new-token` | new pairing link; phones paired before must scan again |
| `--no-tls` | plain HTTP. Tilt, fullscreen lock and screen-on stop working |
| `--no-qr` | do not print the QR code |
| `-v` | verbose log |
| `xboxvirt check` | check `/dev/uinput` access |

### Firewall

If the phone cannot connect and you use a firewall, allow the port:

```sh
sudo ufw allow 8888/tcp                                  # ufw (CachyOS default)
sudo firewall-cmd --add-port=8888/tcp --permanent && sudo firewall-cmd --reload   # firewalld
```

### Phone settings (⚙ on the controller)

Tilt to steer, tilt range, invert tilt, set straight, floating sticks, stick
dead zone, buzz on press, game vibration, fullscreen, unpair.

## Testing the controller

`evtest` (pick "Microsoft X-Box 360 pad"), Steam's **Settings → Controller**, or
<https://hardwaretester.com/gamepad> in a browser on the PC.

## How it works

```
phone browser ──HTTPS/WebSocket (0.0.0.0:8888)──▶ xboxvirt (Python, aiohttp)
                                                      │ uinput
                                                      ▼
                                       virtual Xbox 360 pad ──▶ Steam / games
                  ◀── rumble (FF_RUMBLE) ──────────────┘
```

- `xboxvirt/server.py`: serves the page, checks pairing, one WebSocket per phone.
- `xboxvirt/pad.py`: the uinput device and force-feedback handling.
- `xboxvirt/net.py`: LAN address, certificate (`~/.config/xboxvirt/`), pairing.
- `xboxvirt/web/`: the phone page (plain HTML/CSS/JS, strict CSP, no CDN).

The phone sends its whole state on every change (about 60 updates a second at
most); the PC only writes what changed.

## Development

```sh
python -m unittest discover -s tests -t . -v
python -m pyflakes xboxvirt tests
python -m xboxvirt -v
```

## Not affiliated

xboxvirt is not made by or affiliated with Microsoft. "Xbox" is a trademark of
Microsoft; it is used here only to describe the controller layout it emulates.

## License

MIT
