import shutil
import socket
import ssl
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import server


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.text = server.config(Path("/b/run/nginx"), Path("/b/web"), 18123)

    def test_listens_on_loopback_only(self):
        self.assertIn("listen 127.0.0.1:18123;", self.text)
        self.assertNotIn("0.0.0.0", self.text)

    def test_serves_the_web_root(self):
        self.assertIn('root "/b/web";', self.text)

    def test_stays_in_foreground_so_the_harness_owns_the_process(self):
        self.assertIn("daemon off;", self.text)

    def test_every_runtime_file_lives_in_the_run_directory(self):
        for directive in ("pid", "error_log", "client_body_temp_path", "proxy_temp_path", "fastcgi_temp_path", "uwsgi_temp_path", "scgi_temp_path"):
            with self.subTest(directive):
                self.assertRegex(self.text, rf'{directive} "/b/run/nginx/[a-z.]+";')


class TlsConfigTest(unittest.TestCase):
    def setUp(self):
        certificate = server.Certificate(Path("/b/run/nginx/cert.pem"), Path("/b/run/nginx/key.pem"))
        self.text = server.config(Path("/b/run/nginx"), Path("/b/web"), 18123, certificate)

    def test_listens_with_tls_on_loopback_only(self):
        self.assertIn("listen 127.0.0.1:18123 ssl;", self.text)
        self.assertNotIn("0.0.0.0", self.text)

    def test_names_the_certificate_and_key_of_the_run(self):
        self.assertIn('ssl_certificate "/b/run/nginx/cert.pem";', self.text)
        self.assertIn('ssl_certificate_key "/b/run/nginx/key.pem";', self.text)


class FreePortTest(unittest.TestCase):
    def test_free_port_can_be_bound(self):
        port = server.free_port()
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))

    def test_port_in_use_is_reported(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            self.assertTrue(server.in_use(s.getsockname()[1]))
        self.assertFalse(server.in_use(server.free_port()))


@unittest.skipUnless(shutil.which("nginx"), "nginx is not installed")
class NginxTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        (self.root / "web").mkdir()
        (self.root / "web" / "hello.bin").write_bytes(b"0123456789")

    def tearDown(self):
        self._dir.cleanup()

    def test_serves_byte_ranges_and_frees_the_port_afterwards(self):
        with server.Nginx(self.root / "nginx", self.root / "web", server.free_port()) as nginx:
            request = urllib.request.Request(f"{nginx.endpoint}/hello.bin", headers={"Range": "bytes=2-5"})
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual((response.status, response.read()), (206, b"2345"))
            port = nginx.port
        self.assertFalse(server.in_use(port))

    def test_plain_server_adds_no_trust_to_the_worker_environment(self):
        with server.Nginx(self.root / "nginx", self.root / "web", server.free_port()) as nginx:
            self.assertEqual(nginx.worker_env, {})

    @unittest.skipUnless(shutil.which("openssl"), "openssl is not installed")
    def test_tls_server_is_trusted_only_through_the_certificate_of_the_run(self):
        with server.Nginx(self.root / "nginx", self.root / "web", server.free_port(), tls=True) as nginx:
            self.assertTrue(nginx.endpoint.startswith("https://127.0.0.1:"))
            self.assertEqual(nginx.worker_env, {"SSL_CERT_FILE": str(self.root / "nginx" / "cert.pem")})
            request = urllib.request.Request(f"{nginx.endpoint}/hello.bin", headers={"Range": "bytes=2-5"})
            trusting = ssl.create_default_context(cafile=nginx.worker_env["SSL_CERT_FILE"])
            with urllib.request.urlopen(request, timeout=5, context=trusting) as response:
                self.assertEqual((response.status, response.read()), (206, b"2345"))
            with self.assertRaises(urllib.error.URLError):
                urllib.request.urlopen(request, timeout=5, context=ssl.create_default_context())

    def test_port_is_freed_when_the_body_raises(self):
        with self.assertRaises(RuntimeError):
            with server.Nginx(self.root / "nginx", self.root / "web", server.free_port()) as nginx:
                port = nginx.port
                raise RuntimeError("benchmark failed")
        self.assertFalse(server.in_use(port))

    def test_taken_port_is_refused_with_a_hint(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            with self.assertRaisesRegex(server.ServerError, "--port"):
                server.Nginx(self.root / "nginx", self.root / "web", taken.getsockname()[1]).__enter__()


if __name__ == "__main__":
    unittest.main()
