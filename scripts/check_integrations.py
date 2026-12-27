"""Offline acceptance of one prepared release, never an artifact builder or publisher."""
import argparse
import email
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CORE = "humanizer_ru_tools"
MCP = "humanizer_ru_tools_mcp"
EXT = "humanizer-ru-extension-chrome.zip"
PAGES = "artifact.tar"
CAP = 128 * 1024 * 1024
CORE_FILES = {
    "__init__.py": "packaging/humanizer_ru_tools/__init__.py",
    "__main__.py": "packaging/humanizer_ru_tools/__main__.py",
    "cli.py": "packaging/humanizer_ru_tools/cli.py",
    "lint_paths.py": "packaging/humanizer_ru_tools/lint_paths.py",
    "skill/SKILL.md": "skills/humanizer-ru/SKILL.md",
    "prompt/chat.md": "prompt/chat.md",
    **{"scripts/" + n: "skills/humanizer-ru/scripts/" + n for n in
       ("rules.json", "check_facts.py", "clean_paste.py", "lint_style.py")},
}
MCP_FILES = {n: "mcp/humanizer_ru_mcp/" + n for n in ("__init__.py", "__main__.py", "server.py")}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def regular(path):
    path = Path(path).absolute()
    for node in (path,) + tuple(path.parents):
        info = node.lstat()
        need(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400),
             "Ссылка вместо обычного пути: " + str(node))
    need(path.is_file(), "Нет файла: " + str(path))
    return path


def digest(path):
    with regular(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(pairs):
    data = {}
    for k, v in pairs:
        need(k not in data, "Повтор поля: " + k)
        data[k] = v
    return data


def snapshot(bundle, to, manifest_sha=None, source_commit=None):
    # Hash exactly the manifest bytes used for this private working copy, not a later reread.
    manifest_path = regular(bundle / "manifest.json")
    need(manifest_path.stat().st_size <= 4 * 1024 * 1024, "Слишком большой манифест")
    raw = manifest_path.read_bytes()
    need(manifest_sha is None or hashlib.sha256(raw).hexdigest() == manifest_sha,
         "SHA манифеста не совпал с внешней записью")
    info = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    need(source_commit is None or info.get("commit") == source_commit, "Не тот SHA в манифесте")
    need(type(info["schema"]) is int and info["schema"] == 1, "Не та схема комплекта")
    version = info["version"]
    need(isinstance(version, str) and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version),
         "Не та версия комплекта")
    wheels = [f"{name}-{version}-py3-none-any.whl" for name in (CORE, MCP)]
    names = wheels + ["humanizer-ru-skill.zip", "humanizer-ru-directory.zip", EXT,
                      "humanizer-ru-extension-firefox.zip", PAGES]
    need(isinstance(info["assets"], dict) and set(info["assets"]) == set(names), "Состав комплекта не совпал")
    to.mkdir()
    for name in names:
        entry = info["assets"][name]
        need(isinstance(entry, dict), "Неверная запись комплекта: " + name)
        sha = entry.get("sha256")
        need(isinstance(sha, str) and re.fullmatch("[a-f0-9]{64}", sha), "Неверный SHA: " + name)
        need("version" not in entry or entry["version"] == version, "Неверная версия вложения: " + name)
        src = regular(bundle / name)
        size = src.stat().st_size
        need(0 < size <= CAP, "Размер вне лимита: " + name)
        need("bytes" not in entry or (type(entry["bytes"]) is int and entry["bytes"] == size),
             "Размер не совпал с манифестом: " + name)
        shutil.copyfile(src, to / name)
        need(digest(to / name) == sha, "SHA не совпал: " + name)
        print(f"{name} sha256={sha}", flush=True)
    # Consumers must read the same validated manifest bytes, never reopen the mount.
    (to / "manifest.json").write_bytes(raw)
    return version, [to / name for name in wheels]


