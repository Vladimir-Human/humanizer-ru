"""Contract tests for the Python actually executed in the public native CI step."""
import ast
import builtins
import contextlib
import io
import os
import sys
import textwrap
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
WORKFLOW = TESTS.parent / ".github/workflows/ci.yml"
# Independent fixture inventory. Never import those tests or traverse private inputs.
PUBLIC_MODULES = """
test_accept_g_a test_acceptance test_action test_backup test_browser_autofill_guard
test_build_facts test_bump_version test_clean_paste_extended test_cli_package
test_clock_range test_distribution test_editor_ui test_extension test_facts_extended
test_independent_price test_integration_facts test_integration_gate test_isolated_delta_counts test_links
test_lint test_months test_narrative_stage_labels test_nyx_a test_nyx_b test_nyx_c
test_nyx_d test_nyx_e test_nyx_f test_preserve_code test_preserve_url test_public_gate
test_receipt_quotes test_relay_c test_relay_d test_release_bundle test_release_consumer_binding
test_release_v2 test_release_v2_adversarial test_release_v2_entry test_external_release
test_v2_protected_receipt test_v2_adapter_acceptance test_v2_workflow
test_editorial_preflight test_article_anchors test_v2_product_acceptance
test_public_release test_pages_transport
test_repo test_review_astra test_review_carbon test_review_neon test_scripts test_site
test_site_ux test_values test_verifiers
""".split()
CONSUMER = "test_nyx_c.Consumer."
BUNDLE_IDS = tuple(CONSUMER + name for name in (
    "test_extension_archives_offer_loadable_local_popup_options_and_background",
    "test_engine_inside_both_extension_archives_cleans_offline",
    "test_wheel_commands_resolve_and_core_dependencies_are_offline",
    "test_preinstalled_bound_tools_cli_uses_utf8_stdin_without_touching_cwd",
    "test_installed_mcp_recovers_with_same_session_and_keeps_result_forms_in_sync",
))
BUNDLE_REASON = "No accepted bundle supplied; use the offline integration gate"
MODE_ID = "test_bump_version.BumpTests.test_posix_file_modes_are_preserved"
MODE_REASON = "POSIX mode bits"
ORDINARY = CONSUMER + "test_source_clean_drops_only_assistant_fields"
CLOCK = "test_clock_range.ClockRangeTest.test_meaning_and_parity"


