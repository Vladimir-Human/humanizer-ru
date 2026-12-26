"""Consumer regressions. Run only in the host's isolated, offline test environment."""
import configparser
import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "skills" / "humanizer-ru" / "scripts" / "clean_paste.py"
# Plain source discovery without a supplied bundle is not release acceptance.
BUNDLE_ENV = "HUMANIZER_ACCEPTED_BUNDLE"
PIN_ENV = "HUMANIZER_ACCEPTED_MANIFEST_SHA"
STRICT_ENV = "HUMANIZER_REQUIRE_CONSUMERS"
MAX_ARCHIVE = 128 * 1024 * 1024
CORE = "humanizer_ru_tools-4.6.0-py3-none-any.whl"
MCP = "humanizer_ru_tools_mcp-4.6.0-py3-none-any.whl"
CHROME = "humanizer-ru-extension-chrome.zip"
FIREFOX = "humanizer-ru-extension-firefox.zip"
CASES = (
    ("https://example.invalid/read?p=1&q=2&amp;utm_source=chatgpt.com#notes",
     "https://example.invalid/read?p=1&q=2#notes", 1),
    ("https://example.invalid/?utm_source=openai&a=1&amp;b=2&utm_source=chatgpt.com&c=3",
     "https://example.invalid/?a=1&amp;b=2&c=3", 2),
    ("https://example.invalid/?utm_source=author&p=1&amp;q=2#notes",
     "https://example.invalid/?utm_source=author&p=1&amp;q=2#notes", 0),
)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def unavailable(reason):
    strict = os.environ.get(STRICT_ENV, "").strip().lower() not in ("", "0", "false", "no", "off")
    if strict or BUNDLE_ENV in os.environ or PIN_ENV in os.environ:
        raise AssertionError("Required consumer prerequisite: " + reason)
    raise unittest.SkipTest(reason)


def asset_bytes(folder, name, cap):
    path = folder / name
    for p in (path, *path.parents):
        st = p.lstat()
        if p.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
            raise AssertionError("Link in accepted asset path: " + name)
    if not path.is_file() or not 0 < path.stat().st_size <= cap:
        raise AssertionError("Invalid size or file type: " + name)
    with path.open("rb") as f:
        data = f.read(cap + 1)
    if not 0 < len(data) <= cap:
        raise AssertionError("Asset outside size limit: " + name)
    return data


def bundle_zip(name):
    if name not in (CORE, MCP, CHROME, FIREFOX):
        raise AssertionError("Not a consumer asset")
    value, pin = os.environ.get(BUNDLE_ENV), os.environ.get(PIN_ENV)
    if not value:
        unavailable("No accepted bundle supplied; use the offline integration gate")
    folder = Path(value)
    if (not folder.is_absolute() or ".." in folder.parts
            or str(folder).startswith(("//", "\\\\"))):
        raise AssertionError("Expected an absolute local accepted bundle path")
    if not pin or len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin):
        raise AssertionError("Expected the accepted manifest SHA-256")
    manifest = asset_bytes(folder, "manifest.json", 4 * 1024 * 1024)
    if sha(manifest) != pin:
        raise AssertionError("Accepted manifest pin mismatch")
    rec = json.loads(manifest)["assets"][name]
    blob = asset_bytes(folder, name, MAX_ARCHIVE)
    if len(blob) != rec["bytes"] or sha(blob) != rec["sha256"]:
        raise AssertionError("Accepted artifact mismatch: " + name)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries = z.infolist()
        if not 0 < len(entries) <= 128 or sum(e.file_size for e in entries) > MAX_ARCHIVE:
            raise AssertionError("Invalid archive member count or total size")
        names = z.namelist()
        if len(names) != len(set(names)) or set(names) != set(rec["members"]):
            raise AssertionError("Unexpected/duplicate member in " + name)
        files = {}
        for k in names:
            b = z.read(k)
            if len(b) != rec["members"][k]["bytes"] or sha(b) != rec["members"][k]["sha256"]:
                raise AssertionError("Bad member: " + k)
            files[k] = b
        return files


class HtmlAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        key = {"script": "src", "link": "href", "img": "src"}.get(tag)
        if key is not None:
            self.assets.append(dict(attrs).get(key))


class BundleBinding(unittest.TestCase):
    def test_missing_input_is_optional_only_for_plain_source_discovery(self):
        # Keep ordinary OS prerequisites; clear only the three acceptance controls.
        with mock.patch.dict(os.environ):
            for key in (STRICT_ENV, BUNDLE_ENV, PIN_ENV):
                os.environ.pop(key, None)
            reason = "No accepted bundle supplied; use the offline integration gate"
            with self.assertRaisesRegex(unittest.SkipTest, reason):
                bundle_zip(CHROME)
            for method in ("test_engine_inside_both_extension_archives_cleans_offline",
                           "test_wheel_commands_resolve_and_core_dependencies_are_offline"):
                with self.subTest(parent=method):
                    case = Consumer(method)
                    outcome = unittest.TestResult()
                    case.run(outcome)
                    self.assertTrue(outcome.wasSuccessful(), outcome.errors + outcome.failures)
                    self.assertEqual(outcome.testsRun, 1)
                    self.assertEqual([(c.id(), why) for c, why in outcome.skipped], [(case.id(), reason)])
            for key, value in ((STRICT_ENV, "1"), (STRICT_ENV, "true"),
                               (BUNDLE_ENV, ""), (PIN_ENV, ""), (PIN_ENV, "0" * 64)):
                with self.subTest(key=key, value=value), mock.patch.dict(os.environ, {key: value}):
                    with self.assertRaisesRegex(AssertionError, "No accepted bundle"):
                        bundle_zip(CHROME)
            os.environ[BUNDLE_ENV] = "relative folder"
            with self.assertRaisesRegex(AssertionError, "absolute local"):
                bundle_zip(CHROME)

    def test_supplied_non_sibling_path_pin_and_member_binding(self):
        # Synthetic archive only: do not touch the supplied bundle.
        with tempfile.TemporaryDirectory(prefix="consumer tests ") as td:
            folder = Path(td).resolve() / "freeze output" / "candidate 42"
            folder.mkdir(parents=True)
            with zipfile.ZipFile(folder / CHROME, "w") as z:
                z.writestr("proof.txt", b"sample")
            archived = (folder / CHROME).read_bytes()
            record = {"sha256": sha(archived), "bytes": len(archived), "members": {
                "proof.txt": {"sha256": sha(b"sample"), "bytes": 6}}}
            def manifest():
                raw = json.dumps({"assets": {CHROME: record}}).encode()
                (folder / "manifest.json").write_bytes(raw)
                return sha(raw)
            pin = manifest()
            with mock.patch.dict(os.environ, {STRICT_ENV: "1", BUNDLE_ENV: str(folder),
                                              PIN_ENV: pin}, clear=True):
                self.assertEqual(bundle_zip(CHROME), {"proof.txt": b"sample"})
                os.environ[PIN_ENV] = "0" * 64
                with self.assertRaisesRegex(AssertionError, "pin mismatch"):
                    bundle_zip(CHROME)
                record["members"]["proof.txt"]["sha256"] = "f" * 64
                os.environ[PIN_ENV] = manifest()
                with self.assertRaisesRegex(AssertionError, "Bad member"):
                    bundle_zip(CHROME)
                (folder / CHROME).write_bytes(archived + b"changed")
                with self.assertRaisesRegex(AssertionError, "artifact mismatch"):
                    bundle_zip(CHROME)


