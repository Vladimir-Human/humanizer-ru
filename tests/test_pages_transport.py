"""Offline contract for the manual, public-only Pages handoff."""
# START_MODULE_CONTRACT
# PURPOSE: Check dispatch, staging and re-admission against synthetic transport bytes.
# SCOPE: Local fixtures only; no GitHub requests, credentials or deployments.
# DEPENDS: M-PAGES-TRANSPORT, unittest.
# LINKS: M-PAGES-TRANSPORT; R-PUBLIC-RELEASE.pages.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# PagesWorkflow: manual jobs and approval boundary. PagesTransport: byte-level handoff.
# END_MODULE_MAP
import importlib.util
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class PagesWorkflow(unittest.TestCase):
    def test_manual_protected_recheck_before_deploy(self):
        workflow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf8")
        self.assertEqual(workflow.split("\non:\n")[1].split("\npermissions:")[0].strip(), "workflow_dispatch:")
        admit, deploy = workflow.split("\n  deploy:\n")
        for job in (admit, deploy):
            self.assertIn("if: github.ref == 'refs/heads/main' && github.ref_protected", job)
            self.assertIn("ref: ${{ github.sha }}", job)
            self.assertIn("persist-credentials: false", job)
            self.assertIn("sparse-checkout-cone-mode: false", job)
            paths = [line.strip() for line in job.splitlines() if line.startswith("            ")]
            self.assertEqual(paths, ["/scripts/release_bundle.py", "/scripts/pages_transport.py"])
            self.assertNotIn("continue-on-error", job)
            self.assertNotIn("always(", job)
        self.assertNotIn(": write", admit)
        self.assertIn("python3 -I -B scripts/pages_transport.py admit", admit)
        self.assertIn("actions/upload-pages-artifact@7b1f4a764d45c48632c6b24a0339c27f5614fb0b", admit)
        self.assertIn("steps.upload.outputs.artifact_id", admit)
        self.assertIn("needs: admit", deploy)
        self.assertIn("environment:\n      name: github-pages", deploy)
        self.assertIn("needs.admit.outputs.receipt", deploy)
        self.assertIn("needs.admit.outputs.artifact", deploy)
        self.assertLess(deploy.index("python3 -I -B scripts/pages_transport.py recheck"),
                        deploy.index("actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346"))
        self.assertIn("artifact_name: ${{ steps.recheck.outputs.name }}", deploy)


def tar_bytes(files, transport=False):
    data = io.BytesIO()
    fmt = tarfile.GNU_FORMAT if transport else tarfile.PAX_FORMAT
    with tarfile.open(fileobj=data, mode="w", format=fmt) as tar:
        if transport:
            for name in (".", "./check"):
                info = tarfile.TarInfo(name)
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
        for name, content in files:
            info = tarfile.TarInfo(("./" if transport else "") + name)
            if content is None:
                info.type, info.linkname = tarfile.SYMTYPE, "index.html"
                tar.addfile(info)
            else:
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    return data.getvalue()


class PagesTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("pages", ROOT / "scripts/pages_transport.py")
        cls.pages = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.pages)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = [("index.html", b"public"), ("check/raw.bin", b"\x00\xff")]
        self.source = self.root / "artifact.tar"
        self.source.write_bytes(tar_bytes(self.files))
        stock = self.pages.stock
        self.manifest = stock.canonical({"assets": {"artifact.tar": stock.inspect_asset(self.source)}})
        self.release = dict(repository="org/site", commit="a" * 40, base="b" * 40, run="12",
                            artifact="13", release="14", manifest=stock.sha(self.manifest))
        self.env = dict(GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                        GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REPOSITORY_ID="21", GITHUB_RUN_ID="22",
                        GITHUB_OUTPUT=str(self.root / "admit"), RUNNER_TEMP=str(self.root),
                        PAGES_NAME="accepted-pages-22-1", PAGES_ARTIFACT="23")
        self.meta = dict(id=23, name="accepted-pages-22-1", expired=False, workflow_run=dict(
            id=22, repository_id=21, head_repository_id=21, head_sha="a" * 40, head_branch="main"))
        self.phases = []
        mocks = patch.multiple(stock, public_admit=self.admit, api=self.api, download=self.download)
        mocks.start()
        self.addCleanup(mocks.stop)

    def admit(self, folder, phase):
        self.phases.append(phase)
        folder.mkdir()
        (folder / "artifact.tar").write_bytes(self.source.read_bytes())
        (folder / "manifest.json").write_bytes(self.manifest)
        return self.release

    def api(self, repo, route):
        self.assertEqual((repo, route), ("org/site", "actions/artifacts/23"))
        return self.meta

    def download(self, repo, aid, dest):
        self.assertEqual((repo, aid), ("org/site", "23"))
        dest.write_bytes(self.payload)

    def start(self):
        self.pages.run("admit", self.env)
        key, value = (self.root / "admit").read_text().strip().split("=")
        self.assertEqual(key, "receipt")
        self.env.update(PAGES_RECEIPT=value, GITHUB_OUTPUT=str(self.root / "deploy"))

    def upload(self, raw, method=zipfile.ZIP_DEFLATED):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", compression=method) as z:
            z.writestr("artifact.tar", raw)
        self.payload = data.getvalue()
        self.meta.update(size_in_bytes=len(self.payload), digest="sha256:" + self.pages.stock.sha(self.payload))

    def blocked(self, mode="recheck"):
        with self.assertRaises(ValueError):
            self.pages.run(mode, self.env)
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())

    def test_public_round_trip_preserves_every_file(self):
        self.start()
        root = self.root / "pages-tree"
        staged = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(staged, dict(self.files))
        self.upload(tar_bytes(staged.items(), transport=True))
        self.pages.run("recheck", self.env)
        self.assertEqual(self.phases, ["published", "published"])
        self.assertEqual((self.root / "deploy").read_text(), "name=accepted-pages-22-1\n")

    def test_altered_site_with_matching_upload_digest_never_deploys(self):
        self.start()
        self.upload(tar_bytes([self.files[0], ("check/raw.bin", b"\x00\xfe")], transport=True))
        with self.assertRaisesRegex(ValueError, "Содержимое файла Pages"):
            self.pages.run("recheck", self.env)
        self.assertFalse((self.root / "deploy").exists())

    def test_changed_release_or_foreign_upload_never_deploys(self):
        self.start()
        self.upload(tar_bytes(self.files, transport=True))
        with patch.dict(self.release, release="99"):
            self.blocked()
        for key, value in (("id", 99), ("name", "other"), ("expired", True), ("digest", "sha256:" + "0" * 64)):
            with self.subTest(key=key), patch.dict(self.meta, {key: value}):
                self.blocked()
        for key, value in (("id", 99), ("head_branch", "topic"),
                           ("head_repository_id", 99), ("head_sha", "e" * 40)):
            with self.subTest(run=key), patch.dict(self.meta["workflow_run"], {key: value}):
                self.blocked()

    def test_rejects_wrong_envelope_or_member_set(self):
        self.start()
        good = tar_bytes(self.files, transport=True)
        cases = [self.files[:1], self.files * 2, self.files + [("extra", b"")],
                 self.files + [("../escape", b"")], [self.files[0], ("check/raw.bin", None)]]
        for files in cases:
            with self.subTest(files=files):
                self.upload(tar_bytes(files, transport=True))
                self.blocked()
        for raw in (self.source.read_bytes(), good + good):
            self.upload(raw)
            self.blocked()
        self.upload(good, zipfile.ZIP_STORED)
        self.blocked()

    def test_only_protected_dispatch_can_stage_admitted_bytes(self):
        for key, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/heads/topic"),
                           ("GITHUB_REF_PROTECTED", "false")):
            with self.subTest(key=key), patch.dict(self.env, {key: value}):
                self.blocked("admit")
        self.assertEqual(self.phases, [])
        self.source.write_bytes(tar_bytes([("index.html", b"edited"), self.files[1]]))
        self.blocked("admit")


if __name__ == "__main__":
    unittest.main()
