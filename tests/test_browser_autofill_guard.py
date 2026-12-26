"""Static-reader and fresh-profile tests; the browser gate tests Chromium separately."""
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


def load_helpers():
    script = Path(__file__).resolve().parents[1] / "scripts" / "check_browser.py"
    spec = importlib.util.spec_from_file_location("_isolated_browser_reader", script)
    mod = importlib.util.module_from_spec(spec)
    # These cases never launch or emulate a browser. Keep default unit discovery
    # independent of whether the separate Playwright browser-test extra is installed.
    api = types.ModuleType("playwright.sync_api")
    api.expect = api.sync_playwright = None
    package = types.ModuleType("playwright")
    package.sync_api = api
    with patch.dict(sys.modules, {"playwright": package, "playwright.sync_api": api}):
        spec.loader.exec_module(mod)
    return mod


gate = load_helpers()


class AutofillGuardTests(unittest.TestCase):
    def events(self, tmp, rows):
        path = Path(tmp) / "net.json"
        events = []
        for i, (tag, url) in enumerate(rows):
            source = {"id": i + 1, "type": 9}
            events += [{"source": source, "type": 1, "params": {"traffic_annotation": tag}},
                       {"source": source, "type": 2, "params": {"url": url, "method": "GET"}}]
        path.write_text(json.dumps({"constants": {"logEventTypes": {
            "REQUEST_ALIVE": 1, "URL_REQUEST_START_JOB": 2},
            "logSourceType": {"URL_REQUEST": 9}}, "events": events}), encoding="utf-8")
        return path

    def test_sensitive_job_cannot_become_calibrated_background(self):
        cases = (("other", "https://content-autofill.googleapis.com/v1/cached?q=abc"),
                 ("other", "https://autofill.googleapis.com./v9"),
                 ("other", gate.AUTOFILL_OFF_URL + "v1/query"),
                 (88863520, "https://different.invalid/renamed"))
        with tempfile.TemporaryDirectory() as tmp:
            for tag, url in cases:
                with self.subTest(tag=tag, url=url):
                    p = self.events(tmp, [(tag, url)])
                    with self.assertRaisesRegex(RuntimeError, "Autofill server request attempted"):
                        gate._events(p)

    def test_unrelated_unknown_egress_still_fails(self):
        origin = "http://127.0.0.1:43123"
        with tempfile.TemporaryDirectory() as tmp:
            p = self.events(tmp, [("local", origin + "/fixture"),
                                  ("other", "https://unclassified.invalid/data")])
            with self.assertRaisesRegex(RuntimeError, "Unattributed or application-origin"):
                gate.verify_netlog(p, origin, set(), {})
            p = self.events(tmp, [("local", origin + "/fixture")])
            self.assertEqual(gate.verify_netlog(p, origin, set(), {}), 0)

    def test_keep_playwright_features_without_duplicates(self):
        flags = gate.disabled_features(["chromium", "--disable-features=FeatureA,FeatureB",
                                       "--disable-features=FeatureB,TrialFeature<Trial"])
        self.assertEqual(flags.split(","), ["FeatureA", "FeatureB", "TrialFeature<Trial",
                                           "AutofillServerCommunication"])

    def test_never_adopt_existing_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "profile"
            gate.new_profile(p)
            prefs = p / "Default" / "Preferences"
            before = prefs.read_bytes()
            self.assertEqual(json.loads(before)["autofill"],
                             {"profile_enabled": False, "credit_card_enabled": False})
            with self.assertRaises(FileExistsError):
                gate.new_profile(p)
            self.assertEqual(prefs.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