def native_guard():
    """Compile the unique plain-python bash heredoc in the native job, intact."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start, = (i for i, line in enumerate(lines) if line == "  native:")
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("  ") and not lines[i].startswith("   ")
                and lines[i].rstrip().endswith(":")), len(lines))
    first, = (i for i in range(start + 1, end)
              if lines[i].strip() == "python - <<'PY'")
    indent = lines[first][:len(lines[first]) - len(lines[first].lstrip())]
    last = next(i for i in range(first + 1, end) if lines[i] == indent + "PY")
    return compile(textwrap.dedent("\n".join(lines[first + 1:last])) + "\n",
                   str(WORKFLOW) + ":native", "exec")


def public_ids():
    # Method *names* only. Bodies and CI policy are not fixture oracles.
    result = []
    for module in PUBLIC_MODULES:
        with (TESTS / (module + ".py")).open(encoding="utf-8-sig") as f:
            tree = ast.parse(f.read(), filename=f.name)
        for cls in tree.body:
            if isinstance(cls, ast.ClassDef):
                result.extend(f"{module}.{cls.name}.{fn.name}" for fn in cls.body
                              if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                              and fn.name.startswith("test_"))
    return result


def specimen(names, actions, visits):
    # Defined locally: outer unittest discovery must never count specimen cases.
    class Case(unittest.TestCase):
        def __init__(self, name):
            self.name = name
            self.action, self.value = actions.get(name, ("pass", None))
            method = "_expected" if self.action in {"xfail", "xpass"} else "runTest"
            super().__init__(method)

        def id(self):
            return self.name

        def run(self, result=None):
            if self.action == "drop":
                return result
            if self.action == "replace":
                return Case(self.value).run(result)
            if self.action == "no_terminal":
                result.startTest(self)
                result.stopTest(self)
                return result
            return super().run(result)

        @unittest.expectedFailure
        def _expected(self):
            visits.append(self.name)
            if self.action == "xfail":
                self.fail("fixture expected failure")

        def runTest(self):
            visits.append(self.name)
            if self.action == "skip":
                self.skipTest(self.value)
            elif self.action == "subskip":
                with self.subTest(**self.value):
                    self.skipTest(BUNDLE_REASON)
            elif self.action == "fail":
                self.fail("fixture failure")
            elif self.action == "error":
                raise ValueError("fixture error")
            elif self.action != "pass":
                raise AssertionError("invalid fixture action: " + self.action)

    return unittest.TestSuite(unittest.TestSuite([Case(name)]) for name in names)


class PublicGateContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = native_guard()
        cls.names = public_ids()
        if (len(cls.names) != len(set(cls.names))
                or not {MODE_ID, ORDINARY, CLOCK, *BUNDLE_IDS}.issubset(cls.names)):
            raise AssertionError("fixture is missing public witnesses or contains duplicates")

    def probe(self, accepted, *, platform="posix", env=None, names=None,
              actions=None, present=()):
        names = self.names if names is None else names
        visits = []
        suite = specimen(names, actions or {}, visits)
        # The CI step already checked dependencies. Only these prerequisites, the
        # OS/environment/file-presence inputs and the discovered suite are controlled.
        # Stdlib runner, nested suites, result callbacks and skip IDs are real.
        environment = {"HUMANIZER_REQUIRE_INTEGRATIONS": "1", "REQUIRE_BUILD": "1",
                       "HUMANIZER_EXTENSION_DOM": "1", **(env or {})}
        fake_os = types.SimpleNamespace(
            name=platform, environ=environment,
            path=types.SimpleNamespace(lexists=lambda p: os.fspath(p) in present))
        fake_shutil = types.SimpleNamespace(which=lambda cmd: sys.executable if cmd == "node" else None)
        fake_pw = types.SimpleNamespace(sync_api=types.SimpleNamespace())
        replacements = {"os": fake_os, "shutil": fake_shutil, "playwright.sync_api": fake_pw}
        real_import = builtins.__import__

        def scoped_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level == 0 and name in replacements:
                return replacements[name]
            return real_import(name, globals, locals, fromlist, level)

        stream = io.StringIO()
        scope = {"__name__": "__main__", "__builtins__": dict(vars(builtins), __import__=scoped_import)}
        with mock.patch.object(unittest.defaultTestLoader, "discover", return_value=suite) as loader, \
                contextlib.redirect_stderr(stream), contextlib.redirect_stdout(stream):
            try:
                exec(self.guard, scope)
            except SystemExit as exc:
                ok = exc.code is None or exc.code == 0
                message = str(exc)
            else:
                ok, message = True, ""
        self.assertEqual(ok, accepted, message + "\n" + stream.getvalue()[-1400:])
        if accepted:
            loader.assert_called_once_with("tests", top_level_dir="tests")
            self.assertEqual(Counter(visits), Counter(names), "guard did not run every fixture body")
        if present:
            loader.assert_not_called()

    def test_sparse_success_and_exact_allowed_reasons(self):
        skips = {name: ("skip", BUNDLE_REASON) for name in BUNDLE_IDS}
        for platform in ("posix", "nt"):
            with self.subTest(platform=platform):
                actions = dict(skips)
                if platform == "nt":
                    actions[MODE_ID] = ("skip", MODE_REASON)
                self.probe(True, platform=platform, actions=actions)
                # Being eligible for a skip does not make the skip mandatory.
                self.probe(True, platform=platform, env={"HUMANIZER_REQUIRE_CONSUMERS": "1"})

    def test_forbidden_skips_and_subtests(self):
        for platform, name, action in (
            ("posix", MODE_ID, ("skip", MODE_REASON)),
            ("nt", MODE_ID, ("skip", MODE_REASON + ".")),
            ("posix", BUNDLE_IDS[0], ("skip", BUNDLE_REASON + ".")),
            ("nt", ORDINARY, ("skip", BUNDLE_REASON)),
            ("nt", BUNDLE_IDS[1], ("subskip", {"archive": "humanizer-ru-extension-chrome.zip"})),
            ("posix", BUNDLE_IDS[2], ("subskip", {"wheel": "humanizer_ru_tools-4.6.0-py3-none-any.whl"})),
        ):
            with self.subTest(platform=platform, case=name, mode=action[0]):
                self.probe(False, platform=platform, actions={name: action})
        # An exact eligible ID and reason are still forbidden when the installed
        # lane is required, or a bundle or pin was supplied (even if unusable).
        for key, val in (("HUMANIZER_REQUIRE_CONSUMERS", "1"),
                         ("HUMANIZER_ACCEPTED_BUNDLE", "fixture"),
                         ("HUMANIZER_ACCEPTED_MANIFEST_SHA", "0" * 64),
                         ("HUMANIZER_ACCEPTED_BUNDLE", ""),
                         ("HUMANIZER_ACCEPTED_MANIFEST_SHA", "")):
            with self.subTest(setting=key, value=val):
                self.probe(False, env={key: val}, actions={BUNDLE_IDS[0]: ("skip", BUNDLE_REASON)})
        lookalike = BUNDLE_IDS[0] + "_unrelated"
        names = self.names + [lookalike]
        self.probe(True, names=names)
        self.probe(False, names=names, actions={lookalike: ("skip", BUNDLE_REASON)})

    def test_floor_and_required_population(self):
        # Nonempty, mostly intact and still green is not a passing sparse suite.
        excluded = len(self.names) - 487
        candidates = [n for n in self.names if n.startswith("test_scripts.CheckFactsTest.")]
        self.assertGreater(excluded, 0)
        self.assertGreaterEqual(len(candidates), 81)
        countable = [n for n in self.names if n not in (*BUNDLE_IDS, MODE_ID)
                     and not n.startswith("test_public_gate.")]
        self.assertGreaterEqual(len(countable), excluded)
        victims = set(countable[:excluded])
        self.probe(False, names=[n for n in self.names if n not in victims])
        # Keep the raw count unchanged. An entire module, one class of a still
        # present module, one case below a class minimum, or a required exact ID.
        for victims in ([CLOCK],
                        ["test_independent_price.TypedPriceTest.test_directions_and_full_reports"],
                        ["test_action.Batch.test_summary_shows_blocking_paste_after_many_style_warnings"],
                        [n for n in self.names if n.startswith("test_v2_workflow.")],
                        [n for n in self.names if n.startswith("test_public_release.")],
                        [n for n in self.names if n.startswith("test_pages_transport.")],
                        [n for n in self.names if n.startswith("test_repo.CheckScriptsTest.")],
                        candidates[80:], [BUNDLE_IDS[0]], [MODE_ID],
                        ["test_public_gate.PublicGateContract.test_failed_outcomes"]):
            with self.subTest(first=victims[0], count=len(victims)):
                # Exact-ID deletions keep even their owning class count unchanged.
                exact = victims[0] in (BUNDLE_IDS[0], MODE_ID) or victims[0].startswith("test_public_gate.")
                prefix = victims[0].rsplit(".", 1)[0] if exact else "test_lint.MetricsTest"
                replacement = [f"{prefix}.test_extra_{i}" for i in range(len(victims))]
                self.assertFalse(set(replacement).intersection(self.names))
                self.probe(False, names=[n for n in self.names if n not in victims] + replacement)
        self.probe(False, names=self.names + ["test_voice.SyntheticOnly.test_marker"])
        for marker in ("eval", "tests/test_eval.py", "tests/test_voice.py"):
            with self.subTest(marker=marker):
                self.probe(False, present=(marker,))

    def test_execution_identity_and_duplicates(self):
        for action in (("drop", None), ("replace", MODE_ID), ("no_terminal", None)):
            with self.subTest(action=action[0]):
                self.probe(False, actions={ORDINARY: action})
        self.probe(False, names=self.names + [ORDINARY])

    def test_failed_outcomes(self):
        for outcome in ("fail", "error", "xfail", "xpass"):
            with self.subTest(outcome=outcome):
                self.probe(False, actions={ORDINARY: (outcome, None)})


if __name__ == "__main__":
    unittest.main()
