"""Optional real-browser UI test: MANYFACES_BROWSER_TESTS=1 python -m unittest discover -s tests -v."""
import os
import socket
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_regressions import IsolatedData


@unittest.skipUnless(os.environ.get("MANYFACES_BROWSER_TESTS") == "1", "Set MANYFACES_BROWSER_TESTS=1 to run Playwright")
class DashboardTests(IsolatedData):
    def test_session_wait_observes_last_chromium_tab_closing(self):
        from playwright.sync_api import sync_playwright
        from antidetect.browser import BrowserSession
        from antidetect.models import Profile

        session = BrowserSession(Profile(name="Closing tabs", engine="chromium"))
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(str(Path(self.temp.name) / "chrome"), headless=True)
            try:
                opener = context.pages[0]
                with opener.expect_popup() as popup:
                    opener.evaluate("() => { window.open('about:blank'); }")
                opener.close()
                popup.value.evaluate("() => { setTimeout(() => window.close(), 100); }")
                timeout = threading.Timer(5, session._stop.set)
                timeout.start()
                try:
                    session._wait_until_closed(context)
                    self.assertFalse(session._stop.is_set(), "browser close event was not observed")
                    self.assertFalse(context.pages)
                finally:
                    timeout.cancel()
            finally:
                context.close()

    def test_sort_search_filter_persistence_selection_and_refresh(self):
        import uvicorn
        from playwright.sync_api import sync_playwright
        from antidetect import api, db
        from antidetect.models import FingerprintModel, Profile, Proxy

        db.create(Profile(name="Profile 10", notes="Client A", tags=["QA"]))
        db.create(Profile(name="Profile 2", engine="chromium", tags=["Staging"],
                          proxy=Proxy(host="proxy.example", port=8080),
                          fingerprint=FingerprintModel(os="linux", language="en-GB", timezone="Europe/London")))
        alpha = db.create(Profile(name="Alpha", engine="android", tags=["Mobile QA"],
                                 fingerprint=FingerprintModel(os="android", is_mobile=True, device_name="Pixel 8",
                                                              screen_width=412, screen_height=915)))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(server.started)
            with patch.object(api.manager, "status", return_value="stopped"), sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 660})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.route("**/api/engine/status", lambda route: route.fulfill(json={"installed": True}))
                page.route("**/api/display", lambda route: route.fulfill(json={"fit_limit": [800, 600], "virtual_available": True}))
                page.goto(f"http://127.0.0.1:{port}/")
                page.wait_for_function("document.querySelectorAll('.row-check').length === 3")
                page.select_option("#sort-order", "name")
                self.assertEqual(page.locator("#profiles-body .name").all_text_contents(), ["Alpha", "Profile 2", "Profile 10"])
                page.locator(".row-check").first.check()
                self.assertTrue(page.locator("#head-check").evaluate("e => e.indeterminate"))
                # Equal polling responses leave existing rows intact.
                page.locator("#profiles-body tr").first.evaluate("e => e.dataset.marker = 'kept'")
                page.evaluate("loadProfiles()")
                self.assertEqual(page.locator("#profiles-body tr").first.get_attribute("data-marker"), "kept")
                page.fill("#search", "client a")
                self.assertEqual(page.locator("#profiles-body .name").all_text_contents(), ["Profile 10"])
                page.fill("#search", "")
                page.click('[data-filter="stopped"]')
                page.reload()
                page.wait_for_function("document.querySelectorAll('.row-check').length === 3")
                self.assertEqual(page.locator("#sort-order").input_value(), "name")
                self.assertEqual(page.locator('[data-filter="stopped"]').get_attribute("aria-pressed"), "true")
                page.click('[data-filter="error"]')
                self.assertIn("No profiles match", page.locator("#profiles-body").inner_text())
                page.click("#clear-filter")
                self.assertEqual(page.locator(".row-check").count(), 3)
                page.get_by_label("Account status for Alpha").select_option("limited")
                page.wait_for_function(
                    "(id) => document.querySelector(`[data-id='${id}'].account-status`).dataset.status === 'limited'",
                    arg=alpha.id,
                )
                page.select_option("#account-filter", "limited")
                self.assertEqual(page.locator("#profiles-body .name").all_text_contents(), ["Alpha"])
                page.reload()
                page.wait_for_function("document.querySelectorAll('.row-check').length === 1")
                self.assertEqual(page.locator("#account-filter").input_value(), "limited")
                live_status = {"browser": {}, "android": {alpha.id: ["running", None]}}
                page.route("**/api/profile-statuses", lambda route: route.fulfill(json=live_status))
                page.evaluate("refreshStatuses()")
                page.locator(".pill.on").wait_for()
                live_status["android"].clear()
                page.evaluate("refreshStatuses()")
                page.locator(".pill.off").wait_for()
                page.select_option("#account-filter", "all")
                # A rejected launch must leave its button usable for retry even
                # when the following profile poll returns identical data.
                page.route("**/api/profiles/*/start", lambda route: route.fulfill(status=502, json={"detail": "Test launch failed"}))
                launch = page.locator('button[data-act="start"]').first
                launch.click()
                page.wait_for_function("document.querySelector('#toast').textContent === 'Test launch failed'")
                self.assertTrue(launch.is_enabled())
                self.assertEqual(launch.inner_text(), "Launch")
                fit_error = {"code": "display_fit", "css_px": [1920, 1032], "required_px": [2400, 1290],
                             "available_px": [800, 600], "scale": 1.25, "mobile": False, "virtual_available": True}
                page.route("**/api/profiles/*/start", lambda route: route.fulfill(status=409, json={"detail": fit_error}))
                launch.click()
                fit_dialog = page.get_by_role("dialog", name="Profile doesn't fit this display")
                fit_dialog.wait_for()
                self.assertIn("800×600", fit_dialog.inner_text())
                page.get_by_role("button", name="New profile that fits").click()
                self.assertTrue(page.locator("#f-fit").is_visible())
                self.assertTrue(page.locator("#f-fit").is_checked())
                page.select_option("#f-engine", "chromium")
                self.assertFalse(page.locator("#f-fit").is_visible())
                page.keyboard.press("Escape")
                more = page.locator('summary[aria-label="More actions for Alpha"]')
                more.click()
                self.assertTrue(page.get_by_role("button", name="Manage cookies").is_visible())
                page.keyboard.press("Escape")
                self.assertFalse(page.get_by_role("button", name="Manage cookies").is_visible())
                page.click("#new-btn")
                self.assertTrue(page.get_by_role("dialog", name="New Profile").is_visible())
                self.assertEqual(page.evaluate("document.activeElement.id"), "f-name")
                page.click("#modal-save")
                self.assertEqual(page.locator("#modal #toast").inner_text(), "Name is required")
                page.fill("#f-proxy-line", "https://u%40x:p%3Aa%23ss@[::1]:443")
                page.get_by_role("button", name="Apply proxy").click()
                page.wait_for_function("document.querySelector('#f-phost').value === '::1'")
                self.assertEqual(page.locator("#f-ptype").input_value(), "https")
                self.assertEqual(page.locator("#f-puser").input_value(), "u@x")
                self.assertEqual(page.locator("#f-ppass").input_value(), "p:a#ss")
                self.assertEqual(page.locator("#f-proxy-line").input_value(), "")
                page.keyboard.press("Escape")
                self.assertFalse(page.get_by_role("dialog", name="New Profile").is_visible())
                self.assertEqual(page.evaluate("document.activeElement.id"), "new-btn")
                encoded = page.evaluate("proxyToLine({type:'https', username:'u@x', password:'p:a#ss', host:'::1', port:443})")
                self.assertEqual(encoded, "https://u%40x:p%3Aa%23ss@[::1]:443")
                output = Path(".testdata")
                output.mkdir(exist_ok=True)
                page.locator("#toast").evaluate("node => node.classList.add('hidden')")
                page.locator("#new-btn").blur()
                page.screenshot(path=str(output / "dashboard-desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                new_button = page.locator("#new-btn").bounding_box()
                self.assertGreaterEqual(new_button["x"], 0)
                self.assertLessEqual(new_button["x"] + new_button["width"], 390)
                self.assertEqual(page.locator("#profiles-body tr").first.evaluate("node => getComputedStyle(node).display"), "grid")
                self.assertTrue(page.locator("#head-check").is_visible())
                self.assertFalse(page.locator("#profiles th.locale-cell").is_visible())
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                page.screenshot(path=str(output / "dashboard-mobile.png"), full_page=True)
                page.locator("#head-check").check()
                self.assertEqual(page.locator(".row-check:checked").count(), 3)
                self.assertEqual(page.locator("#selected-count").inner_text(), "3 selected")
                self.assertEqual(page.locator("#bulk-count").count(), 1)
                page.get_by_role("button", name="Clear selection").click()
                self.assertEqual(page.locator(".row-check:checked").count(), 0)
                page.click("#new-btn")
                dialog = page.get_by_role("dialog", name="New Profile")
                self.assertLessEqual(dialog.bounding_box()["width"], 390)
                page.keyboard.press("Escape")
                self.check_snapshots(page, output)
                self.check_paging_and_storage(page, output)
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=15)
        self.assertFalse(thread.is_alive())

    def check_snapshots(self, page, output):
        from antidetect import config, db

        saved = next(p for p in db.list_all() if p.name == "Profile 2")
        session = config.profile_data_dir(saved.id) / "session"
        session.write_text("signed in")
        page.set_viewport_size({"width": 1280, "height": 800})
        page.on("dialog", lambda dialog: dialog.accept())
        page.locator('summary[aria-label="More actions for Alpha"]').click()
        self.assertEqual(page.locator('[data-act="snapshots"]:visible').count(), 0)  # Android device
        page.keyboard.press("Escape")
        page.locator('summary[aria-label="More actions for Profile 2"]').click()
        page.locator('[data-act="snapshots"]:visible').click()
        dialog = page.get_by_role("dialog", name="Snapshots of Profile 2")
        self.assertIn("No snapshots yet", dialog.inner_text())
        dialog.get_by_role("button", name="Take snapshot").click()
        dialog.get_by_role("button", name="Restore snapshot").wait_for()
        page.screenshot(path=str(output / "snapshots.png"))
        session.write_text("signed out")
        dialog.get_by_role("button", name="Restore snapshot").click()
        page.wait_for_function("document.querySelector('#toast').textContent === 'Snapshot restored'")
        self.assertEqual(session.read_text(), "signed in")
        dialog.get_by_role("button", name="Delete snapshot").click()
        dialog.get_by_text("No snapshots yet").wait_for()
        page.keyboard.press("Escape")
        session.write_text("")  # the storage check below expects no other data
        page.set_viewport_size({"width": 390, "height": 844})

    def check_paging_and_storage(self, page, output):
        from antidetect import config, db
        from antidetect.models import Profile

        for i in range(53):
            profile = db.create(Profile(name=f"Test {i:02}", tags=["QA"] if i % 2 else ["Release"]))
        (config.profile_data_dir(profile.id) / "example").write_bytes(bytes(2048))
        page.evaluate("loadProfiles()")
        self.assertEqual(page.locator(".row-check").count(), 50)
        pager = page.locator(".profile-pager").first
        pager.get_by_role("button", name="Next").click()
        self.assertEqual(page.locator(".row-check").count(), 6)
        page.locator(".row-check").last.check()
        page.fill("#search", "Profile 2")
        self.assertIn("1 hidden", page.locator("#selected-count").inner_text())
        page.fill("#search", "")
        page.locator("#head-check").check()
        page.get_by_role("button", name="Select all 56 matches").click()
        self.assertIn("56 selected", page.locator("#selected-count").inner_text())
        page.get_by_role("button", name="Clear selection").click()
        page.get_by_role("button", name="Filter by tag QA", exact=True).first.click()
        self.assertEqual(page.locator(".row-check").count(), 27)
        page.get_by_role("button", name="Remove tag filter QA").click()
        pager.locator(".page-size").select_option("25")
        page.reload()
        page.wait_for_function("document.querySelectorAll('.row-check').length === 25")
        page.get_by_role("button", name="Check storage").click()
        page.locator("#storage-total").wait_for()
        self.assertEqual(page.locator("#storage-total").inner_text(), "2 KiB")
        page.get_by_role("button", name="Largest first").click()
        self.assertEqual(page.locator("#profiles-body .name").first.inner_text(), "Test 52")
        self.assertEqual(page.locator(".folder-size").first.inner_text(), "2 KiB")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        page.screenshot(path=str(output / "storage-mobile.png"))
        page.set_viewport_size({"width": 1280, "height": 840})
        page.screenshot(path=str(output / "storage-desktop.png"))
        page.fill("#search", "Profile 2")
        self.assertEqual(page.locator("#storage-total").inner_text(), "0 B")
        page.fill("#search", "")
        page.get_by_role("button", name="Hide sizes").click()
        self.assertEqual(page.locator("#sort-order").input_value(), "name")
        self.assertEqual(page.locator(".folder-size").count(), 0)
