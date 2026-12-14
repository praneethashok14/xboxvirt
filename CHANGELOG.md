# Changelog

## 1.0.2 (2026-12-14)

- iPhone (Safari) support: the tilt permission prompt now appears when you tap
  Play, pinch and double-tap zoom are blocked while playing, the layout fits
  between Safari's toolbars, and the vibration options and Fullscreen button
  are hidden where the phone can't do them. Add to Home Screen works as a
  fullscreen app.
- Fix iPhone "the network connection was lost": the certificate now follows
  Apple's rules (397 days, key usage). Older certificates in
  `~/.config/xboxvirt` are replaced automatically; Safari shows the warning
  once more.

## 1.0.1 (2026-12-14)

- Fix: the HTTPS certificate could not be made on systems with OpenSSL 4
  ("could not make a certificate ... Is openssl installed?"). It is now made
  in Python with python-cryptography, without calling the `openssl` command.
- Certificate errors now show the real reason.

## 1.0.0 (2026-12-14)

First release.

- Phone web controller with two analog sticks, D-pad, A/B/X/Y, LB/RB, LT/RT,
  View, Guide, Menu and stick clicks. Multi-touch, and you can slide a thumb
  across the face buttons.
- The PC sees a real-looking wired Xbox 360 controller (uinput, 045e:028e), so
  Steam, SDL and Proton games work without setup.
- Game rumble is sent back to the phone as vibration.
- Tilt steering for racing games, with range, invert and "set straight".
- Up to 8 phones at once (4 by default), each its own player.
- Listens on 0.0.0.0:8888 over HTTPS with a self-made certificate; prints a QR
  code. Pairing by QR link (remembered) or a 6-digit code (new each start);
  wrong codes lock that device out for a minute.
- A dropped Wi-Fi connection keeps the controller for 10 seconds so games do
  not lose it.
- udev rule and module-load file so normal users can create controllers.