def inspect_wheel(path, dist, version):
    module, mapping = (CORE, CORE_FILES) if dist == CORE else ("humanizer_ru_mcp", MCP_FILES)
    info = f"{dist}-{version}.dist-info/"
    names = {module + "/" + k: regular(ROOT / v) for k, v in mapping.items()}
    meta_names = {"METADATA", "WHEEL", "RECORD", "entry_points.txt", "top_level.txt",
                  "LICENSE", "licenses/LICENSE"}
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        need(len(entries) <= 64 and sum(e.file_size for e in entries) <= CAP, "Лимит wheel")
        paths = z.namelist()
        need(len(set(paths)) == len(paths), "Повтор пути в wheel")
        need(set(names) <= set(paths), "В wheel нет модуля или данных")
        for e in entries:
            need((e.external_attr >> 16) & 0o170000 in (0, 0o100000), "Ссылка в wheel: " + e.filename)
            if e.filename in names:
                need(z.read(e) == names[e.filename].read_bytes(), "Исходник не совпал: " + e.filename)
            else:
                need(e.filename.startswith(info) and e.filename[len(info):] in meta_names,
                     "Лишний путь в wheel: " + e.filename)
        for name in ("METADATA", "WHEEL", "RECORD", "entry_points.txt"):
            need(info + name in paths, "Нет метаданных: " + name)
        meta = email.message_from_bytes(z.read(info + "METADATA"))
        need(meta["Name"] == dist.replace("_", "-") and meta["Version"] == version, "Версия/имя wheel")
        requirements = meta.get_all("Requires-Dist", [])
        if dist == CORE:
            need(not requirements, "У автономного CLI появились зависимости")
        else:
            compact = [re.sub(r"\s+", "", x).lower() for x in requirements]
            need(len(compact) == 2 and f"humanizer-ru-tools=={version}" in compact
                 and any(x in ("mcp<2,>=1.12", "mcp>=1.12,<2") for x in compact),
                 "MCP wheel: неверная привязка к CLI или SDK")


def unpack_site(archive, target):
    target.mkdir()
    seen = set()
    total = count = 0
    with tarfile.open(archive, "r:") as tar:
        for entry in tar:
            count += 1
            need(count <= 10000, "Слишком много элементов Pages")
            name = entry.name
            while name.startswith("./"):
                name = name[2:]
            name = name.rstrip("/") if entry.isdir() else name
            if name in ("", ".") and entry.isdir():
                continue
            parts = name.split("/")
            need(all(p and p not in (".", "..") and not p.endswith((" ", ".")) and
                     not re.search(r'[<>:"\\|?*\x00-\x1f]', p) and not PureWindowsPath(p).is_reserved()
                     for p in parts), "Небезопасный путь Pages")
            key = name.casefold()
            need(key not in seen, "Повтор пути Pages")
            seen.add(key)
            path = target.joinpath(*parts)
            need(entry.isdir() or entry.isreg(), "Pages допускает только обычные файлы и каталоги")
            if entry.isdir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            total += entry.size
            need(0 <= entry.size <= CAP and total <= CAP, "Превышен лимит Pages")
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(entry) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            need(path.stat().st_size == entry.size, "Неполный файл Pages")
    for rel in ("check/index.html", "sverka/index.html"):
        regular(target / rel)


