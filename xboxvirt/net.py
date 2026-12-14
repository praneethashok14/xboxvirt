"""Local network addresses, the self-signed certificate and pairing secrets."""

import datetime
import ipaddress
import json
import os
import secrets
import socket
import subprocess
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
    """IP addresses the certificate covers, or None if it is missing, broken or
    expires within a day."""
    from cryptography import x509
    try:
        cert = x509.load_pem_x509_certificate(Path(cert_path).read_bytes())
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    except (OSError, ValueError, x509.ExtensionNotFound):
        return None
    expires = cert.not_valid_after_utc
    if expires - datetime.timedelta(days=1) < datetime.datetime.now(datetime.timezone.utc):
        return None
    if not _apple_ok(cert):
        return None  # made by an older xboxvirt: make a new one
    return {str(ip) for ip in ext.value.get_values_for_type(x509.IPAddress)}


# iPhones refuse a TLS connection outright ("the network connection was lost")
# if a server certificate breaks Apple's rules, even when you accept the
# warning: at most 398 days valid, SAN for every name/IP, extendedKeyUsage
# serverAuth, P-256 or RSA >= 2048, SHA-256.
VALID_DAYS = 397


def _apple_ok(cert):
    from cryptography import x509
    if cert.not_valid_after_utc - cert.not_valid_before_utc > datetime.timedelta(days=398):
        return False
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return False
    return x509.oid.ExtendedKeyUsageOID.SERVER_AUTH in eku


def ensure_certificate(directory, addresses):
    """Make (or reuse) a self-signed certificate covering every LAN address.

    The phone needs HTTPS for motion sensors, fullscreen lock and the screen
    wake lock. Browsers show a warning once for a self-signed certificate;
    the certificate is kept so the warning is not repeated, and only remade
    when the PC gets a new address.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = directory / "cert.pem", directory / "key.pem"
    wanted = set(addresses) | {"127.0.0.1"}
    have = _cert_ips(cert_path) if key_path.exists() else None
    if have is not None and wanted <= have:
        return cert_path, key_path

    host = socket.gethostname() or "localhost"
    names = [x509.DNSName("localhost")]
    for dns in (host, host + ".local"):
        try:
            names.append(x509.DNSName(dns))
        except ValueError:
            pass
    names += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in sorted(wanted)]

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "xboxvirt on %s" % host[:40])])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now - datetime.timedelta(minutes=5) + datetime.timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                     key_encipherment=False, data_encipherment=False,
                                     key_agreement=True, key_cert_sign=False, crl_sign=False,
                                     encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
                       critical=False)
        .sign(key, hashes.SHA256())
    )

    tmp_key = key_path.with_suffix(".pem.tmp")
    fd = os.open(tmp_key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    os.replace(tmp_key, key_path)
    tmp_cert = cert_path.with_suffix(".pem.tmp")
    tmp_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    os.replace(tmp_cert, cert_path)
    return cert_path, key_path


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