class Consumer(unittest.TestCase):
    def setUp(self):
        # Host runs in a disposable sandbox. Only generated inputs, never a real git repo/profile.
        temp = tempfile.TemporaryDirectory(prefix="nyx c ", dir=os.environ.get("NYX_C_SCRATCH") or None)
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.work, home, scratch = base / "consumer cwd", base / "empty home", base / "empty tmp"
        for directory in (self.work, home, scratch):
            directory.mkdir()
        self.env = {k: os.environ[k] for k in
                    ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
                    if k in os.environ}
        self.env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "roaming"),
                        LOCALAPPDATA=str(home / "local"), XDG_CONFIG_HOME=str(home / "config"),
                        XDG_CACHE_HOME=str(home / "cache"), TMP=str(scratch), TEMP=str(scratch),
                        TMPDIR=str(scratch), NoDefaultCurrentDirectoryInExePath="1",
                        PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PYTHONNOUSERSITE="1",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
                        PYTHONDONTWRITEBYTECODE="1")

    def cmd(self, args, data=b"", timeout=35):
        return subprocess.run([str(a) for a in args], input=data, cwd=str(self.work),
                              env=self.env, capture_output=True, timeout=timeout, check=False)

    def py(self, file, *args, data=b""):
        return self.cmd([sys.executable, "-I", "-B", "-X", "utf8", file, *args], data)

    def rc(self, proc, code):
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))

    def test_source_clean_drops_only_assistant_fields(self):
        for before, after, n in CASES:
            with self.subTest(before=before):
                p = self.py(CLEAN, "-", "--json", data=before.encode())
                self.rc(p, int(bool(n)))
                result = json.loads(p.stdout)
                self.assertEqual((result["text"], result["counts"]), (after, {"utm": n} if n else {}))
                again = self.py(CLEAN, "-", "--json", data=after.encode())
                self.rc(again, 0)
                self.assertEqual(json.loads(again.stdout)["text"], after)

    def test_browser_cleaner_same_oracle_not_just_python_parity(self):
        node = shutil.which("node", path=self.env.get("PATH"))
        if not node:
            unavailable("No preinstalled Node; browser-engine behavior not checked")
        runner = (
            "const engine=require(process.argv[1]); const fs=require('fs');"
            "const xs=JSON.parse(fs.readFileSync(0,'utf8'));"
            "process.stdout.write(JSON.stringify(xs.map(x=>engine.cleanPaste(x))));")
        p = self.cmd([node, "-e", runner, ROOT / "site/check/engine.js"],
                     json.dumps([r[0] for r in CASES]).encode())
        self.rc(p, 0)
        self.assertEqual([(r["text"], r["counts"]) for r in json.loads(p.stdout)],
                         [(after, {"utm": n} if n else {}) for _, after, n in CASES])

    def test_registered_non_text_codec_is_input_error_not_finding(self):
        data = b"plain\r\n"
        path = self.work / "test.txt"
        path.write_bytes(data)
        for args in (("-", "--json"), (path, "--in-place", "--json")):
            with self.subTest(args=args):
                p = self.py(CLEAN, *args, "--encoding", "rot_13", data=data)
                self.rc(p, 2)
                self.assertTrue(p.stderr.strip())
                self.assertNotIn(b"Traceback", p.stderr)
                self.assertFalse(p.stdout.strip())
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(set(self.work.iterdir()), {path})

    def test_second_dirty_edit_never_replaces_original_backup_or_changes_crlf(self):
        path = self.work / "sample with spaces.md"
        protected = 'const s = "x\u200by";'
        def raw(label, dirty):
            prose = label + ("\u200b" if dirty else "") + " ok \U0001f469\u200d\U0001f4bb"
            return (prose + "\r\n" + chr(96)*3 + "js\r\n" + protected + "\r\n" +
                    chr(96)*3 + "\r\n").encode("utf-8")
        for label in ("one", "two"):
            path.write_bytes(raw(label, True))
            p = self.py(CLEAN, path, "--in-place", "--json")
            self.rc(p, 1)
            self.assertEqual(json.loads(p.stdout)["counts"], {"invisible": 1})
            self.assertEqual(path.read_bytes(), raw(label, False))
        p = self.py(CLEAN, path, "--in-place", "--json")
        self.rc(p, 0)
        self.assertFalse(json.loads(p.stdout)["changed"])
        self.assertEqual({f.name: f.read_bytes() for f in self.work.iterdir()}, {
            path.name: raw("two", False), path.name + ".bak": raw("one", True),
            path.name + ".bak.1": raw("two", True)})

    def test_hook_reads_literal_index_bytes_and_recovers_after_restage(self):
        git = shutil.which("git", path=self.env.get("PATH"))
        if not git:
            unavailable("No local Git; staged entrypoint not tested")
        def g(*args):
            p = self.cmd([git, "-c", "core.autocrlf=false", "--literal-pathspecs", *args])
            self.rc(p, 0)
            return p.stdout
        g("init", "-q", "--template=")
        path = self.work / "-notes [7].md"
        dirty = b"draft \xe2\x80\x8b\n"
        path.write_bytes(dirty)
        g("add", "--", path.name)
        path.write_bytes(b"clean\n")
        def check(expected):
            index = g("ls-files", "--stage", "-z")
            work = path.read_bytes()
            p = self.py(ROOT / "scripts/lint_paths.py", "--staged", "--mode", "clean", "--", path.name)
            self.rc(p, expected)
            self.assertIn(b"notes", p.stdout)
            self.assertEqual(g("ls-files", "--stage", "-z"), index)
            self.assertEqual(path.read_bytes(), work)
        check(1)
        g("add", "--", path.name)
        path.write_bytes(b"\xff")
        check(0)
        g("add", "--", path.name)
        path.write_bytes(b"clean again\n")
        check(2)

    def test_extension_archives_offer_loadable_local_popup_options_and_background(self):
        chrome, firefox = bundle_zip(CHROME), bundle_zip(FIREFOX)
        required = {"manifest.json", "background.js", "common.js", "transaction.js", "content.js",
                    "popup.html", "popup.js", "options.html", "options.js", "ui.css", "engine.js",
                    "facts.js", "rules.json", *(f"icons/{s}.png" for s in (16, 32, 48, 128))}
        # facts_data.json is the builder's one optional split data resource.
        self.assertIn(set(chrome), (required, required | {"facts_data.json"}))
        self.assertEqual(set(chrome), set(firefox))
        for name in chrome.keys() - {"manifest.json"}:
            self.assertEqual(sha(chrome[name]), sha(firefox[name]), name)
        for browser, members in (("chrome", chrome), ("firefox", firefox)):
            with self.subTest(browser=browser):
                m = json.loads(members["manifest.json"])
                self.assertEqual(m["version"], "4.6.0")
                self.assertFalse(m.get("host_permissions"))
                self.assertFalse(m.get("optional_host_permissions"))
                self.assertEqual(set(m["permissions"]),
                                 {"contextMenus", "activeTab", "scripting", "storage", "clipboardWrite"})
                scripts = ([m["background"]["service_worker"]] if browser == "chrome"
                           else m["background"]["scripts"])
                self.assertTrue(scripts)
                for asset in scripts + list(m["icons"].values()):
                    self.assertIn(asset, members)
                for page in (m["action"]["default_popup"], m["options_ui"]["page"]):
                    refs = HtmlAssets()
                    refs.feed(members[page].decode())
                    self.assertTrue(refs.assets, page)
                    for asset in refs.assets:
                        self.assertIn(asset, members, (page, asset))
                self.assertIn("engine.js", members)
                self.assertTrue(json.loads(members["rules.json"]))

    def test_engine_inside_both_extension_archives_cleans_offline(self):
        # A missing bundle is a parent-case prerequisite, never a parameterized skip.
        engines = {name: bundle_zip(name)["engine.js"] for name in (CHROME, FIREFOX)}
        node = shutil.which("node", path=self.env.get("PATH"))
        if not node:
            unavailable("No preinstalled Node: archived engines not executed")
        before = "Mail: a@example.invalid\r\nLine\u200b two"
        after = "Mail: a@example.invalid\r\nLine two"
        suffix = ("\nprocess.stdout.write(JSON.stringify(module.exports.cleanPaste("
                  + json.dumps(before) + ")));\n").encode()
        for name, js in engines.items():
            with self.subTest(archive=name):
                p = self.cmd([node, "-"], js + suffix)
                self.rc(p, 0)
                result = json.loads(p.stdout)
                self.assertEqual((result["text"], result["counts"]), (after, {"invisible": 1}))

    def test_wheel_commands_resolve_and_core_dependencies_are_offline(self):
        wheels = {name: bundle_zip(name) for name in (CORE, MCP)}
        for name, dist, expected in (
            (CORE, "humanizer_ru_tools", {"humanizer-ru-tools": "humanizer_ru_tools.cli:main",
             "humanizer-ru-lint-paths": "humanizer_ru_tools.lint_paths:main"}),
            (MCP, "humanizer_ru_tools_mcp", {"humanizer-ru-tools-mcp": "humanizer_ru_mcp.server:main"})):
            with self.subTest(wheel=name):
                members = wheels[name]
                info = dist + "-4.6.0.dist-info/"
                m = BytesParser().parsebytes(members[info + "METADATA"])
                self.assertEqual(m["Version"], "4.6.0")
                req = m.get_all("Requires-Dist", [])
                if name == CORE:
                    self.assertEqual(req, [])
                    for f in ("scripts/rules.json", "prompt/chat.md", "skill/SKILL.md",
                              "scripts/check_facts.py", "scripts/clean_paste.py", "scripts/lint_style.py"):
                        self.assertTrue(members["humanizer_ru_tools/" + f])
                else:
                    self.assertIn("humanizer-ru-tools==4.6.0", req)
                    sdk = [r for r in req if r.startswith("mcp")]
                    self.assertEqual(len(sdk), 1)
                    self.assertEqual(set(sdk[0][3:].split(",")), {"<2", ">=1.12"})
                c = configparser.ConfigParser()
                c.read_string(members[info + "entry_points.txt"].decode())
                self.assertEqual(dict(c["console_scripts"]), expected)
                rows = list(csv.reader(io.StringIO(members[info + "RECORD"].decode())))
                self.assertEqual(sorted(r[0] for r in rows), sorted(members))
                for target in expected.values():
                    self.assertIn(target.split(":")[0].replace(".", "/") + ".py", members)

    def test_preinstalled_bound_tools_cli_uses_utf8_stdin_without_touching_cwd(self):
        members = bundle_zip(CORE)
        hashes = {k: sha(v) for k, v in members.items() if k.startswith("humanizer_ru_tools/")}
        p = self.cmd([sys.executable, "-I", "-B", "-X", "utf8", "-c", CLI_CHECK],
                     json.dumps({"humanizer-ru-tools": hashes}).encode())
        if p.returncode == 77:
            unavailable(p.stderr.decode().strip())
        self.rc(p, 0)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_installed_mcp_recovers_with_same_session_and_keeps_result_forms_in_sync(self):
        # The gate provisions accepted wheels offline; the tests never install anything.
        payload = {}
        for wheel, dist, pkg in ((CORE, "humanizer-ru-tools", "humanizer_ru_tools/"),
                                 (MCP, "humanizer-ru-tools-mcp", "humanizer_ru_mcp/")):
            payload[dist] = {k: sha(v) for k, v in bundle_zip(wheel).items() if k.startswith(pkg)}
        p = self.cmd([sys.executable, "-I", "-B", "-X", "utf8", "-c", MCP_WIRE],
                     json.dumps(payload).encode(), timeout=60)
        if p.returncode == 77:
            unavailable(p.stderr.decode().strip())
        self.rc(p, 0)