def run(argv, cwd, env, *, data=None, expected=0, timeout=300):
    result = subprocess.run(list(map(str, argv)), cwd=cwd, env=env, input=data or b"",
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    if result.returncode != expected:
        # Do not echo env, command arguments, or private machine configuration.
        for stream in (result.stdout, result.stderr):
            print(stream[-8000:].decode("utf-8", "replace"), file=sys.stderr)
        raise ValueError(f"{Path(argv[0]).name}: код {result.returncode}, ожидался {expected}")
    return result


def wheelhouse():
    value = os.environ.get("HUMANIZER_WHEELHOUSE") or os.environ.get("PIP_FIND_LINKS", "")
    need(value and (value.startswith("file:") or not re.match(r"^[\w+.-]+://", value))
         and not value.startswith(("\\\\", "//")),
         "Укажите один локальный каталог HUMANIZER_WHEELHOUSE")
    if value.startswith("file:"):
        from urllib.parse import urlsplit
        from urllib.request import url2pathname
        url = urlsplit(value)
        need(not url.netloc and not url.query and not url.fragment, "Ожидался локальный file URI")
        value = url2pathname(url.path)
        need(not value.startswith(("\\\\", "//")), "Сетевой каталог вместо локального")
    path = Path(value).resolve(strict=True)
    need(path.is_dir() and any(path.glob("*.whl")), "В wheelhouse нет wheel")
    # No remote direct requirements hiding in a local wheel, HTML find-links, or sdists.
    # The provisioner supplies a dedicated, trusted wheel-only directory for this OS.
    for item in path.iterdir():
        regular(item)
        need(not item.name.lower().startswith((CORE + "-", MCP + "-")),
             "Wheel продукта должен поступать только из принятого комплекта")
        need(item.suffix == ".whl", "В wheelhouse допустимы только wheel: " + item.name)
        with zipfile.ZipFile(item) as z:
            # Bundled dependencies (e.g. setuptools/_vendor) have their own metadata.
            fields = [p for p in z.infolist()
                      if re.fullmatch(r"[^/\\]+\.dist-info/METADATA", p.filename)]
            need(len(fields) == 1 and fields[0].file_size <= 4 * 1024 * 1024, "Неверные метаданные wheelhouse")
            meta = email.message_from_bytes(z.read(fields[0]))
            for dep in meta.get_all("Requires-Dist", []):
                need("@" not in dep and "://" not in dep, "Внешняя ссылка в зависимости wheelhouse")
    return path


def environment(deps, work):
    keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "LANG", "LC_ALL",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "DISPLAY",
            "PLAYWRIGHT_BROWSERS_PATH", "HUMANIZER_CHROMIUM")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    home = work / "home"
    home.mkdir()
    env.update(HOME=str(home), USERPROFILE=str(home), XDG_CACHE_HOME=str(home / ".cache"),
               APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"),
               NoDefaultCurrentDirectoryInExePath="1")
    # The URI is one pip find-links element even for a path containing spaces.
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_FIND_LINKS=deps.as_uri(),
               PIP_NO_CACHE_DIR="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1",
               PIP_KEYRING_PROVIDER="disabled", VIRTUALENV_DOWNLOAD="0", VIRTUALENV_NO_PERIODIC_UPDATE="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
               TMP=str(work), TEMP=str(work), TMPDIR=str(work), NO_COLOR="1",
               HUMANIZER_REQUIRE_INTEGRATIONS="1", HUMANIZER_EXTENSION_DOM="1", REQUIRE_BUILD="1")
    return env

SUITE = """
import sys, unittest
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern=sys.argv[2])
def ids(node):
    if isinstance(node, unittest.TestSuite):
        for part in node:
            yield from ids(part)
    else:
        yield node.id()
names = list(ids(suite))
if (len(names) != len(set(names)) or len(names) < int(sys.argv[3])
        or not all(sum(n.endswith(s) for n in names) == 1 for s in sys.argv[4:])):
    raise SystemExit("Обязательные тесты не найдены: " + repr(names))
r = unittest.TextTestRunner(verbosity=2).run(suite)
if not r.wasSuccessful() or r.skipped or r.expectedFailures or r.testsRun != len(names):
    raise SystemExit("Пропуск, неполный прогон или ошибка интеграции")
print("OK", sys.argv[2], r.testsRun)
"""

ORIGIN = """
import json, sys, sysconfig
from importlib import import_module, metadata
from pathlib import Path
base = Path(sysconfig.get_path("purelib")).resolve()
if Path(sys.prefix).resolve() == Path(sys.base_prefix).resolve():
    raise SystemExit("Ожидалось отдельное окружение")
for name, module, sha, ver, commands in json.loads(sys.argv[1]):
    dist = metadata.distribution(name)
    url = json.loads(dist.read_text("direct_url.json"))
    archive = url["archive_info"]
    if (dist.version != ver or archive.get("hashes", {}).get("sha256") != sha
            or not url["url"].startswith("file:")):
        raise SystemExit("Установлен другой wheel: " + name)
    entry = {e.name:e.value for e in dist.entry_points if e.group == "console_scripts"}
    if entry != commands:
        raise SystemExit("Не те точки входа: " + name)
    if not Path(import_module(module).__file__).resolve().is_relative_to(base):
        raise SystemExit("Импорт не из тестового окружения: " + name)
"""


