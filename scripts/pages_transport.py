"""Stage and recheck the Pages transport; never publish or run bundled code.

START_MODULE_CONTRACT: M-PAGES-TRANSPORT / R-PUBLIC-RELEASE.pages
PURPOSE: transport only the files of the same immutable public release after approval.
SCOPE: protected main dispatch, no build, deployment or closed-quality assertion.
DEPENDS: M-RC-BUNDLE, stdlib, read-only GitHub API.
END_MODULE_CONTRACT
START_MODULE_MAP: run (public admission); stage (tree); check_upload/check_tar (transport).
END_MODULE_MAP
"""
import importlib.util
import json
import os
import sys
import tarfile
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath

spec = importlib.util.spec_from_file_location(
    "release_bundle", Path(__file__).resolve().with_name("release_bundle.py"))
stock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stock)


def stage(source, tree, expected):
    """Copy only the admitted regular files into a new upload directory."""
    tree.mkdir()
    with tarfile.open(source, "r:") as tar:
        for item in tar:
            name = stock.safe(item.name)
            stock.need(item.type == tarfile.REGTYPE and not item.linkname and name in expected
                       and item.size == expected[name]["bytes"], "Неожиданный элемент сайта")
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(tar.extractfile(item).read())
    stock.need(stock.tree_records(tree) == expected, "Файлы перед загрузкой отличаются от релиза")


def check_tar(raw, expected):
    """The Pages action adds ./ and parent directories. No other entries may change."""
    files = expected.copy()
    dirs = {"./" + str(p) if p.name else "." for name in files for p in PurePosixPath(name).parents}
    with tarfile.open(fileobj=BytesIO(raw), mode="r:") as tar:
        for item in tar:
            name = item.name
            stock.need(not item.linkname and not item.pax_headers, "Ссылка или расширение tar")
            if item.isdir():
                stock.need(name in dirs and not item.size, "Неожиданный каталог Pages")
                dirs.remove(name)
            else:
                stock.need(item.type == tarfile.REGTYPE and name.startswith("./") and name[2:] in files,
                           "Неожиданный или повторный файл Pages")
                record = files.pop(name[2:])
                stock.need(item.size == record["bytes"]
                           and stock.sha(tar.extractfile(item).read()) == record["sha256"],
                           "Содержимое файла Pages отличается от релиза")
        tail = raw[tar.offset:]
        stock.need(not dirs and not files and len(raw) % 512 == 0 and len(tail) >= 1024 and not any(tail),
                   "Неполный сайт или лишние данные в tar")


def check_upload(env, release, path, expected):
    repo = release["repository"]
    aid = stock.valid(env["PAGES_ARTIFACT"], r"[1-9][0-9]*", "ID артефакта Pages")
    meta = stock.api(repo, "actions/artifacts/" + aid)
    run = meta["workflow_run"]
    stock.need(meta["id"] == int(aid) and meta["name"] == env["PAGES_NAME"] and meta["expired"] is False
               and run["id"] == int(env["GITHUB_RUN_ID"]) and run["head_branch"] == "main"
               and run["repository_id"] == run["head_repository_id"] == int(env["GITHUB_REPOSITORY_ID"])
               and run["head_sha"] == release["commit"] and 0 < meta["size_in_bytes"] <= stock.LIMIT,
               "Не тот артефакт Pages или запуск")
    stock.download(repo, aid, path)
    stock.need(path.stat().st_size == meta["size_in_bytes"]
               and "sha256:" + stock.sha(path.read_bytes()) == meta["digest"],
               "ZIP Pages изменён")
    with zipfile.ZipFile(path) as z:
        stock.need(z.namelist() == [stock.PAGES] and z.infolist()[0].compress_type == zipfile.ZIP_DEFLATED,
                   "Неверный контейнер Pages")
        _, size, read = next(stock.zip_entries(z))
        stock.need(0 < size <= stock.LIMIT, "Неверный размер сайта")
        raw = read()
        stock.need(len(raw) == size, "Неполный tar Pages")
        check_tar(raw, expected)


# START_CONTRACT: run
# PURPOSE: bind both jobs to one published public receipt across environment approval.
# INPUTS: fixed workflow stage and runner environment, no dispatch parameters.
# OUTPUTS: receipt before upload; a deployable artifact name only after the second check.
# SIDE_EFFECTS: read-only admission, fresh temporary files, step outputs.
# END_CONTRACT: run
def run(mode, env):
    stock.need(mode in ("admit", "recheck") and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
               and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true",
               "Нужен ручной запуск из защищённой main")
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td) / "bundle"
        release = stock.public_admit(folder, "published")
        receipt = stock.sha(stock.canonical(release))
        manifest = (folder / "manifest.json").read_bytes()
        stock.need(stock.sha(manifest) == release["manifest"], "Манифест изменён")
        expected = json.loads(manifest)["assets"][stock.PAGES]["members"]
        if mode == "admit":
            stage(folder / stock.PAGES, Path(env["RUNNER_TEMP"]) / "pages-tree", expected)
            output = "receipt=" + receipt
        else:
            stock.need(receipt == env["PAGES_RECEIPT"], "После одобрения изменился выпуск")
            check_upload(env, release, Path(td) / "pages.zip", expected)
            output = "name=" + env["PAGES_NAME"]
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf8") as out:
        print(output, file=out)


if __name__ == "__main__":
    stock.need(sys.flags.isolated and len(sys.argv) == 2, "Нужен изолированный запуск admit или recheck")
    run(sys.argv[1], os.environ)