BIND_INSTALLED = r'''
import asyncio, hashlib, importlib.metadata as md, importlib.util as iu, json, sys
expected = json.load(sys.stdin)
def skip(reason):
    print(reason, file=sys.stderr)
    raise SystemExit(77)
for name, files in expected.items():
    try:
        dist = md.distribution(name)
    except md.PackageNotFoundError:
        skip("Missing preinstalled " + name + "; installed consumer not exercised")
    if dist.version != "4.6.0":
        skip("Installed " + name + " is not the rehearsal version")
    pkg = next(iter(files)).partition("/")[0]
    spec = iu.find_spec(pkg)
    from pathlib import Path
    if not spec or not spec.origin or Path(spec.origin).resolve() != Path(dist.locate_file(pkg+"/__init__.py")).resolve():
        raise ValueError("Imported module does not resolve to the verified installation: " + pkg)
    for path, h in files.items():
        if hashlib.sha256(Path(dist.locate_file(path)).read_bytes()).hexdigest() != h:
            raise ValueError("Installed member does not match supplied wheel: " + path)
'''

CLI_CHECK = BIND_INSTALLED + r'''
import subprocess
cmd = [sys.executable,"-I","-B","-X","utf8","-m","humanizer_ru_tools"]
def call(args, data=b""):
    return subprocess.run(cmd + args, input=data, capture_output=True, timeout=10)
version = call(["version"])
if version.returncode != 0 or version.stdout.decode().strip() != "4.6.0":
    raise AssertionError((version.returncode, version.stdout, version.stderr))
p = call(["clean", "-", "--json"], "ш\u200bаг\r\n".encode())
if p.returncode != 1:
    raise AssertionError((p.returncode, p.stdout, p.stderr))
result = json.loads(p.stdout)
if (result["file"], result["text"], result["counts"]) != ("-", "шаг\r\n", {"invisible":1}):
    raise AssertionError(result)
'''