def build_copies(work, python, env, version):
    # Two cold, disjoint source trees; never build in the checkout or overwrite the input wheels.
    env = dict(env, SOURCE_DATE_EPOCH="1704067200", PYTHONHASHSEED="0")
    groups = [(CORE, dict(CORE_FILES), ("pyproject.toml", "README.en.md", "MANIFEST.in", "LICENSE",
                                        "packaging/humanizer_ru_tools/_build/guard.py")),
              (MCP, dict(MCP_FILES), ("mcp/pyproject.toml", "mcp/README.md"))]
    for name, mapping, extra in groups:
        hashes = []
        for i in (1, 2):
            stage = work / f"build-{name}-{i}"
            staged = list(mapping.values()) + list(extra)
            if name == MCP:
                for rel in ("mcp/LICENSE", "mcp/MANIFEST.in"):
                    if (ROOT / rel).exists():
                        staged.append(rel)
            for rel in staged:
                source = regular(ROOT / rel)
                dest = stage / (rel[4:] if name == MCP else rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
            run([python, "-I", "-B", "-m", "build", "--no-isolation", "--wheel"], stage, env)
            wheels = list((stage / "dist").glob("*.whl"))
            need(len(wheels) == 1, "Ожидался один пересобранный wheel")
            inspect_wheel(wheels[0], name, version)
            hashes.append(digest(wheels[0]))
        need(hashes[0] == hashes[1], "Две холодные сборки различаются: " + name)
        print("Две локальные сборки:", name, hashes[0], flush=True)


def suite(python, cwd, env, directory, pattern, minimum, *must):
    result = run([python, "-I", "-B", "-X", "utf8", "-c", SUITE, ROOT / directory,
                  pattern, str(minimum), *must], cwd, env, timeout=900)
    print(result.stdout.decode("utf-8").strip(), flush=True)


def parity(entry, python, cwd, env):
    folder = ROOT / "skills" / "humanizer-ru" / "scripts"
    after = cwd / "после правки.txt"
    after.write_bytes("Цена 260 рублей.\r\n".encode())
    cases = [
        ("lint", "lint_style", ["-", "--json"], "Сегодня три человека.".encode(), 0),
        ("clean", "clean_paste", ["-"], "При\u200bвет!\r\n".encode(), 1),
        ("check", "check_facts", ["--json", "-", str(after)], "Цена 240 рублей.\r\n".encode(), 1),
        ("check", "check_facts", ["--json", str(after), str(after)], b"", 0),
    ]
    for cmd, mod, flags, data, code in cases:
        cli = run([entry, cmd, *flags], cwd, env, data=data, expected=code)
        src = run([python, "-I", "-B", "-X", "utf8", folder / (mod + ".py"), *flags],
                  cwd, env, data=data, expected=code)
        need((cli.stdout, cli.stderr) == (src.stdout, src.stderr), "Вывод CLI отличается: " + cmd)


def installed_hook(work, env, bindir, exe):
    # Separate from the official git-revision hook tested by tests/test_action.py.
    # This hook exercises the *accepted* wheel's staged console script in a consumer.
    pre = regular(bindir / ("pre-commit" + exe))
    consumer = work / "wheel hooks"
    consumer.mkdir()
    run(["git", "init", "-q"], consumer, env)
    run(["git", "config", "core.autocrlf", "false"], consumer, env)
    run(["git", "config", "user.name", "Test"], consumer, env)
    run(["git", "config", "user.email", "test@invalid.example"], consumer, env)
    config = consumer / ".pre-commit-config.yaml"
    config.write_text("repos:\n- repo: local\n  hooks:\n  - id: accepted-clean\n"
                      "    name: accepted-clean\n    language: system\n"
                      "    entry: humanizer-ru-lint-paths --staged --mode clean\n"
                      "    args: ['--']\n    types: [file]\n", encoding="utf-8")
    run(["git", "add", "--", config.name], consumer, env)
    run(["git", "commit", "-qm", "fixture"], consumer, env)
    run([pre, "install", "--install-hooks"], consumer, env)
    name = "проверка [1].md"
    text = consumer / name
    text.write_bytes(b"a\xffb")
    run(["git", "add", "--", name], consumer, env)
    text.write_bytes(b"clean working copy\n")
    def staged():
        return run(["git", "ls-files", "--stage", "-z"], consumer, env).stdout
    before = staged()
    result = run([pre, "run", "accepted-clean", "--verbose", "--files", name], consumer, env, expected=1)
    message = result.stdout + result.stderr
    need(b"exit code: 2" in message and b"UTF-8" in message and name.encode() in message,
         "Хук принятого wheel не сообщил об ошибке индексированного файла")
    need(before == staged() and text.read_bytes() == b"clean working copy\n", "Хук изменил исходник")
    run(["git", "add", "--", name], consumer, env)
    text.write_bytes(b"\xff")
    before = staged()
    passed = run([pre, "run", "accepted-clean", "--verbose", "--files", name], consumer, env)
    need(b"Passed" in (passed.stdout + passed.stderr) and b"(no files to check)" not in (passed.stdout + passed.stderr),
         "Хук не запустился")
    need(before == staged() and text.read_bytes() == b"\xff", "Хук изменил источник")


def verify_extension_pair(chrome_path, firefox_path, version):
    """Firefox may differ from the accepted Chrome payload only in its manifest."""
    def member_table(archive):
        infos = archive.infolist()
        need(0 < len(infos) <= 128 and sum(e.file_size for e in infos) <= CAP,
             "Неверный размер расширения")
        need(all(not e.is_dir() and not e.flag_bits & 1 and
                 stat.S_IFMT(e.external_attr >> 16) in (0, stat.S_IFREG) for e in infos),
             "Небезопасный элемент расширения")
        result = {e.filename: e for e in infos}
        need(len(result) == len(infos) and "manifest.json" in result, "Повтор пути или нет манифеста")
        return result
    with zipfile.ZipFile(regular(chrome_path)) as chrome, zipfile.ZipFile(regular(firefox_path)) as firefox:
        left, right = member_table(chrome), member_table(firefox)
        need(set(left) == set(right), "Файлы Firefox отличаются от Chromium")
        for name in sorted(set(left) - {"manifest.json"}):
            need(chrome.read(left[name]) == firefox.read(right[name]), "Не совпали байты Firefox: " + name)
        c = json.loads(chrome.read(left["manifest.json"]), object_pairs_hook=unique)
        f = json.loads(firefox.read(right["manifest.json"]), object_pairs_hook=unique)
        need(c.get("version") == version and c.get("manifest_version") == 3
             and c.get("background", {}).get("service_worker") == "background.js"
             and "browser_specific_settings" not in c, "Не тот манифест Chromium")
        expected = dict(c, background={"scripts": ["background.js"]}, browser_specific_settings={
            "gecko": {"id": "humanizer-ru@vladimir-human.github.io",
                      "data_collection_permissions": {"required": ["none"]}}})
        need(f == expected, "Принятый манифест Firefox отличается от согласованного")


def compare_extension_build(accepted, rebuilt):
    for name in (EXT, "humanizer-ru-extension-firefox.zip"):
        need(digest(accepted / name) == digest(rebuilt / name),
             "Frozen extension differs from this checkout: " + name)


def check_checkout_commit(source_commit=None):
    if source_commit is not None:
        need(isinstance(source_commit, str) and re.fullmatch(r"[0-9a-f]{40}", source_commit),
             "Неверный SHA исходников")
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=ROOT, timeout=20)
    actual = head.decode("ascii").strip()
    need(re.fullmatch(r"[0-9a-f]{40}", actual) is not None, "Не удалось определить HEAD")
    need(source_commit is None or actual == source_commit, "Проверяемый checkout не на принятом SHA")
    return actual


