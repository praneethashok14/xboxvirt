"""Local network addresses, the self-signed certificate and pairing secrets."""

import ipaddress
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "xboxvirt"


def lan_addresses():
    """IPv4 addresses other devices on the LAN can reach, best guess first."""
    found = []

    # The address the kernel would use to reach the internet is almost always
    # the Wi-Fi/Ethernet address. No packet is sent by a UDP connect().
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass

    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                             capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            if "inet" in parts:
                found.append(parts[parts.index("inet") + 1].split("/")[0])
    except (OSError, subprocess.SubprocessError):
        pass

    result = []
    for addr in found:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or addr in result:
            continue
        result.append(addr)
    return result


def pick_address(bind_host, addresses):
    """The address to put in the QR code."""
    if bind_host not in ("0.0.0.0", "", "::"):
        return bind_host
    return addresses[0] if addresses else "127.0.0.1"


# ---- certificate --------------------------------------------------------

def _cert_ips(cert_path):
    try:
        out = subprocess.run(
            ["openssl", "x509", "-in", str(cert_path), "-noout", "-ext", "subjectAltName",
             "-checkend", "86400"],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:  # missing, unreadable or expires within a day
        return None
    return {part.split(":", 1)[1].strip() for part in out.stdout.replace("\n", ",").split(",")
            if part.strip().startswith("IP Address:")}


def ensure_certificate(directory, addresses):
    """Make (or reuse) a self-signed certificate covering every LAN address.

    The phone needs HTTPS for motion sensors, fullscreen lock and the screen
    wake lock. Browsers show a warning once for a self-signed certificate;
    the certificate is kept so the warning is not repeated, and only remade
    when the PC gets a new address.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    cert, key = directory / "cert.pem", directory / "key.pem"
    wanted = set(addresses) | {"127.0.0.1"}
    have = _cert_ips(cert) if key.exists() else None
    if have is not None and wanted <= have:
        return cert, key

    host = socket.gethostname()
    san = ",".join(["DNS:localhost", "DNS:%s" % host, "DNS:%s.local" % host]
                   + ["IP:%s" % ip for ip in sorted(wanted)])
    with tempfile.TemporaryDirectory() as tmp:
        tmp_cert, tmp_key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-nodes", "-days", "825", "-subj", "/CN=xboxvirt on %s" % host,
             "-addext", "subjectAltName=%s" % san,
             "-keyout", str(tmp_key), "-out", str(tmp_cert)],
            check=True, capture_output=True, timeout=30)
        os.chmod(tmp_key, 0o600)
        os.replace(tmp_key, key)
        os.replace(tmp_cert, cert)
    return cert, key


# ---- pairing ------------------------------------------------------------

def load_or_create_token(directory, rotate=False):
    """A long random token, kept between runs so a phone stays paired.

    It goes in the QR code link. `rotate` makes a new one, which unpairs
    every phone.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "token.json"
    if not rotate:
        try:
            token = json.loads(path.read_text())["token"]
            if isinstance(token, str) and len(token) >= 16:
                return token
        except (OSError, ValueError, KeyError, TypeError):
            pass
    token = secrets.token_urlsafe(18)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"token": token}, f)
    return token


def new_pin():
    """A 6-digit code for typing in by hand. New on every start."""
    return "%06d" % secrets.randbelow(1_000_000)


class Guard:
    """Checks pairing secrets and locks out an address after repeated misses."""

    def __init__(self, token, pin, max_failures=5, lockout=60.0, clock=time.monotonic):
        self.token, self.pin = token, pin
        self.max_failures, self.lockout = max_failures, lockout
        self.clock = clock
        self._failures = {}  # ip -> (count, first_failure_time)

    def locked(self, ip):
        count, since = self._failures.get(ip, (0, 0.0))
        if count >= self.max_failures and self.clock() - since < self.lockout:
            return True
        if count and self.clock() - since >= self.lockout:
            self._failures.pop(ip, None)
        return False

    def check(self, ip, secret):
        """True if `secret` is the token or the PIN and `ip` is not locked out."""
        if self.locked(ip):
            return False
        secret = secret if isinstance(secret, str) else ""
        ok = secrets.compare_digest(secret.encode(), self.token.encode()) or (
            len(secret) == 6 and secrets.compare_digest(secret.encode(), self.pin.encode()))
        if ok:
            self._failures.pop(ip, None)
        else:
            count, since = self._failures.get(ip, (0, self.clock()))
            self._failures[ip] = (count + 1, since)
        return ok
