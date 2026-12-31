"""Build or verify the *same* public package. No publishing commands.

START_MODULE_CONTRACT: M-RC-BUNDLE / R-RC-DISTRIBUTION.artifacts / R-PUBLIC-RELEASE / R-ADMISSION-V2.attestation
PURPOSE: admit a protected main push publicly or additionally verify a private receipt.
SCOPE: build, verify, installed smoke and admission; no writes to release services.
DEPENDS: stdlib, declared build tools, read-only gh for admission.
KEYWORDS: release, immutable, Pages, public, receipt, withdrawal.
END_MODULE_CONTRACT
START_MODULE_MAP: build/verify (bytes); check_run (matrix); public_admit (public); admit (strict).
END_MODULE_MAP
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "4.7.0"
TAG = "v" + VERSION
SKILL = "humanizer-ru-skill.zip"
DIRECTORY = "humanizer-ru-directory.zip"
PAGES = "artifact.tar"
WHEELS = {f"{name}-{VERSION}-py3-none-any.whl": name.replace("_", "-")
          for name in ("humanizer_ru_tools", "humanizer_ru_tools_mcp")}
EXT = tuple(f"humanizer-ru-extension-{b}.zip" for b in ("chrome", "firefox"))
ASSETS = {SKILL, DIRECTORY, PAGES, *WHEELS, *EXT}
FILES = ASSETS | {"manifest.json"}
RUNNER_LABELS = {"freeze": "ubuntu-24.04", "linux-3.12": "ubuntu-24.04", "windows-3.12": "windows-latest",
                 "skill-3.8": "ubuntu-22.04", "skill-3.14": "ubuntu-24.04"}
JOBS = set(RUNNER_LABELS)
_NATIVE_STEPS = ("Сверить принятые байты и подготовить зависимости проверок",
                 "Подготовить локальные зависимости и Chromium для этого раннера",
                 "Публичные проверки и паритет",
                 "Установка принятых wheel и проверка интеграций")
_SKILL_STEP = ("Автономный навык без зависимостей в пустой папке",)
REQUIRED_STEPS = {"freeze": ("Собрать комплект один раз",), "windows-3.12": _NATIVE_STEPS,
                  "linux-3.12": (*_NATIVE_STEPS, "Подготовить отдельную среду для настоящего меню Chromium"),
                  "skill-3.8": _SKILL_STEP, "skill-3.14": _SKILL_STEP}
MIB = 1024 * 1024
LIMIT = 128 * MIB
MEMBER = 32 * MIB


def need(condition, message):
    if not condition:
        raise ValueError(message)


def valid(value, pattern, label):
    need(isinstance(value, str) and re.fullmatch(pattern, value), "Некорректное поле: " + label)
    return value


def sha(data):
    return hashlib.sha256(data).hexdigest()


def ident(commit, run, attempt, base):
    for name in (commit, base):
        valid(name, r"[0-9a-f]{40}", "git SHA")
        need(name != "0" * 40, "Нулевой git SHA")
    need(commit != base, "База сравнения совпадает с кандидатом")
    valid(run, r"[1-9][0-9]*", "run")
    valid(attempt, r"[1-9][0-9]*", "attempt")
    return dict(commit=commit, base=base, run=run, attempt=attempt)


def canonical(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def safe(name):
    parts = name.split("/")
    need(len(name.encode("utf8")) <= 255 and all(
        p and p not in {".", ".."} and not p.endswith((" ", ".")) and
        not re.search(r'[\x00-\x1f\x7f<>:"\\|?*]', p) and
        not re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", p, re.I)
        for p in parts), "Недопустимое имя в комплекте")
    return name


def records(entries):
    out, folded, total = {}, set(), 0
    for name, size, reader in entries:
        safe(name)
        total += size
        need(name.casefold() not in folded and len(out) < 10000 and
             0 <= size <= MEMBER and total <= LIMIT, "Повтор имени или превышение лимита")
        raw = reader()
        need(len(raw) == size, "Неполная запись")
        out[name] = {"bytes": size, "sha256": sha(raw)}
        folded.add(name.casefold())
    need(out, "Пустой комплект")
    for name in folded:
        parts = name.split("/")
        need(not any("/".join(parts[:i]) in folded for i in range(1, len(parts))), "Файл вместо папки")
    return out


def zip_entries(z):
    for entry in z.infolist():
        mode = stat.S_IFMT(entry.external_attr >> 16)
        need(mode in (0, stat.S_IFREG) and not entry.is_dir() and not entry.flag_bits & 1
             and entry.orig_filename == entry.filename, "Недопустимый элемент ZIP")
        yield entry.filename, entry.file_size, lambda i=entry: z.read(i)


def inspect_asset(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= LIMIT, "Неверный файл")
    name = path.name
    if name == PAGES:
        with tarfile.open(path, "r:") as t:
            def entries():
                for item in t:
                    need(item.isreg() and not item.sparse and not item.pax_headers.get("linkpath"),
                         "В сайте обнаружена ссылка или специальный файл")
                    yield item.name, item.size, lambda i=item: t.extractfile(i).read()
            members = records(entries())
            need("index.html" in members, "В сайте нет index.html")
    else:
        with zipfile.ZipFile(path) as z:
            members = records(zip_entries(z))
            if name in EXT:
                m = json.loads(z.read("manifest.json"))
                need(m.get("version") == VERSION and m.get("manifest_version") == 3, "Чужая версия расширения")
            if name in WHEELS:
                keys = [k for k in members if k.endswith(".dist-info/METADATA")]
                need(len(keys) == 1, "Неверный набор метаданных wheel")
                m = BytesParser().parsebytes(z.read(keys[0]))
                need(m.get_all("Version") == [VERSION] and m.get_all("Name") == [WHEELS[name]],
                     "Чужое имя или версия внутри wheel")
    return {"version": VERSION, "bytes": path.stat().st_size, "sha256": sha(path.read_bytes()), "members": members}


def tree_records(p):
    files = sorted(p.rglob("*"))
    need(p.is_dir() and not any(q.is_symlink() or q.resolve() != q.absolute() for q in files),
         "Небезопасное дерево")
    return records((q.relative_to(p).as_posix(), q.stat().st_size, q.read_bytes)
                   for q in files if q.is_file())


def manifest(p, identity):
    return {"schema": 1, "version": VERSION, **identity,
            "assets": {n: inspect_asset(p/n) for n in sorted(ASSETS)}}


def verify(p, identity, digest):
    valid(digest, r"[0-9a-f]{64}", "SHA-256 манифеста")
    need(p.is_dir() and {q.name for q in p.iterdir()} == FILES, "Состав комплекта изменён")
    m = p/"manifest.json"
    need(m.is_file() and not m.is_symlink() and m.stat().st_size <= 4*MIB, "Неверный манифест")
    data = m.read_bytes()
    need(sha(data) == digest, "Контрольная сумма манифеста не совпадает")
    need(canonical(manifest(p, identity)) == data, "Манифест не описывает эти файлы или эту ревизию")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def stage(script, *args):
    subprocess.run([sys.executable, "-B", str(ROOT/"scripts"/script), *map(str, args)],
                   cwd=ROOT, check=True)


def build(p):
    identity = ident(*(os.environ[k] for k in ("GITHUB_SHA","GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT","BASE")))
    commit = identity["commit"]
    need(git("rev-parse","HEAD").decode().strip() == commit, "Не та ревизия")
    need(not git("status","--porcelain=v1","--untracked-files=all"), "Дерево не чистое")
    subprocess.run(["git","merge-base","--is-ancestor",identity["base"],commit], cwd=ROOT, check=True)
    p = p.resolve()
    need(p != ROOT and ROOT not in p.parents, "Комплект следует собирать вне репозитория")
    p.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        stage("build_zip.py", p/SKILL)
        stage("build_directory.py", work/"catalog")
        inventory = tree_records(work/"catalog")
        with zipfile.ZipFile(p/DIRECTORY, "x", compression=zipfile.ZIP_DEFLATED) as z:
            for name in sorted(inventory):
                entry = zipfile.ZipInfo(name, date_time=(2026,1,1,0,0,0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                z.writestr(entry, (work/"catalog"/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
        stage("build_extension.py", "--out", work/"extension")
        for name in EXT:
            shutil.copyfile(work/name, p/name)
        subprocess.run([sys.executable,"-m","pip","wheel","--no-index","--no-deps","--no-build-isolation",
                        "--wheel-dir",str(p),".","./mcp"],cwd=ROOT,check=True)
        with tarfile.open(p/PAGES, "x:", format=tarfile.PAX_FORMAT) as tar:
            for row in git("ls-tree","-rz",commit,"--","site/").split(b"\0"):
                if not row:
                    continue
                header, rawpath = row.split(b"\t", 1)
                mode, kind, oid = header.split()
                need(kind == b"blob" and mode in (b"100644", b"100755"), "Неподходящий тип объекта сайта")
                path = rawpath.decode("utf8")
                need(path.startswith("site/"), "Путь за пределами сайта")
                name = safe(path[5:])
                data = git("cat-file", "blob", oid.decode())
                it = tarfile.TarInfo(name)
                it.size, it.mode, it.mtime = len(data), 0o644, 0
                tar.addfile(it, BytesIO(data))
    need({q.name for q in p.iterdir()} == ASSETS, "Сборщик оставил неожиданный набор файлов")
    (p/"manifest.json").write_bytes(canonical(manifest(p, identity)))


def compare(p, skill, directory):
    need(sha(skill.read_bytes()) == sha((p/SKILL).read_bytes()), "Автономный ZIP отличается")
    need(tree_records(directory) == inspect_asset(p/DIRECTORY)["members"], "Каталог отличается")


def prepare_smoke_wheels(gate, p, dest, manifest_sha, source_commit):
    need((manifest_sha is None) == (source_commit is None), "Укажите SHA манифеста и коммита вместе")
    if os.environ.get("HUMANIZER_REQUIRE_INTEGRATIONS") == "1":
        need(manifest_sha is not None, "Обязательная проверка требует внешний SHA манифеста и коммита")
    if manifest_sha is not None:
        valid(manifest_sha, r"[0-9a-f]{64}", "SHA-256 манифеста")
        gate.check_checkout_commit(source_commit)
        expected_commit = source_commit
    else:
        print("Локальная проверка: внешний SHA манифеста и коммита не подтверждён.", file=sys.stderr)
        expected_commit = gate.check_checkout_commit() if (ROOT / ".git").exists() else None
    version, copies = gate.snapshot(p, dest, manifest_sha, expected_commit)
    need(version == VERSION, "Не та версия принятого комплекта")
    wheels = [dest / n for n in WHEELS]
    need(set(wheels) == set(copies), "Не тот состав принятых wheel")
    for wheel, dist in zip(wheels, WHEELS.values()):
        gate.inspect_wheel(wheel, dist.replace("-", "_"), VERSION)
    return wheels


def installed(p, manifest_sha=None, source_commit=None):
    # Read trusted sibling source, not user site-packages or the current working directory.
    import importlib.util
    spec = importlib.util.spec_from_file_location("hr_acceptance_tools", ROOT / "scripts/check_integrations.py")
    need(spec is not None and spec.loader is not None, "Нет локального валидатора wheel")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    with tempfile.TemporaryDirectory() as td:
        t = Path(td).resolve()
        wheels = prepare_smoke_wheels(gate, p, t/"accepted", manifest_sha, source_commit)
        deps = gate.wheelhouse()
        venv.EnvBuilder(with_pip=True).create(t/"venv")
        binpath = t/"venv"/("Scripts" if os.name == "nt" else "bin")
        python = binpath/("python.exe" if os.name == "nt" else "python")
        subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "install", "--no-index",
                        "--only-binary=:all:", "--no-cache-dir", "--find-links", deps.as_uri(),
                        *map(str, wheels)], cwd=t, check=True)
        subprocess.run([str(python),"-I","-m","pip","check"],cwd=t,check=True)
        subprocess.run([str(binpath/("humanizer-ru-tools.exe" if os.name == "nt" else "humanizer-ru-tools")),"--help"],
                       cwd=t,check=True)
        subprocess.run([str(python),"-I","-c",
                        "from importlib.metadata import version; import sys; "
                        f"sys.exit(any(version(n) != {VERSION!r} for n in ('humanizer-ru-tools','humanizer-ru-tools-mcp')))"],
                       cwd=t,check=True)

def check_run(run, jobs, repo, identity):
    need(run.get("id") == int(identity["run"]) and run.get("run_attempt") == 1 and identity["attempt"] == "1"
         and run.get("event") == "push" and run.get("head_branch") == "main"
         and run.get("path") == ".github/workflows/ci.yml" and run.get("head_sha") == identity["commit"]
         and run.get("status") == "completed" and run.get("conclusion") == "success"
         and run["repository"]["full_name"] == repo and run["head_repository"]["full_name"] == repo,
         "Требуется завершённый успешный запуск CI по указанному push в main")
    listed = jobs["jobs"]
    private = [j for j in listed if j.get("name") == "protected-archive"]
    need(jobs.get("total_count") == len(listed) and len(private) == 1 and
         private[0].get("run_id") == run["id"] and private[0].get("status") == "completed" and
         private[0].get("conclusion") == "skipped", "Закрытые данные не должны обрабатываться в push CI")
    rows = [j for j in listed if j.get("name") != "protected-archive"]
    need(len(rows) == len(JOBS) and {r["name"] for r in rows} == JOBS
         and all(r.get("run_id") == run["id"] and r.get("status") == "completed" and
                 r.get("conclusion") == "success" for r in rows), "Матрица неполна или не прошла")
    for row in rows:
        name = row["name"]
        labels, steps = row.get("labels"), row.get("steps")
        need(isinstance(labels, list) and RUNNER_LABELS[name] in labels, "Не тот раннер: " + name)
        need(isinstance(steps, list), "Нет результатов шагов: " + name)
        for required in REQUIRED_STEPS[name]:
            found = [s for s in steps if isinstance(s, dict) and s.get("name") == required]
            need(len(found) == 1 and found[0].get("status") == "completed" and
                 found[0].get("conclusion") == "success", "Обязательный шаг не пройден: " + required)


def check_archive_status(result, actor, run, digest):
    valid(actor, r"[1-9][0-9]*", "ID службы закрытой сверки")
    need(isinstance(result, list), "Неверный ответ статусов коммита")
    context = "humanizer/isolated-archive-v2"
    row = next((r for r in result if isinstance(r, dict) and
                str(r.get("context")).casefold() == context), None)
    need(row and row.get("context") == context and row.get("state") == "success" and
         isinstance(row.get("creator"), dict) and row["creator"].get("id") == int(actor),
         "Нет действующей независимой отметки для этих байтов")
    match = re.fullmatch(re.escape(f"run={run} manifest={digest} proof=") + r"([1-9][0-9]{0,19})",
                         row.get("description") or "")
    need(match is not None, "Нет ссылки на закрытый CI этих байтов")
    return match.group(1)


def check_protected_run(run, jobs, repo, identity, digest, proof):
    expected = f"protected {identity['run']} {identity['base']} {digest}"
    need(run.get("id") == int(proof) and proof != identity["run"] and run.get("run_attempt") == 1 and
         run.get("path") == ".github/workflows/ci.yml" and run.get("event") == "workflow_dispatch" and
         run.get("head_branch") == "main" and run.get("head_sha") == identity["commit"] and
         run.get("repository", {}).get("full_name") == repo and run.get("head_repository", {}).get("full_name") == repo and
         run.get("display_title") == expected and run.get("status") == "completed" and
         run.get("conclusion") == "success", "Нет успешной закрытой проверки той же сборки")
    listed = jobs["jobs"]
    gated = [j for j in listed if isinstance(j, dict) and j.get("name") == "protected-archive"]
    others = [j for j in listed if not isinstance(j, dict) or j.get("name") != "protected-archive"]
    need(jobs.get("total_count") == len(listed) and len(gated) == 1 and
         all(isinstance(j, dict) and j.get("run_id") == run["id"] and j.get("status") == "completed" and
             j.get("conclusion") == "skipped" for j in others),
         "Нет единственного задания закрытой приёмки")
    row = gated[0]
    need(row.get("run_id") == run["id"] and row.get("status") == "completed" and
         row.get("conclusion") == "success" and row.get("runner_group_name") == "humanizer-protected" and
         "humanizer-offline" in (row.get("labels") or []), "Неверное задание или группа раннеров")
    steps = row.get("steps") or []
    for name in ("Verify sealed input", "Protected parity", "Protected baseline and properties",
                 "Protected offline unit modules", "Protected V2 admission"):
        match = [s for s in steps if s.get("name") == name]
        need(len(match) == 1 and match[0].get("status") == "completed" and
             match[0].get("conclusion") == "success", "Закрытая проверка не пройдена: " + name)


def tag_target(api):
    o = api("git/ref/tags/" + TAG)["object"]
    for _ in range(4):
        valid(o["sha"],r"[a-f0-9]{40}","git ref")
        if o["type"] == "commit":
            return o["sha"]
        need(o["type"] == "tag", "Тег не указывает на коммит")
        o = api("git/tags/" + o["sha"])["object"]
    raise ValueError("Слишком длинная цепочка тегов")


def check_release(rel, release_id, phase, local, assets, *, commit=None):
    need(rel.get("id") == int(release_id) and rel.get("tag_name") == TAG and
         rel.get("draft") is (phase == "draft") and rel.get("prerelease") is False,
         "Не тот выпуск, тег или стадия")
    target = rel.get("target_commitish")
    if commit is not None:
        need(isinstance(target, str) and (
            target == "main" or (re.fullmatch(r"[0-9a-fA-F]{40}", target) is not None and target.lower() == commit)
        ), "Релиз привязан к неверной ветке или SHA")
    if phase == "published":
        need(rel.get("immutable") is True, "Для развёртывания нужен неизменяемый опубликованный релиз")
    need(len(assets) == len(FILES) and {a["name"] for a in assets} == FILES, "Состав вложений релиза изменился")
    for a in assets:
        p = local/a["name"]
        need(a.get("state") == "uploaded" and a.get("size") == p.stat().st_size and
             a.get("digest") == "sha256:" + sha(p.read_bytes()), "Вложение не совпадает: " + p.name)


def external_status(api, env, identity, manifest, aid, run_data):
    """Verify the current owner-issued receipt from the offline evaluator."""
    repo = run_data["repository"]
    rid = repo["id"]
    commit = identity["commit"]
    need(type(rid) is int and rid > 0 and run_data["head_repository"]["id"] == rid
         and repo["owner"]["type"] == "User", "Нужен личный репозиторий")
    policy_hash = valid(env["ARCHIVE_POLICY_SHA256"], r"[0-9a-f]{64}", "версия политики")
    actor = repo["owner"]["id"]
    need(type(actor) is int and actor > 0, "Неизвестный владелец")
    meta = api("actions/artifacts/" + aid)
    need(meta["id"] == int(aid) and meta["expired"] is False and
         meta["workflow_run"]["id"] == int(identity["run"]) and
         meta["workflow_run"]["head_sha"] == commit, "Артефакт не привязан к запуску")
    archive_sha = valid(meta["digest"], r"sha256:[0-9a-f]{64}", "архив")[7:]
    statuses = api("commits/" + commit + "/statuses?per_page=100")
    need(isinstance(statuses, list) and all(isinstance(s, dict) for s in statuses),
         "Некорректные статусы")
    # The latest owner status is the publication channel for an existing
    # machine verdict. Only the trusted operator may forward a successful evaluation.
    context = "humanizer/external-v2"
    row = next((s for s in statuses if str(s.get("context")).casefold() == context), None)
    need(row and row["state"] == "success" and row["context"] == context
         and type(row["creator"]["id"]) is int and row["creator"]["id"] == actor,
         "Нет действующего результата закрытой проверки")
    receipt = valid(row["description"], r"[0-9a-f]{64}:[0-9a-f]{64}", "аттестация")
    evidence, binding = receipt.split(":")
    claim = ["humanizer/external-v2", rid, commit, identity["base"], int(identity["run"]),
             1, int(aid), archive_sha, manifest, policy_hash, evidence]
    need(binding == sha(json.dumps(
         claim, separators=(",", ":")).encode("ascii")), "Другая сборка или разные решения")
    return receipt, meta["digest"]


def api(repo, route):
    raw = subprocess.check_output(["gh", "api", f"repos/{repo}/{route}"], timeout=60)
    return json.loads(raw)


def download(repo, aid, dest):
    with dest.open("xb") as out:
        subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{aid}/zip"],
                       stdout=out, timeout=180, check=True)


def _single(result, field):
    rows = result[field]
    need(isinstance(rows, list) and result["total_count"] == len(rows) == 1,
         "Ожидается одна запись: " + field)
    return rows[0]


# START_BLOCK_PUBLIC_RELEASE
# START_CONTRACT: _public_inputs
# PURPOSE: Derive the release pins from the protected branch and public Actions metadata.
# INPUTS: repository, checkout revision and release phase. No archive or mutable local build.
# OUTPUTS: snapshot compared again after checking the actual downloaded bytes.
# SIDE_EFFECTS: read-only GitHub API requests.
# END_CONTRACT: _public_inputs
def _public_inputs(repo, commit, phase):
    def get(route):
        return api(repo, route)

    branch = get("branches/main")
    need(branch["protected"] is True and branch["commit"]["sha"] == commit,
         "Нужна текущая защищённая main")
    activity = [x for x in get("activity?ref=refs/heads/main&per_page=100")
                if x["ref"] == "refs/heads/main" and x["after"] == commit]
    need(len(activity) == 1 and activity[0]["activity_type"] in ("pr_merge", "push"),
         "Не удалось однозначно установить базу push")
    # Optional evaluation is not a license to ignore a rejection or withdrawal.
    statuses = get(f"commits/{commit}/statuses?per_page=100")
    need(isinstance(statuses, list) and len(statuses) < 100, "Неполный список статусов")
    for context in ("humanizer/isolated-archive-v2", "humanizer/external-v2"):
        current = next((s for s in statuses if s["context"].casefold() == context), None)
        need(current is None or current["state"] == "success", "Проверка не завершена или отозвана: " + context)

    runs = get(f"actions/workflows/ci.yml/runs?event=push&branch=main&head_sha={commit}&per_page=100")
    run = _single(runs, "workflow_runs")
    run_id = valid(str(run["id"]), r"[1-9][0-9]*", "run")
    rid = run["repository"]["id"]
    need(type(rid) is int and rid > 0 and run["head_repository"]["id"] == rid, "Другой репозиторий")
    data = get(f"actions/runs/{run_id}/artifacts?per_page=100")
    asset = _single(data, "artifacts")
    # freeze includes the digest in the immutable Actions name, outside the zip.
    prefix = f"humanizer-{run_id}-1-{commit}-"
    need(asset["name"].startswith(prefix), "Не тот комплект freeze")
    result = {"GITHUB_REPOSITORY": repo, "ACCEPT_RUN": run_id, "ACCEPT_SHA": commit,
              "ACCEPT_BASE": activity[0]["before"], "ACCEPT_ARTIFACT": str(asset["id"]),
              "ACCEPT_MANIFEST": asset["name"][len(prefix):],
              "repository_id": rid, "artifact_digest": asset["digest"]}
    if phase == "draft":
        drafts = [r for r in get("releases?per_page=100") if r["tag_name"] == TAG and r["draft"] is True]
        need(len(drafts) == 1, "Нужен единственный черновик с тегом " + TAG)
        result["ACCEPT_RELEASE"] = str(drafts[0]["id"])
    elif phase == "published":
        latest = get("releases/latest")
        need(latest["tag_name"] == TAG, "Опубликована другая версия")
        result["ACCEPT_RELEASE"] = str(latest["id"])
    return result


def public_admit(p, phase):
    need(phase in ("candidate", "draft", "published"), "Неизвестная стадия")
    repo = valid(os.environ.get("GITHUB_REPOSITORY", "Vladimir-Human/humanizer-ru"),
                 r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", "репозиторий")
    commit = os.environ.get("GITHUB_SHA") or git("rev-parse", "HEAD").decode().strip()
    valid(commit, r"[0-9a-f]{40}", "git SHA")
    return _admit(p, phase, _public_inputs(repo, commit, phase), public_only=True)
# END_BLOCK_PUBLIC_RELEASE


def admit(p, phase):
    return _admit(p, phase, os.environ, public_only=False)


def _admit(p, phase, e, *, public_only):
    repo = valid(e["GITHUB_REPOSITORY"],r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+","репозиторий")
    run, aid = (valid(e[k],r"[1-9][0-9]*",k) for k in ("ACCEPT_RUN","ACCEPT_ARTIFACT"))
    identity = ident(e["ACCEPT_SHA"],run,"1",e["ACCEPT_BASE"])
    digest = valid(e["ACCEPT_MANIFEST"],r"[0-9a-f]{64}","манифест")
    def get(route):
        return api(repo, route)

    def run_gate():
        public = get("actions/runs/" + run)
        check_run(public, get(f"actions/runs/{run}/attempts/1/jobs?per_page=100"), repo, identity)
        if public_only:
            need(public["repository"]["id"] == public["head_repository"]["id"] == e["repository_id"],
                 "Запуск из другого репозитория")
            return None
        route = e.get("ARCHIVE_ROUTE", "")
        if route == "external-v2":
            return external_status(get, e, identity, digest, aid, public)
        need(route in ("", "protected")
             and not e.get("ARCHIVE_POLICY_SHA256"), "Неполная настройка допуска")
        proof = check_archive_status(get("commits/"+identity["commit"]+"/statuses?per_page=100"),
                                     e["ARCHIVE_ATTESTOR_ID"],run,digest)
        check_protected_run(get("actions/runs/"+proof),get(f"actions/runs/{proof}/attempts/1/jobs?per_page=100"),
                            repo,identity,digest,proof)
        return proof
    def rel_gate(local):
        rid = valid(e["ACCEPT_RELEASE"],r"[1-9][0-9]*","релиз")
        need(tag_target(get) == identity["commit"], "Тег указывает на другой SHA")
        check_release(get("releases/"+rid),rid,phase,local,get(f"releases/{rid}/assets?per_page=100"),
                      commit=identity["commit"])
    proof = run_gate()
    meta = get("actions/artifacts/" + aid)
    wr = meta["workflow_run"]
    if public_only:
        need(wr["repository_id"] == wr["head_repository_id"] == e["repository_id"]
             and meta["digest"] == e["artifact_digest"], "Не совпали репозиторий и артефакт")
    elif e.get("ARCHIVE_ROUTE") == "external-v2":
        need(proof[1] == meta["digest"], "Подменён архив между проверкой и загрузкой")
    need(meta["id"] == int(aid) and meta["name"] == f"humanizer-{run}-1-{identity['commit']}-{digest}"
         and meta["expired"] is False and wr["id"] == int(run) and wr["head_sha"] == identity["commit"]
         and wr["head_branch"] == "main" and 0 < meta["size_in_bytes"] <= LIMIT,
         "Чужой или просроченный артефакт")
    valid(meta["digest"],r"sha256:[a-f0-9]{64}","контрольная сумма CI-артефакта")
    need(not p.exists() and not p.is_symlink(), "Нужен новый каталог назначения")
    with tempfile.TemporaryDirectory() as td:
        archive = Path(td)/"download.zip"
        staged = Path(td)/"staged"
        download(repo, aid, archive)
        need(archive.stat().st_size == meta["size_in_bytes"] and "sha256:"+sha(archive.read_bytes()) == meta["digest"],
             "Байты загрузки не совпадают с дайджестом GitHub")
        with zipfile.ZipFile(archive) as z:
            listed = z.namelist()
            need(len(listed) == len(FILES) and set(listed) == FILES and
                 sum(i.file_size for i in z.infolist()) <= LIMIT, "Изменены файлы контейнера")
            staged.mkdir()
            for name, size, reader in zip_entries(z):
                need(0 <= size <= LIMIT, "Превышен лимит файла")
                (staged/name).write_bytes(reader())
        verify(staged,identity,digest)
        if phase != "candidate":
            rel_gate(staged)
        need(run_gate() == proof, "Аттестация изменилась во время приёмки")
        if public_only:
            need(_public_inputs(repo, identity["commit"], phase) == e, "Выпуск изменился во время проверки")
        need(not p.exists() and not p.is_symlink(), "Нужен новый каталог назначения")
        p.mkdir()
        try:
            for name in sorted(FILES):
                shutil.copyfile(staged/name, p/name)
            verify(p,identity,digest)
        except BaseException:
            shutil.rmtree(p, ignore_errors=True)
            raise
    if public_only:
        evidence = {"archive": "not-evaluated", "admission": "humanizer-public-v1"}
        if phase != "candidate":
            evidence["release"] = e["ACCEPT_RELEASE"]
    else:
        evidence = ({"external_receipt": proof[0]} if e.get("ARCHIVE_ROUTE") == "external-v2"
                    else {"protected_run": proof})
        evidence["admission"] = "humanizer-release-v2"
    result = dict(status="verified", phase=phase, **identity, artifact=aid,
                  repository=repo, manifest=digest, **evidence)
    print(json.dumps(result, sort_keys=True))
    return result


def main():
    ap = argparse.ArgumentParser(description="Собрать комплект или сверить его происхождение.")
    sub = ap.add_subparsers(dest="cmd",required=True)
    for n in ("build","installed-smoke","verify","admit","public","compare-local"):
        s = sub.add_parser(n)
        s.add_argument("folder", type=Path)
        if n == "installed-smoke":
            s.add_argument("--manifest-sha")
            s.add_argument("--source-commit")
        if n == "verify":
            for field in ("commit","run","attempt","base","digest"):
                s.add_argument(field)
        if n in ("admit", "public"):
            s.add_argument("phase",choices=("candidate","draft","published"))
        if n == "compare-local":
            s.add_argument("skill",type=Path)
            s.add_argument("directory",type=Path)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.folder)
    elif a.cmd == "installed-smoke":
        installed(a.folder, a.manifest_sha, a.source_commit)
    elif a.cmd == "compare-local":
        compare(a.folder,a.skill,a.directory)
    elif a.cmd == "verify":
        verify(a.folder,ident(a.commit,a.run,a.attempt,a.base),a.digest)
    elif a.cmd == "public":
        public_admit(a.folder, a.phase)
    else:
        admit(a.folder,a.phase)


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print("Проверка прервана: " + str(exc),file=sys.stderr)
        sys.exit(1)