def verify_public_checkout(root, paths, env, revision):
    # A matching HEAD does not prove a test entry point, its working bytes or its index entry.
    # git diff alone can skip assume-unchanged/skip-worktree paths. Use exact blob bytes.
    paths = tuple(sorted(set(paths)))
    for rel in paths:
        path = regular(root / rel)
        committed = run(["git", "cat-file", "blob", revision + ":" + rel], root, env).stdout
        need(path.read_bytes() == committed, "Проверяемый файл отличается от коммита: " + rel)
    run(["git", "--literal-pathspecs", "ls-files", "--error-unmatch", "--", *paths], root, env)
    run(["git", "--literal-pathspecs", "diff", "--cached", "--no-ext-diff", "--exit-code",
         "--quiet", revision, "--", *paths], root, env)


def verify(bundle, native_menu_python=None, manifest_sha=None, source_commit=None):
    need((manifest_sha is None) == (source_commit is None), "Внешний SHA манифеста и SHA исходников укажите вместе")
    if os.environ.get("HUMANIZER_REQUIRE_INTEGRATIONS") == "1":
        need(manifest_sha is not None, "The required gate needs the external manifest SHA and source commit")
    if source_commit is not None:
        need(isinstance(manifest_sha, str) and re.fullmatch(r"[0-9a-f]{64}", manifest_sha),
             "Неверный внешний SHA манифеста")
        check_checkout_commit(source_commit)
        expected_commit = source_commit
    else:
        expected_commit = check_checkout_commit()
    need(sys.version_info[:2] in ((3, 12), (3, 13)), "Для проверки нужен Python 3.12 или 3.13")
    if native_menu_python is not None:
        need(sys.platform.startswith("linux") and native_menu_python.is_absolute(), "Нужен абсолютный Linux Python")
        native_menu_python = regular(native_menu_python)
    deps = wheelhouse()
    base = Path(tempfile.gettempdir()).resolve(strict=True)
    need(not base.is_relative_to(ROOT), "Временный каталог должен быть вне репозитория")
    with tempfile.TemporaryDirectory(prefix="hr-integrations-", dir=base) as temp:
        work = Path(temp)
        env = environment(deps, work)
        version, wheels = snapshot(bundle, work / "accepted", manifest_sha, expected_commit)
        test_inputs = [
            "scripts/build_extension.py", "scripts/check_browser.py", "scripts/check_integrations.py",
            "scripts/release_bundle.py", "scripts/integration-requirements.txt",
            "tests/test_integration_gate.py", "tests/test_release_consumer_binding.py",
            "tests/test_nyx_c.py", "site/check/engine.js", "docs/ci-usage.md",
            "mcp/tests/test_server.py", "tests/test_extension.py", "tests/test_action.py",
            "action.yml", ".pre-commit-hooks.yaml", "pyproject.toml", "MANIFEST.in",
            "scripts/lint_paths.py", "README.md", "README.en.md", "LICENSE", ".claude-plugin/icon.png",
            "packaging/humanizer_ru_tools/_build/guard.py", "mcp/pyproject.toml", "mcp/README.md",
            "site/check/facts.js", "site/check/rules.json",
            *("extension/" + n for n in ("manifest.json", "background.js", "common.js", "transaction.js",
                                         "content.js", "popup.html", "popup.js", "options.html", "options.js", "ui.css")),
            *CORE_FILES.values(), *MCP_FILES.values(),
        ]
        for rel in ("mcp/LICENSE", "mcp/MANIFEST.in", "site/check/facts_data.json"):
            tracked = run(["git", "--literal-pathspecs", "ls-tree", "-z", "--name-only",
                           expected_commit, "--", rel], ROOT, env).stdout
            if tracked or (ROOT / rel).exists() or (ROOT / rel).is_symlink():
                test_inputs.append(rel)
        verify_public_checkout(ROOT, test_inputs, env, expected_commit)
        verify_extension_pair(work / "accepted" / EXT, work / "accepted" / "humanizer-ru-extension-firefox.zip", version)
        rebuilt = work / "regenerated extensions"
        run([sys.executable, "-I", "-B", ROOT / "scripts/build_extension.py",
             "--out", rebuilt / "extension"], work, env)
        compare_extension_build(work / "accepted", rebuilt)
        for name, path in zip((CORE, MCP), wheels):
            inspect_wheel(path, name, version)
        venv = work / "venv"
        run([sys.executable, "-I", "-m", "venv", venv], work, env)
        bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
        exe = ".exe" if os.name == "nt" else ""
        python = regular(bin_dir / ("python" + exe)) if os.name == "nt" else bin_dir / "python"
        env["PATH"] = str(bin_dir) + os.pathsep + env["PATH"]
        flags = [python, "-I", "-m", "pip"]
        reqs = ROOT / "scripts" / "integration-requirements.txt"
        run([*flags, "install", "--no-index", "--no-cache-dir", "--only-binary=:all:",
             "--find-links", deps.as_uri(), "-r", regular(reqs), *wheels], work, env)
        run([*flags, "check"], work, env)
        expected = [
            ("humanizer-ru-tools", "humanizer_ru_tools.cli", digest(wheels[0]), version,
             {"humanizer-ru-tools": "humanizer_ru_tools.cli:main",
              "humanizer-ru-lint-paths": "humanizer_ru_tools.lint_paths:main"}),
            ("humanizer-ru-tools-mcp", "humanizer_ru_mcp.server", digest(wheels[1]), version,
             {"humanizer-ru-tools-mcp": "humanizer_ru_mcp.server:main"}),
        ]
        run([python, "-I", "-B", "-c", ORIGIN, json.dumps(expected)], work, env)
        entry = regular(bin_dir / ("humanizer-ru-tools" + exe))
        need(run([entry, "--version"], work, env).stdout.decode().strip() == version, "Не та версия CLI")
        run([entry, "--self-test"], work, env)
        parity(entry, python, work, env)
        # A git-backed pre-commit installs the hook at HEAD, not from dirty checkout files.
        core_inputs = ["action.yml", ".pre-commit-hooks.yaml", "pyproject.toml", "MANIFEST.in",
                       "scripts/lint_paths.py", "tests/test_action.py", *CORE_FILES.values(),
                       "README.en.md", "LICENSE", "packaging/humanizer_ru_tools/_build/guard.py"]
        run(["git", "--literal-pathspecs", "ls-files", "--error-unmatch", "--", *core_inputs], ROOT, env)
        run(["git", "diff", "--no-ext-diff", "--exit-code", "--quiet", "HEAD", "--", *core_inputs], ROOT, env)
        installed_hook(work, env, bin_dir, exe)
        build_copies(work, python, env, version)
        # Run these in the wheel environment, not in pre-install source discovery.
        accepted = work / "accepted"
        if manifest_sha is None:
            print("Local rehearsal only: manifest digest is not independently attested.", file=sys.stderr)
        consumers = dict(env, HUMANIZER_REQUIRE_CONSUMERS="1", NYX_C_SCRATCH=str(work),
                         HUMANIZER_ACCEPTED_BUNDLE=str(accepted),
                         HUMANIZER_ACCEPTED_MANIFEST_SHA=manifest_sha or digest(accepted / "manifest.json"))
        suite(python, work, consumers, "tests", "test_nyx_c.py", 12,
              ".BundleBinding.test_missing_input_is_optional_only_for_plain_source_discovery",
              ".BundleBinding.test_supplied_non_sibling_path_pin_and_member_binding",
              ".Consumer.test_source_clean_drops_only_assistant_fields",
              ".Consumer.test_browser_cleaner_same_oracle_not_just_python_parity",
              ".Consumer.test_registered_non_text_codec_is_input_error_not_finding",
              ".Consumer.test_second_dirty_edit_never_replaces_original_backup_or_changes_crlf",
              ".Consumer.test_hook_reads_literal_index_bytes_and_recovers_after_restage",
              ".Consumer.test_extension_archives_offer_loadable_local_popup_options_and_background",
              ".Consumer.test_engine_inside_both_extension_archives_cleans_offline",
              ".Consumer.test_wheel_commands_resolve_and_core_dependencies_are_offline",
              ".Consumer.test_preinstalled_bound_tools_cli_uses_utf8_stdin_without_touching_cwd",
              ".Consumer.test_installed_mcp_recovers_with_same_session_and_keeps_result_forms_in_sync")
        suite(python, work, env, "tests", "test_integration_gate.py", 7,
              ".ArtifactBoundary.test_wheel_metadata_must_be_at_root_and_unique",
              ".ArtifactBoundary.test_firefox_bytes_and_permissions_must_match_accepted_chromium",
              ".ArtifactBoundary.test_independent_manifest_digest_checked_before_copy",
              ".ArtifactBoundary.test_pages_never_traverses_or_reads_a_link",
              ".ArtifactBoundary.test_duplicate_fields_and_unexpected_asset_names",
              ".ArtifactBoundary.test_changed_byte_rejected_before_install",
              ".ArtifactBoundary.test_stdlib_discovers_hook_test_without_pre_commit")
        suite(python, work, env, "mcp/tests", "test_server.py", 11,
              ".test_exact_version_and_stdio_only", ".test_wire_stdout_has_only_protocol",
              ".test_schema_errors_are_protocol_errors_and_session_recovers")
        suite(python, work, env, "tests", "test_action.py", 9,
              ".test_action_metadata_single_fixed_command", ".test_action_consumer_added_deleted_empty_and_cli_parity",
              ".test_summary_shows_blocking_paste_after_many_style_warnings",
              ".test_real_installed_hooks_separate_from_action", ".test_action_bad_utf8_in_both_orders_and_precedence")
        suite(python, work, env, "tests", "test_extension.py", 8,
              ".ExtensionTests.test_packages_match_accepted_inputs",
              ".ExtensionTests.test_build_is_repeatable_and_rejects_stale_unpack",
              ".ExtensionTests.test_source_tree_owns_only_shell",
              ".ExtensionTests.test_javascript_and_real_engines",
              ".ExtensionTests.test_popup_privacy_marker_is_not_part_of_the_cleaned_word",
              ".ExtensionTests.test_transaction_confirmation_revision_cancel_and_undo",
              ".ExtensionTests.test_real_dom_with_mocked_extension_transport",
              ".ExtensionTests.test_background_uses_sender_binding_and_revokes_tab_switch")
        site = work / "site"
        unpack_site(work / "accepted" / PAGES, site)
        # The independent browser checker must consume the accepted ZIP and extracted Pages.
        browser_python = native_menu_python if native_menu_python is not None else python
        run([browser_python, "-I", "-B", "-X", "utf8", ROOT / "scripts/check_browser.py",
             "--extension-zip", work / "accepted" / EXT, "--site-dir", site,
             *(["--native-menu"] if native_menu_python is not None else [])], ROOT, env, timeout=600)
        print("Пройдены проверки CLI, MCP, Action/pre-commit и браузера:", version)


def main():
    parser = argparse.ArgumentParser(description="Офлайн-проверка принятого комплекта из отдельного окружения.")
    parser.add_argument("--bundle", type=Path, help="каталог с manifest.json и семью артефактами")
    parser.add_argument("--native-menu-python", type=Path,
                        help="выделенный Linux Python с Playwright и pyatspi для проверки настоящего меню")
    parser.add_argument("--manifest-sha", help="внешний SHA-256 манифеста из freeze")
    parser.add_argument("--source-commit", help="полный SHA принятого коммита из события")
    args = parser.parse_args()
    try:
        value = args.bundle or os.environ.get("HUMANIZER_ACCEPTED_BUNDLE")
        need(value, "Не указан HUMANIZER_ACCEPTED_BUNDLE или --bundle")
        verify(Path(value).absolute(), args.native_menu_python, args.manifest_sha, args.source_commit)
    except (OSError, TypeError, KeyError, ValueError, subprocess.SubprocessError,
            zipfile.BadZipFile, tarfile.TarError) as exc:
        print("Приёмка не пройдена:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
