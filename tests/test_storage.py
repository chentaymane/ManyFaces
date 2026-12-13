"""Storage scans use temporary profile folders only."""
import subprocess
from unittest.mock import patch

from fastapi.testclient import TestClient

from antidetect import android, api, config, db, storage
from antidetect.models import Profile
from test_regressions import IsolatedData


class StorageTests(IsolatedData):
    def setUp(self):
        super().setUp()
        self.client = TestClient(api.app, base_url="http://127.0.0.1")
        self.addCleanup(self.client.close)
        self.profile = db.create(Profile(name="Phone", engine="android"))
        self.unused = db.create(Profile(name="Empty"))
        root = config.profile_data_dir(self.profile.id)
        (root / "prefs").write_bytes(b"hello")
        device = android.avd_directory(self.profile.id)
        device.mkdir(parents=True)
        (device / "data.img").write_bytes(b"device")
        config.profile_data_dir("orphan").joinpath("other").write_bytes(b"ignore")

    def test_scan_is_limited_to_saved_profiles_and_never_creates_folders(self):
        expected = {
            self.profile.id: {"bytes": 11, "files": 2, "partial": False},
            self.unused.id: {"bytes": 0, "files": 0, "partial": False},
        }
        with patch.object(storage, "_helper", config.DATA_DIR / "missing"):
            self.assertEqual(self.client.post("/api/profile-storage").json(), expected)
        if storage._helper.is_file():
            with patch.object(storage, "_measure", side_effect=AssertionError("unexpected fallback")):
                self.assertEqual(self.client.post("/api/profile-storage").json(), expected)
        self.assertFalse(config.profile_path(self.unused.id).exists())
        with self.assertRaises(ValueError):
            storage.scan(["../other"])

    def test_failed_or_incompatible_helper_falls_back_and_marks_partial_results(self):
        config.profile_path(self.unused.id).write_bytes(b"not a folder")
        with patch.object(storage, "_helper", config.DB_PATH), patch.object(subprocess, "run") as run:
            run.side_effect = [OSError("unavailable"), subprocess.CompletedProcess([], 0, b"[]")]
            for _ in range(2):
                result = self.client.post("/api/profile-storage").json()
                self.assertTrue(result[self.unused.id]["partial"])
                self.assertEqual(result[self.profile.id]["bytes"], 11)

    def test_busy_and_timeout_allow_retry(self):
        with api._storage_lock:
            self.assertEqual(self.client.post("/api/profile-storage").status_code, 409)
        with patch.object(storage, "scan", side_effect=subprocess.TimeoutExpired("storage", 120)):
            self.assertEqual(self.client.post("/api/profile-storage").status_code, 503)
        self.assertEqual(self.client.post("/api/profile-storage").status_code, 200)

    def test_fallback_skips_directory_links(self):
        link = config.profile_path(self.profile.id) / "link"
        try:
            link.symlink_to(config.profile_path("orphan"), target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        with patch.object(storage, "_helper", config.DATA_DIR / "missing"):
            self.assertEqual(storage.scan([self.profile.id])[self.profile.id].bytes, 11)
