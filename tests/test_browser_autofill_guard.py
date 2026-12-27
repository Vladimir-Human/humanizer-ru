"""Static-reader and fresh-profile tests; the browser gate tests Chromium separately."""
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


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

    def test_new_profile_disables_spelling_and_legacy_dictionary_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "fresh"
            gate.new_profile(profile)
            prefs = json.loads((profile / "Default" / "Preferences").read_bytes())
            self.assertIs(prefs["browser"]["enable_spellchecking"], False)
            self.assertEqual(prefs["spellcheck"]["dictionary"], "")
            self.assertEqual(prefs["spellcheck"]["dictionaries"], [])
            self.assertIs(prefs["spellcheck"]["use_spelling_service"], False)

    def test_dictionary_fetch_never_becomes_calibrated_background(self):
        origin = "http://127.0.0.1:43123"
        cases = ((117649486, "https://other.invalid/renamed"),
                 ("changed", "https://redirector.gvt1.com./edgedl/chrome/dict/en-us.bdic"))
        with tempfile.TemporaryDirectory() as tmp:
            for tag, url in cases:
                with self.subTest(tag=tag, url=url):
                    path = self.events(tmp, [("local", origin + "/fixture"), (tag, url)])
                    baseline = {gate._net_signature(str(tag), {"method": "GET", "url": url})}
                    with self.assertRaisesRegex(RuntimeError, "Hunspell"):
                        gate.verify_netlog(path, origin, baseline, {})

    def test_unchanged_calibration_never_excuses_an_application_initiator(self):
        origin = "http://127.0.0.1:43123"
        url = "https://unrelated.invalid/browser-job"
        baseline = {gate._net_signature("other", {"url": url, "method": "GET"})}
        with tempfile.TemporaryDirectory() as tmp:
            path = self.events(tmp, [("local", origin + "/fixture"), ("other", url)])
            self.assertEqual(gate.verify_netlog(path, origin, baseline, {}), 1)
            data = json.loads(path.read_bytes())
            data["events"][-1]["params"]["initiator"] = origin
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Unattributed or application-origin"):
                gate.verify_netlog(path, origin, baseline, {})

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


class NativeMenuGuardTests(unittest.TestCase):
    # Boundary contracts only. Native menu activation, exact selection and
    # clipboard/privacy effects remain mandatory real-browser checks.
    def test_accessibility_requires_disposable_backend_and_readback(self):
        with patch.dict(gate.os.environ, {"GSETTINGS_BACKEND": "dconf"}), \
                patch.object(gate.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "disposable session"):
                gate.enable_native_accessibility()
            run.assert_not_called()
        with patch.dict(gate.os.environ, {"GSETTINGS_BACKEND": "memory"}), \
                patch.object(gate.subprocess, "run") as run, \
                patch.object(gate.subprocess, "check_output", return_value=b"(<false>,)"):
            with self.assertRaisesRegex(RuntimeError, "IsEnabled"):
                gate.enable_native_accessibility()
            self.assertEqual(run.call_count, 1)

    def test_accessibility_enables_both_status_properties_before_menu(self):
        with patch.dict(gate.os.environ, {"GSETTINGS_BACKEND": "memory"}), \
                patch.object(gate.subprocess, "run") as run, \
                patch.object(gate.subprocess, "check_output", return_value=b"(<true>,)") as get:
            gate.enable_native_accessibility()
        self.assertEqual([c.args[0][-2:] for c in run.call_args_list],
                         [["IsEnabled", "<true>"], ["ScreenReaderEnabled", "<true>"]])
        self.assertEqual([c.args[0][-1] for c in get.call_args_list],
                         ["IsEnabled", "ScreenReaderEnabled"])

    def test_native_focus_rejects_wrong_window_or_stale_selection(self):
        page = Mock()
        page.title.return_value = "Local fixture"
        found = Mock(returncode=0, stdout=b"123\n")
        with patch.object(gate.subprocess, "run", side_effect=[found, Mock()]) as run, \
                patch.object(gate.subprocess, "check_output", return_value=b"Wrong window"):
            with self.assertRaisesRegex(RuntimeError, "did not take X focus"):
                gate.focus_native_fixture(page, "word")
            self.assertEqual(run.call_args_list[-1].args[0],
                             ["xdotool", "windowfocus", "--sync", "123"])
            page.wait_for_function.assert_not_called()
        page.wait_for_function.side_effect = RuntimeError("selection changed")
        with patch.object(gate.subprocess, "run", side_effect=[found, Mock()]), \
                patch.object(gate.subprocess, "check_output", return_value=b"Local fixture - Chromium"):
            with self.assertRaisesRegex(RuntimeError, "selection changed"):
                gate.focus_native_fixture(page, "word")
            self.assertEqual(page.wait_for_function.call_args.kwargs["arg"], "word")


if __name__ == "__main__":
    unittest.main()
