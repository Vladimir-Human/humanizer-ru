"""Build, check and admit the *same* public package. No publishing commands.

START_MODULE_CONTRACT: M-RC-BUNDLE / R-RC-DISTRIBUTION.artifacts / R-ADMISSION-V2.attestation
PURPOSE: verify one public bundle and independently attested protected dispatch.
SCOPE: build, verify, installed smoke and admission; no writes to release services.
DEPENDS: stdlib, declared build tools, read-only gh for admission.
END_MODULE_CONTRACT
START_MODULE_MAP: build/verify (bytes); check_run/check_protected_run (CI); admit (identity).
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
VERSION = "4.6.0"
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
_NATIVE_STEPS = ("Сверить принятые байты и подготовить зависимости проверок", "Публичные проверки и паритет",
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
                        "sys.exit(any(version(n) != '4.6.0' for n in ('humanizer-ru-tools','humanizer-ru-tools-mcp')))"],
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
    statuses = [r for r in result if isinstance(r, dict) and r.get("context") == "humanizer/isolated-archive-v2"]
    need(statuses and statuses[0].get("state") == "success" and
         isinstance(statuses[0].get("creator"), dict) and statuses[0]["creator"].get("id") == int(actor),
         "Нет действующей независимой отметки для этих байтов")
    match = re.fullmatch(re.escape(f"run={run} manifest={digest} proof=") + r"([1-9][0-9]{0,19})",
                         statuses[0].get("description") or "")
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
    """Verify the two independent latest GitHub receipts. Never fall back."""
    repo = run_data["repository"]
    rid = repo["id"]
    commit = identity["commit"]
    need(type(rid) is int and rid > 0 and run_data["head_repository"]["id"] == rid
         and repo["owner"]["type"] == "User", "Нужен личный репозиторий")
    policy_hash = valid(env["ARCHIVE_POLICY_SHA256"], r"[0-9a-f]{64}", "версия политики")
    services = [int(valid(env[name], r"[1-9][0-9]*", name)) for name in
                ("ARCHIVE_ATTESTOR_ID", "ARCHIVE_SECOND_ATTESTOR_ID")]
    authors = api("commits/" + commit)
    need(authors["sha"] == commit, "Другая ревизия")
    excluded = {repo["owner"]["id"], run_data["actor"]["id"], run_data["triggering_actor"]["id"]}
    for field in ("author", "committer"):
        actor = authors[field]
        if actor is not None:
            excluded.add(actor["id"])
    need(len(set(services)) == 2 and set(services).isdisjoint(excluded),
         "Нужны две независимые службы вне авторов и владельца")
    meta = api("actions/artifacts/" + aid)
    need(meta["id"] == int(aid) and meta["expired"] is False and
         meta["workflow_run"]["id"] == int(identity["run"]) and
         meta["workflow_run"]["head_sha"] == commit, "Артефакт не привязан к запуску")
    archive_sha = valid(meta["digest"], r"sha256:[0-9a-f]{64}", "архив")[7:]
    statuses = api("commits/" + commit + "/statuses?per_page=100")
    need(isinstance(statuses, list) and all(isinstance(s, dict) for s in statuses),
         "Некорректные статусы")
    receipts = []
    # GitHub lists newest first. Never skip over a revocation or a wrong actor.
    for tag, actor in zip(("policy", "audit"), services):
        context = "humanizer/external-v2/" + tag
        row = next((s for s in statuses if str(s.get("context")).casefold() == context), None)
        need(row and row["state"] == "success" and row["context"] == context
             and type(row["creator"]["id"]) is int and row["creator"]["id"] == actor,
             "Нет действующей независимой аттестации " + tag)
        receipts.append(valid(row["description"], r"[0-9a-f]{64}:[0-9a-f]{64}", "аттестация"))
    evidence, binding = receipts[0].split(":")
    claim = ["humanizer/external-v2", rid, commit, identity["base"], int(identity["run"]),
             1, int(aid), archive_sha, manifest, policy_hash, evidence]
    need(receipts[0] == receipts[1] and binding == sha(json.dumps(
         claim, separators=(",", ":")).encode("ascii")), "Другая сборка или разные решения")
    return receipts[0], meta["digest"]


def admit(p, phase):
    e = os.environ
    repo = valid(e["GITHUB_REPOSITORY"],r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+","репозиторий")
    run, aid = (valid(e[k],r"[1-9][0-9]*",k) for k in ("ACCEPT_RUN","ACCEPT_ARTIFACT"))
    identity = ident(e["ACCEPT_SHA"],run,"1",e["ACCEPT_BASE"])
    digest = valid(e["ACCEPT_MANIFEST"],r"[0-9a-f]{64}","манифест")
    prefix = f"repos/{repo}/"
    def api(route):
        raw = subprocess.check_output(["gh","api",prefix+route],timeout=60)
        return json.loads(raw)
    def run_gate():
        public = api("actions/runs/"+run)
        check_run(public,api(f"actions/runs/{run}/attempts/1/jobs?per_page=100"),repo,identity)
        route = e.get("ARCHIVE_ROUTE", "")
        if route == "external-v2":
            return external_status(api, e, identity, digest, aid, public)
        need(route in ("", "protected") and not e.get("ARCHIVE_SECOND_ATTESTOR_ID")
             and not e.get("ARCHIVE_POLICY_SHA256"), "Неполная настройка допуска")
        proof = check_archive_status(api("commits/"+identity["commit"]+"/statuses?per_page=100"),
                                     e["ARCHIVE_ATTESTOR_ID"],run,digest)
        check_protected_run(api("actions/runs/"+proof),api(f"actions/runs/{proof}/attempts/1/jobs?per_page=100"),
                            repo,identity,digest,proof)
        return proof
    def rel_gate(local):
        rid = valid(e["ACCEPT_RELEASE"],r"[1-9][0-9]*","релиз")
        need(tag_target(api) == identity["commit"], "Тег указывает на другой SHA")
        check_release(api("releases/"+rid),rid,phase,local,api(f"releases/{rid}/assets?per_page=100"),
                      commit=identity["commit"])
    proof = run_gate()
    meta = api("actions/artifacts/"+aid)
    if e.get("ARCHIVE_ROUTE") == "external-v2":
        need(proof[1] == meta["digest"], "Подменён архив между проверкой и загрузкой")
    wr = meta["workflow_run"]
    need(meta["id"] == int(aid) and meta["name"] == f"humanizer-460-{run}-1-{identity['commit']}"
         and meta["expired"] is False and wr["id"] == int(run) and wr["head_sha"] == identity["commit"]
         and wr["head_branch"] == "main" and 0 < meta["size_in_bytes"] <= LIMIT,
         "Чужой или просроченный артефакт")
    valid(meta["digest"],r"sha256:[a-f0-9]{64}","контрольная сумма CI-артефакта")
    need(not p.exists() and not p.is_symlink(), "Нужен новый каталог назначения")
    with tempfile.TemporaryDirectory() as td:
        archive = Path(td)/"download.zip"
        staged = Path(td)/"staged"
        with archive.open("xb") as out:
            subprocess.run(["gh","api",prefix+f"actions/artifacts/{aid}/zip"],stdout=out,timeout=180,check=True)
        need(archive.stat().st_size <= LIMIT and "sha256:"+sha(archive.read_bytes()) == meta["digest"],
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
        need(run_gate() == proof, "Закрытая аттестация изменилась во время приёмки")
        need(not p.exists() and not p.is_symlink(), "Нужен новый каталог назначения")
        p.mkdir()
        try:
            for name in sorted(FILES):
                shutil.copyfile(staged/name, p/name)
            verify(p,identity,digest)
        except BaseException:
            shutil.rmtree(p, ignore_errors=True)
            raise
    evidence = ({"external_receipt": proof[0]} if e.get("ARCHIVE_ROUTE") == "external-v2"
                else {"protected_run": proof})
    print(json.dumps(dict(status="verified", phase=phase, **identity, artifact=aid,
                          repository=repo, manifest=digest, **evidence, admission="humanizer-release-v2"),sort_keys=True))


def main():
    ap = argparse.ArgumentParser(description="Собрать комплект или сверить его происхождение.")
    sub = ap.add_subparsers(dest="cmd",required=True)
    for n in ("build","installed-smoke","verify","admit","compare-local"):
        s = sub.add_parser(n)
        s.add_argument("folder", type=Path)
        if n == "installed-smoke":
            s.add_argument("--manifest-sha")
            s.add_argument("--source-commit")
        if n == "verify":
            for field in ("commit","run","attempt","base","digest"):
                s.add_argument(field)
        if n == "admit":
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
    else:
        admit(a.folder,a.phase)


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print("Проверка прервана: " + str(exc),file=sys.stderr)
        sys.exit(1)
