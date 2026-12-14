import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from xboxvirt import net


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.guard = net.Guard("t" * 24, "123456", max_failures=3, lockout=60,
                               clock=lambda: self.now)

    def test_token_and_pin_work(self):
        self.assertTrue(self.guard.check("1.1.1.1", "t" * 24))
        self.assertTrue(self.guard.check("1.1.1.1", "123456"))

    def test_wrong_and_odd_values_fail(self):
        for bad in ("", "000000", "12345", None, 123456, "t" * 23):
            self.assertFalse(self.guard.check("2.2.2.2", bad), bad)

    def test_lockout_then_recovery(self):
        for _ in range(3):
            self.guard.check("3.3.3.3", "000000")
        self.assertTrue(self.guard.locked("3.3.3.3"))
        self.assertFalse(self.guard.check("3.3.3.3", "123456"))  # right code, still locked
        self.assertTrue(self.guard.check("4.4.4.4", "123456"))   # other devices unaffected
        self.now = 61
        self.assertFalse(self.guard.locked("3.3.3.3"))
        self.assertTrue(self.guard.check("3.3.3.3", "123456"))


class SecretsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_token_persists_and_rotates(self):
        a = net.load_or_create_token(self.dir)
        self.assertGreaterEqual(len(a), 16)
        self.assertEqual(net.load_or_create_token(self.dir), a)
        self.assertNotEqual(net.load_or_create_token(self.dir, rotate=True), a)
        self.assertEqual((self.dir / "token.json").stat().st_mode & 0o777, 0o600)

    def test_corrupt_token_file_is_replaced(self):
        (self.dir / "token.json").write_text("{nope")
        self.assertGreaterEqual(len(net.load_or_create_token(self.dir)), 16)

    def test_pin_format(self):
        for _ in range(50):
            pin = net.new_pin()
            self.assertRegex(pin, r"^\d{6}$")

    def test_pick_address(self):
        self.assertEqual(net.pick_address("0.0.0.0", ["192.168.1.9"]), "192.168.1.9")
        self.assertEqual(net.pick_address("0.0.0.0", []), "127.0.0.1")
        self.assertEqual(net.pick_address("10.0.0.2", ["192.168.1.9"]), "10.0.0.2")


class CertificateTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_certificate_covers_addresses_and_is_reused(self):
        cert, key = net.ensure_certificate(self.dir, ["192.168.1.20"])
        self.assertEqual(net._cert_ips(cert), {"192.168.1.20", "127.0.0.1"})
        if shutil.which("openssl"):  # also readable by openssl itself
            text = subprocess.run(["openssl", "x509", "-in", str(cert), "-noout", "-text"],
                                  capture_output=True, text=True).stdout
            self.assertIn("IP Address:192.168.1.20", text)
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        before = cert.read_bytes()
        net.ensure_certificate(self.dir, ["192.168.1.20"])
        self.assertEqual(cert.read_bytes(), before)

    def test_new_address_makes_new_certificate(self):
        cert, _ = net.ensure_certificate(self.dir, ["192.168.1.20"])
        before = cert.read_bytes()
        net.ensure_certificate(self.dir, ["10.1.2.3"])
        self.assertNotEqual(cert.read_bytes(), before)
        self.assertEqual(net._cert_ips(cert), {"10.1.2.3", "127.0.0.1"})

    def test_certificate_works_for_tls(self):
        import ssl
        cert, key = net.ensure_certificate(self.dir, ["192.168.1.20"])
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cert, key)

    def test_meets_apple_rules(self):
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import ec
        cert_path, _ = net.ensure_certificate(self.dir, ["192.168.1.20"])
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        self.assertLessEqual((cert.not_valid_after_utc - cert.not_valid_before_utc).days, 398)
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        self.assertIn(x509.oid.ExtendedKeyUsageOID.SERVER_AUTH, eku)
        self.assertIsInstance(cert.public_key().curve, ec.SECP256R1)
        self.assertEqual(cert.signature_hash_algorithm.name, "sha256")

    def test_old_long_lived_certificate_is_replaced(self):
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([])
        now = datetime.datetime.now(datetime.timezone.utc)
        old = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
               .public_key(key.public_key()).serial_number(1)
               .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=825))
               .add_extension(x509.SubjectAlternativeName(
                   [x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]), False)
               .sign(key, hashes.SHA256()))
        (self.dir / "cert.pem").write_bytes(old.public_bytes(serialization.Encoding.PEM))
        (self.dir / "key.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        self.assertIsNone(net._cert_ips(self.dir / "cert.pem"))
        net.ensure_certificate(self.dir, [])
        self.assertNotEqual((self.dir / "cert.pem").read_bytes(),
                            old.public_bytes(serialization.Encoding.PEM))

    def test_broken_certificate_is_replaced(self):
        net.ensure_certificate(self.dir, ["192.168.1.20"])
        (self.dir / "cert.pem").write_text("garbage")
        cert, _ = net.ensure_certificate(self.dir, ["192.168.1.20"])
        self.assertEqual(net._cert_ips(cert), {"192.168.1.20", "127.0.0.1"})


if __name__ == "__main__":
    unittest.main()
