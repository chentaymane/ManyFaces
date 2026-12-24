"""Local-server safety, process lifecycle and performance guards."""
import asyncio
import os
import shlex
import socket
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from antidetect import android, api, browser, config, db, fingerprint, net, proxy
from antidetect.models import Profile, Proxy
from test_regressions import IsolatedData


class RequestTests(IsolatedData):
    def setUp(self):
        super().setUp()
        self.client = TestClient(api.app, base_url="http://127.0.0.1:8000")
        self.addCleanup(self.client.close)

    def test_other_sites_cannot_change_state(self):
        for origin in ("https://evil.example", "null", "http://127.0.0.1:3000", "http://localhost:8000"):
            with self.subTest(origin=origin):
                result = self.client.post("/api/profiles", json={"name": "x"}, headers={"Origin": origin})
                self.assertEqual(result.status_code, 403)
        self.assertEqual(db.list_all(), [])

    def test_dashboard_and_scripts_still_can(self):
        for headers in ({"Origin": "http://127.0.0.1:8000"}, {}):
            self.assertEqual(self.client.post("/api/profiles", json={"name": "x"}, headers=headers).status_code, 201)

    def test_exports_larger_than_200_profiles_can_be_imported(self):
        bundle = {"profiles": [{"name": f"P{i}"} for i in range(201)]}
        self.assertEqual(self.client.post("/api/profiles-import", json=bundle).json()["created"], 201)

    def test_bulk_create_saves_all_or_nothing(self):
        real = Profile(name="taken")
        db.create(real)
        with patch.object(api, "_build_profile", side_effect=[Profile(name="new"), real]), self.assertRaises(Exception):
            self.client.post("/api/profiles/bulk", json={"count": 2})
        self.assertEqual([p.name for p in db.list_all()], ["taken"])

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_profile_data_is_private_to_the_user(self):
        db.create(Profile(name="x", proxy=Proxy(host="h", port=1, password="secret")))
        self.assertEqual(config.DB_PATH.stat().st_mode & 0o077, 0)
        self.assertEqual(config.PROFILES_DIR.stat().st_mode & 0o077, 0)


class NetTests(unittest.TestCase):
    def test_wildcard_and_ipv6_hosts_give_reachable_urls(self):
        self.assertEqual(net.base_url("0.0.0.0", 80), "http://127.0.0.1:80")
        self.assertEqual(net.base_url("::", 80), "http://[::1]:80")
        self.assertEqual(net.base_url("localhost", 80), "http://localhost:80")

    def test_port_in_use_is_not_reused(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            self.assertNotEqual(net.choose_port("127.0.0.1", port), port)
        self.assertEqual(net.choose_port("127.0.0.1", port), port)


class LifecycleTests(unittest.TestCase):
    def test_profile_counts_as_running_until_its_browser_has_closed(self):
        manager = browser.SessionManager()
        closing, release = threading.Event(), threading.Event()
        session = Mock(status="running")
        session.stop.side_effect = lambda: (closing.set(), release.wait(5))
        manager._sessions["a"] = session
        stopping = threading.Thread(target=manager.stop, args=("a",))
        stopping.start()
        self.assertTrue(closing.wait(5))
        self.assertEqual(manager.status("a"), "running")
        release.set()
        stopping.join(5)
        self.assertEqual(manager.status("a"), "stopped")

    def test_shutdown_closes_browsers_together(self):
        manager = browser.SessionManager()
        together = threading.Barrier(3)
        for pid in "abc":
            manager._sessions[pid] = Mock(status="running", stop=Mock(side_effect=lambda: together.wait(5)))
        manager.stop_all()  # a one-by-one stop would break the barrier
        self.assertEqual(manager.running_ids(), [])

    def test_device_stopped_during_setup_never_starts(self):
        session = android.AndroidSession(Profile(name="Phone", engine="android"))
        session.stop()
        with patch.object(android, "ensure_avd", return_value="avd"), patch.object(android, "_free_port", return_value=5554), \
                patch.object(android, "avd_home", return_value=config.DATA_DIR), patch("builtins.open"), \
                patch.object(android, "scrcpy_exe", return_value=None), patch.object(config.Path, "mkdir"), \
                patch.object(subprocess, "run"), patch.object(subprocess, "Popen") as popen:
            session._boot("about:blank")
        popen.assert_not_called()
        self.assertEqual((session.status, session.error), ("stopped", None))

    def test_android_url_reaches_the_device_shell_whole(self):
        url = "https://example.com/?a=1&b='2'; reboot"
        session = android.AndroidSession(Profile(name="Phone", engine="android"))
        with patch.object(session, "_adb", return_value=Mock(stdout="", stderr="")) as adb:
            session._open_url(url)
        remote = " ".join(adb.call_args.args[1:])  # what adb sends to the device's shell
        self.assertEqual(shlex.split(remote)[-1], url)


class SpeedTests(unittest.TestCase):
    def test_gpu_draw_matches_camoufox(self):
        webgl = fingerprint._gpu_db()
        if webgl is None or not hasattr(webgl, "sample_webgl_for_screen"):
            self.skipTest("Camoufox is not installed")
        for short in ("win", "mac", "lin"):
            for seed, (w, h, cores) in enumerate([(1920, 1080, 8), (1366, 768, 4), (1512, 982, 10), (2560, 1440, 16)]):
                with self.subTest(os=short, seed=seed):
                    full = webgl.sample_webgl_for_screen(short, w, h, seed=seed, cores=cores)
                    self.assertEqual(fingerprint._draw_gpu(webgl, short, w, h, seed, cores),
                                     (full["webGl:vendor"], full["webGl:renderer"]))

    def test_proxies_share_one_tls_context(self):
        proxy._tls.cache_clear()
        with patch.object(proxy.httpx, "create_ssl_context", wraps=proxy.httpx.create_ssl_context) as load:
            pool = [Proxy(type=t, host="127.0.0.1", port=1) for t in ("http", "https", "socks5")]
            results = asyncio.run(proxy.test_many(pool, timeout=2))
        self.assertEqual(load.call_count, 1)
        for result in results:
            self.assertFalse(result["ok"])
            self.assertIn("Connect", result["error"])