MCP_WIRE = BIND_INSTALLED + r'''
try:
    v = md.version("mcp")
except md.PackageNotFoundError:
    skip("No preinstalled SDK; MCP stdio not exercised")
if v.split(".")[0] != "1":
    skip("Preinstalled SDK is not v1; MCP stdio not exercised")
async def run():
    child = await asyncio.create_subprocess_exec(sys.executable, "-I", "-B", "-X", "utf8",
            "-m", "humanizer_ru_mcp", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    async def send(obj):
        child.stdin.write((json.dumps(dict(jsonrpc="2.0", **obj))+"\n").encode())
        await child.stdin.drain()
    async def req(n, method, params):
        await send(dict(id=n, method=method, params=params))
        while True:
            line = await asyncio.wait_for(child.stdout.readline(), 6)
            if not line:
                raise EOFError("MCP closed before responding")
            msg = json.loads(line)
            if msg.get("id") == n:
                return msg
            if "id" in msg or "method" not in msg:
                raise ValueError("unrelated JSON-RPC payload")
    try:
        init = await req(1,"initialize",dict(protocolVersion="2025-06-18",capabilities={},
                                                clientInfo=dict(name="synthetic-consumer",version="1")))
        if init["result"]["serverInfo"]["version"] != "4.6.0":
            raise AssertionError("wrong server version")
        await send(dict(method="notifications/initialized"))
        malformed = await req(2,"tools/call",dict(name="clean_paste", arguments={"path":"literal.txt"}))
        if malformed["error"]["code"] != -32602:
            raise AssertionError(malformed)
        good = await req(3,"tools/call",dict(name="clean_paste",arguments={"text":"a\u200bb\r\n"}))
        r = good["result"]
        if (r.get("isError",False) or r["structuredContent"] != {"text":"ab\r\n","removed":{"invisible":1}}
                or len(r["content"]) != 1 or r["content"][0]["type"] != "text"
                or json.loads(r["content"][0]["text"]) != r["structuredContent"]):
            raise AssertionError(r)
    finally:
        child.stdin.close()
        try:
            await asyncio.wait_for(child.wait(), 4)
        except asyncio.TimeoutError:
            child.kill()
            await child.wait()
asyncio.run(run())
'''


if __name__ == "__main__":
    unittest.main()
