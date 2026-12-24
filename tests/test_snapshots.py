"""Profile snapshots, with and without the native helper."""
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from antidetect import api, config, cookies, db, snapshots
from antidetect.models import Profile, ProfileUpdate, Proxy
from test_regressions import IsolatedData


class SnapshotTests(IsolatedData):
    def setUp(self):
        super().setUp()
        self.client = TestClient(api.app, base_url="http://127.0.0.1")
        self.addCleanup(self.client.close)
        self.profile = db.create(Profile(name="Shop", tags=["QA"], proxy=Proxy(host="a.example", port=80)))
        self.url = f"/api/profiles/{self.profile.id}/snapshots"
        self.root = config.profile_data_dir(self.profile.id)
        (self.root / "storage" / "default").mkdir(parents=True)
        (self.root / "storage" / "default" / "login.sqlite").write_bytes(b"signed in")
        (self.root / "cache2").mkdir()
        (self.root / "cache2" / "blob").write_bytes(b"cached")

    def helpers(self):
        """Every implementation available here: always Python, plus Rust when built."""
        yield "python", config.DATA_DIR / "missing"
        if snapshots._helper.is_file():
            yield "rust", snapshots._helper

    def test_restore_brings_back_settings_and_browser_data(self):
        for name, helper in list(self.helpers()):
            with self.subTest(name), patch.object(snapshots, "_helper", helper):
                db.update(self.profile.id, ProfileUpdate(name="Shop"))
                login = self.root / "storage" / "default" / "login.sqlite"
                login.write_bytes(b"signed in")
                made = self.client.post(self.url)
                self.assertEqual(made.status_code, 201, made.text)
                login.write_bytes(b"signed out")
                (self.root / "later").write_bytes(b"added after")
                db.update(self.profile.id, ProfileUpdate(name="Renamed"))
                result = self.client.post(f"{self.url}/{made.json()['id']}/restore")
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual((result.json()["id"], result.json()["name"]), (self.profile.id, "Shop"))
                self.assertEqual(result.json()["proxy"]["host"], "a.example")
                self.assertEqual(login.read_bytes(), b"signed in")
                self.assertFalse((self.root / "later").exists())
                self.assertFalse((self.root / "cache2").exists())
                self.assertEqual([p.name for p in config.PROFILES_DIR.iterdir()], [self.profile.id])

    def test_archives_are_interchangeable(self):
        helpers = dict(self.helpers())
        if "rust" not in helpers:
            self.skipTest("native helper not built")
        for writer, reader in (("rust", "python"), ("python", "rust")):
            with self.subTest(writer=writer):
                with patch.object(snapshots, "_helper", helpers[writer]):
                    made = snapshots.create(self.profile)
                with zipfile.ZipFile(snapshots._archive(self.profile.id, made.id)) as zf:
                    self.assertIsNone(zf.testzip())
                    self.assertEqual(sorted(zf.namelist()), ["data/storage/default/login.sqlite", "profile.json"])
                with patch.object(snapshots, "_helper", helpers[reader]):
                    self.assertEqual(snapshots.restore(self.profile.id, made.id).name, "Shop")
                self.assertEqual((self.root / "storage/default/login.sqlite").read_bytes(), b"signed in")

    def test_damaged_or_unsafe_snapshot_leaves_the_profile_alone(self):
        made = self.client.post(self.url).json()
        archive = snapshots._archive(self.profile.id, made["id"])
        manifest = self.profile.model_dump_json()
        for label, names in {"escape": [("profile.json", manifest), ("data/../../x", "x")], "empty": [], "junk": None}.items():
            for name, helper in list(self.helpers()):
                with self.subTest(label, helper=name), patch.object(snapshots, "_helper", helper):
                    archive.write_bytes(b"junk")
                    if names is not None:
                        with zipfile.ZipFile(archive, "w") as zf:
                            for entry in names:
                                zf.writestr(*entry)
                    self.assertEqual(self.client.post(f"{self.url}/{made['id']}/restore").status_code, 500)
                    self.assertEqual((self.root / "storage/default/login.sqlite").read_bytes(), b"signed in")
                    self.assertEqual([p.name for p in config.PROFILES_DIR.iterdir()], [self.profile.id])

    def test_failed_save_rolls_the_files_back(self):
        made = self.client.post(self.url).json()
        (self.root / "later").write_bytes(b"current")
        with patch.object(db, "update", side_effect=OSError("disk full")):
            self.assertEqual(self.client.post(f"{self.url}/{made['id']}/restore").status_code, 500)
        self.assertEqual((self.root / "later").read_bytes(), b"current")

    def test_failed_snapshot_leaves_nothing_behind(self):
        with patch.object(snapshots, "_helper", config.DATA_DIR / "missing"), \
                patch.object(snapshots, "_pack", side_effect=OSError("disk full")):
            self.assertEqual(self.client.post(self.url).status_code, 500)
        self.assertEqual(list(snapshots.directory(self.profile.id).iterdir()), [])

    def test_profile_is_locked_while_its_files_are_in_use(self):
        path = f"/api/profiles/{self.profile.id}"
        with api._exclusive(self.profile.id), patch.object(api.manager, "start") as start:
            for method, url, body in (("POST", f"{path}/start", None), ("POST", self.url, None), ("DELETE", path, None),
                                      ("PATCH", path, {"name": "x"}), ("PUT", f"{path}/cookies", {"cookies": []})):
                with self.subTest(url=url, method=method):
                    self.assertEqual(self.client.request(method, url, json=body).status_code, 409)
            start.assert_not_called()
        self.assertEqual(self.client.patch(path, json={"name": "x"}).status_code, 200)
        with patch.object(api.manager, "status", return_value="running"):
            self.assertEqual(self.client.post(self.url).status_code, 409)

    def test_list_delete_and_bad_ids(self):
        first, second = (self.client.post(self.url).json() for _ in range(2))
        self.assertEqual([s["id"] for s in self.client.get(self.url).json()], [second["id"], first["id"]])
        self.assertEqual(self.client.delete(f"{self.url}/{first['id']}").status_code, 204)
        for bad in (first["id"], "..", "20260101T000000000000Z"):
            self.assertIn(self.client.post(f"{self.url}/{bad}/restore").status_code, (404, 405))
        self.assertEqual(self.client.delete(f"/api/profiles/{self.profile.id}").status_code, 204)
        self.assertFalse(snapshots.directory(self.profile.id).exists())
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_android_devices_are_refused(self):
        phone = db.create(Profile(name="Phone", engine="android"))
        self.assertEqual(self.client.post(f"/api/profiles/{phone.id}/snapshots").status_code, 400)
