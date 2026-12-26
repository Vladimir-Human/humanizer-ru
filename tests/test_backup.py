#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Regression and fault-injection tests for PR 1a (D23) exclusive never-clobber backups
#          in clean_paste.py (--in-place): .bak/.bak.1/.bak.2 preservation across repeated dirty
#          cleans and clean repeats, ENOSPC/EIO on write/fsync/close before and after backup,
#          EACCES/os.replace failures, temporary file cleanup, --no-backup, --exit-zero and stable
#          --json stdout with backup path in stderr, symlink/dangling-symlink/junction refusal,
#          occupied backup names, and concurrent dirty launches / mid-flight source mutations.
# SCOPE: stdlib unittest; pure offline filesystem and subprocess tests.
# LINKS: M-CLEAN-PASTE; R-PASTE; R-DETECTOR-RISK; V-M-CLEAN-PASTE.
# END_MODULE_CONTRACT
from __future__ import annotations

import contextlib
import errno
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "skills" / "humanizer-ru" / "scripts" / "clean_paste.py"


def _load_clean_paste():
    spec = importlib.util.spec_from_file_location("clean_paste_d23", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["clean_paste_d23"] = mod
    spec.loader.exec_module(mod)
    return mod


cp = _load_clean_paste()


def _dir_snapshot(directory: Path):
    """Return {name: raw_bytes_or_tag} for every entry in directory without following symlinks."""
    out = {}
    for entry in sorted(directory.iterdir(), key=lambda p: p.name):
        st = os.lstat(entry)
        mode_type = st.st_mode & 0o170000
        if mode_type == 0o120000 or bool(getattr(st, "st_reparse_tag", 0) & 0x20000000):
            out[entry.name] = ("SYMLINK", os.readlink(entry) if entry.is_symlink() else "REPARSE")
        elif mode_type == 0o040000:
            out[entry.name] = ("DIR",)
        else:
            out[entry.name] = entry.read_bytes()
    return out


class CleanPasteBackupTest(unittest.TestCase):
    def run_main(self, *args):
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = cp.main(list(args))
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), *args],
            capture_output=True,
            timeout=30,
        )

    def _can_create_file_symlink(self, directory: Path) -> bool:
        probe_target = directory / "_probe_target.txt"
        probe_link = directory / "_probe_link.txt"
        probe_target.write_bytes(b"ok")
        try:
            probe_link.symlink_to(probe_target)
            return True
        except (OSError, NotImplementedError):
            return False
        finally:
            for p in (probe_link, probe_target):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def test_repeated_dirty_cleans_preserve_all_backups_and_clean_repeat_is_noop(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "sample.txt"
            v0 = "Первая\u200b строка\r\nВторая строка\r\n".encode("utf-8")
            clean1 = "Первая строка\r\nВторая строка\r\n".encode("utf-8")
            v1_dirty = "Первая строка\r\nВторая\u2060 строка\r\n".encode("utf-8")
            v2_dirty = "Первая [cite: 1] строка\r\nВторая строка\r\n".encode("utf-8")

            target.write_bytes(v0)

            # 1st dirty clean -> .bak holds v0, target is clean, rc=1, stderr names .bak.
            rc1, out1, err1 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc1, 1, err1)
            self.assertEqual(out1, "")
            self.assertIn(str(Path(str(target) + ".bak")), err1)
            self.assertEqual(target.read_bytes(), clean1)
            self.assertEqual((d / "sample.txt.bak").read_bytes(), v0)

            # Inject U+2060 manually and clean a 2nd time -> .bak stays v0, .bak.1 holds v1_dirty.
            target.write_bytes(v1_dirty)
            rc2, out2, err2 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc2, 1, err2)
            self.assertEqual(out2, "")
            self.assertIn(str(Path(str(target) + ".bak.1")), err2)
            self.assertEqual(target.read_bytes(), clean1)
            self.assertEqual((d / "sample.txt.bak").read_bytes(), v0)
            self.assertEqual((d / "sample.txt.bak.1").read_bytes(), v1_dirty)

            # 3rd run on already-clean file -> rc=0, no .bak.2, mtime/bytes preserved, no backup notice.
            st_before_clean = os.lstat(target)
            rc3, out3, err3 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc3, 0, err3)
            self.assertEqual(out3, "")
            self.assertNotIn("Резервная копия", err3)
            self.assertIn("мусора вставки нет", err3)
            self.assertFalse((d / "sample.txt.bak.2").exists())
            self.assertEqual(os.lstat(target).st_mtime_ns, st_before_clean.st_mtime_ns)

            # 4th run with another paste token -> .bak.2 holds v2_dirty; .bak and .bak.1 stay intact.
            target.write_bytes(v2_dirty)
            rc4, out4, err4 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc4, 1, err4)
            self.assertIn(str(Path(str(target) + ".bak.2")), err4)
            self.assertEqual(_dir_snapshot(d), {
                "sample.txt": clean1,
                "sample.txt.bak": v0,
                "sample.txt.bak.1": v1_dirty,
                "sample.txt.bak.2": v2_dirty,
            })

    def test_occupied_names_gaps_directory_collision_and_exhaustion(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "note.txt"
            b_bak = b"sentinel-bak-0\x00\xff"
            b_bak2 = b"sentinel-bak-2\r\n"
            dirty_a = "Текст\u200b один.".encode("utf-8")
            dirty_b = "Текст\u2060 два.".encode("utf-8")

            # .bak and .bak.2 occupied (.bak.1 free): first dirty run picks .bak.1, second picks .bak.3.
            (d / "note.txt.bak").write_bytes(b_bak)
            (d / "note.txt.bak.2").write_bytes(b_bak2)
            target.write_bytes(dirty_a)

            rc1, _, err1 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc1, 1, err1)
            self.assertIn("note.txt.bak.1", err1)
            self.assertEqual((d / "note.txt.bak").read_bytes(), b_bak)
            self.assertEqual((d / "note.txt.bak.1").read_bytes(), dirty_a)
            self.assertEqual((d / "note.txt.bak.2").read_bytes(), b_bak2)

            target.write_bytes(dirty_b)
            rc2, _, err2 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc2, 1, err2)
            self.assertIn("note.txt.bak.3", err2)
            self.assertEqual((d / "note.txt.bak.3").read_bytes(), dirty_b)
            self.assertEqual((d / "note.txt.bak").read_bytes(), b_bak)
            self.assertEqual((d / "note.txt.bak.1").read_bytes(), dirty_a)
            self.assertEqual((d / "note.txt.bak.2").read_bytes(), b_bak2)

            # Occupied directory at doc.txt.bak: skips directory on both Windows and POSIX -> doc.txt.bak.1.
            doc = d / "doc.txt"
            (d / "doc.txt.bak").mkdir()
            doc_dirty = "Абзац\ufeff.".encode("utf-8")
            doc.write_bytes(doc_dirty)
            rc_dir, _, err_dir = self.run_main(str(doc), "--in-place")
            self.assertEqual(rc_dir, 1, err_dir)
            self.assertTrue((d / "doc.txt.bak").is_dir())
            self.assertEqual((d / "doc.txt.bak.1").read_bytes(), doc_dirty)
            self.assertEqual(doc.read_bytes(), "Абзац.".encode("utf-8"))

            # Exhausted cap refuses cleanly with rc=2 without touching target or existing backups.
            capped = d / "cap.txt"
            cap_dirty = "Лимит\u200b.".encode("utf-8")
            capped.write_bytes(cap_dirty)
            (d / "cap.txt.bak").write_bytes(b"c0")
            (d / "cap.txt.bak.1").write_bytes(b"c1")
            with mock.patch.object(cp, "_MAX_BACKUP_TRIES", 2):
                rc_cap, out_cap, err_cap = self.run_main(str(capped), "--in-place", "--exit-zero")
            self.assertEqual(rc_cap, 2)
            self.assertEqual(out_cap, "")
            self.assertTrue(err_cap.strip())
            self.assertEqual(capped.read_bytes(), cap_dirty)
            self.assertEqual((d / "cap.txt.bak").read_bytes(), b"c0")
            self.assertEqual((d / "cap.txt.bak.1").read_bytes(), b"c1")

    def test_enospc_and_io_failures_after_backup_keep_prior_and_new_backup_and_clean_tmp(self):
        # Core D23 requirement: with .bak and .bak.1 occupied, if .bak.2 completes and the subsequent
        # temp write / fsync / close fails (e.g. ENOSPC), rc=2, original stays intact, .bak and .bak.1
        # stay intact, completed .bak.2 stays intact with exact input bytes, and .tmp is removed.
        for fail_stage in ("tmp_write", "tmp_fsync", "tmp_close", "tmp_mkstemp"):
            with self.subTest(stage=fail_stage), tempfile.TemporaryDirectory() as td:
                d = Path(td)
                target = d / "report.txt"
                old_bak0 = "Старая версия 0\r\n".encode("utf-8")
                old_bak1 = "Старая версия 1\r\n".encode("utf-8")
                cur_dirty = "Текущий\u200b вход [cite: 2]\r\n".encode("utf-8")
                (d / "report.txt.bak").write_bytes(old_bak0)
                (d / "report.txt.bak.1").write_bytes(old_bak1)
                target.write_bytes(cur_dirty)

                if fail_stage == "tmp_write":
                    real_write = os.write
                    calls = []

                    def fail_second_write(fd, data):
                        calls.append(fd)
                        if len(calls) >= 2:
                            raise OSError(errno.ENOSPC, "No space left on device")
                        return real_write(fd, data)

                    patcher = mock.patch("os.write", side_effect=fail_second_write)
                elif fail_stage == "tmp_fsync":
                    real_fsync = os.fsync
                    calls = []

                    def fail_second_fsync(fd):
                        calls.append(fd)
                        if len(calls) >= 2:
                            raise OSError(errno.ENOSPC, "No space left on device during fsync")
                        return real_fsync(fd)

                    patcher = mock.patch("os.fsync", side_effect=fail_second_fsync)
                elif fail_stage == "tmp_close":
                    real_close = os.close
                    calls = []

                    def fail_second_close(fd):
                        calls.append(fd)
                        if len(calls) >= 2:
                            raise OSError(errno.ENOSPC, "Delayed flush ENOSPC on close")
                        return real_close(fd)

                    patcher = mock.patch("os.close", side_effect=fail_second_close)
                else:
                    patcher = mock.patch(
                        "tempfile.mkstemp",
                        side_effect=OSError(errno.ENOSPC, "No space left for temp file"),
                    )

                with patcher:
                    rc, out, err = self.run_main(str(target), "--in-place", "--exit-zero", "--json")

                self.assertEqual(rc, 2, err)
                self.assertEqual(out, "")
                self.assertIn(str(Path(str(target) + ".bak.2")), err)
                self.assertEqual(_dir_snapshot(d), {
                    "report.txt": cur_dirty,
                    "report.txt.bak": old_bak0,
                    "report.txt.bak.1": old_bak1,
                    "report.txt.bak.2": cur_dirty,
                })

    def test_enospc_and_io_failures_during_backup_remove_incomplete_backup_only(self):
        # If backup creation itself fails on write, partial write, zero-byte write, fsync, or close,
        # incomplete .bak.2 must be deleted while .bak, .bak.1, and original stay untouched.
        for fail_stage in ("bak_write_enospc", "bak_partial_then_enospc", "bak_zero_write", "bak_fsync", "bak_close"):
            with self.subTest(stage=fail_stage), tempfile.TemporaryDirectory() as td:
                d = Path(td)
                target = d / "draft.txt"
                old_bak0 = b"keep-0\n"
                old_bak1 = b"keep-1\n"
                cur_dirty = ("Черновик\u200b с длинным текстом [cite: 5].\n" * 4).encode("utf-8")
                (d / "draft.txt.bak").write_bytes(old_bak0)
                (d / "draft.txt.bak.1").write_bytes(old_bak1)
                target.write_bytes(cur_dirty)

                if fail_stage == "bak_write_enospc":
                    patcher = mock.patch("os.write", side_effect=OSError(errno.ENOSPC, "Disk full"))
                elif fail_stage == "bak_partial_then_enospc":
                    real_write = os.write
                    step = []

                    def partial_then_full(fd, data):
                        step.append(1)
                        if len(step) == 1:
                            return real_write(fd, data[:10])
                        raise OSError(errno.ENOSPC, "Disk full after partial write")

                    patcher = mock.patch("os.write", side_effect=partial_then_full)
                elif fail_stage == "bak_zero_write":
                    patcher = mock.patch("os.write", return_value=0)
                elif fail_stage == "bak_fsync":
                    patcher = mock.patch("os.fsync", side_effect=OSError(errno.EIO, "fsync I/O error"))
                else:
                    patcher = mock.patch("os.close", side_effect=OSError(errno.EIO, "close I/O error"))

                with patcher:
                    rc, out, err = self.run_main(str(target), "--in-place")

                self.assertEqual(rc, 2, err)
                self.assertEqual(out, "")
                self.assertNotIn("Резервная копия", err)
                self.assertEqual(_dir_snapshot(d), {
                    "draft.txt": cur_dirty,
                    "draft.txt.bak": old_bak0,
                    "draft.txt.bak.1": old_bak1,
                })

    def test_partial_chunked_writes_succeed_and_preserve_exact_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "chunked.txt"
            raw = "Cp1251 строка [cite: 1]\r\nВторая строка.\r\n".encode("cp1251")
            want = "Cp1251 строка\r\nВторая строка.\r\n".encode("cp1251")
            target.write_bytes(raw)

            real_write = os.write

            def tiny_write(fd, data):
                return real_write(fd, data[:5])

            with mock.patch("os.write", side_effect=tiny_write):
                rc, out, err = self.run_main(str(target), "--in-place", "--encoding", "cp1251")

            self.assertEqual(rc, 1, err)
            self.assertEqual(out, "")
            self.assertEqual(target.read_bytes(), want)
            self.assertEqual((d / "chunked.txt.bak").read_bytes(), raw)

    def test_eacces_and_replace_failures_with_and_without_backup_leave_no_tmp(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "locked.txt"
            bak0 = b"prior-bak-0"
            bak1 = b"prior-bak-1"
            dirty = "Заблокированный\u200b файл.\r\n".encode("utf-8")
            (d / "locked.txt.bak").write_bytes(bak0)
            (d / "locked.txt.bak.1").write_bytes(bak1)
            target.write_bytes(dirty)

            # 1) os.replace EACCES with backup enabled -> .bak.2 kept, .tmp cleaned, target untouched, rc=2.
            with mock.patch("os.replace", side_effect=PermissionError(errno.EACCES, "Access denied")):
                rc1, out1, err1 = self.run_main(str(target), "--in-place", "--exit-zero")
            self.assertEqual(rc1, 2, err1)
            self.assertEqual(out1, "")
            self.assertIn("locked.txt.bak.2", err1)
            self.assertEqual(_dir_snapshot(d), {
                "locked.txt": dirty,
                "locked.txt.bak": bak0,
                "locked.txt.bak.1": bak1,
                "locked.txt.bak.2": dirty,
            })

            # 2) os.replace EACCES with --no-backup -> no .bak.3 created, .tmp cleaned, target untouched, rc=2.
            with mock.patch("os.replace", side_effect=PermissionError(errno.EACCES, "Access denied")):
                rc2, out2, err2 = self.run_main(str(target), "--in-place", "--no-backup", "--exit-zero")
            self.assertEqual(rc2, 2, err2)
            self.assertEqual(out2, "")
            self.assertNotIn("Резервная копия", err2)
            self.assertEqual(_dir_snapshot(d), {
                "locked.txt": dirty,
                "locked.txt.bak": bak0,
                "locked.txt.bak.1": bak1,
                "locked.txt.bak.2": dirty,
            })

            # 3) PermissionError opening new backup (.bak.3) -> rc=2, nothing added, target untouched.
            real_open = os.open

            def deny_bak_create(path, flags, *mode):
                if str(path).endswith(".bak.3") and (flags & os.O_CREAT):
                    raise PermissionError(errno.EACCES, "Directory write denied", path)
                return real_open(path, flags, *mode)

            with mock.patch("os.open", side_effect=deny_bak_create):
                rc3, _, err3 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc3, 2, err3)
            self.assertFalse((d / "locked.txt.bak.3").exists())
            self.assertEqual(target.read_bytes(), dirty)

            # 4) Read-only target file: if OS rejects os.replace (as on Windows), rc=2 and zero .tmp left!
            ro = d / "readonly.txt"
            ro.write_bytes(dirty)
            os.chmod(ro, stat.S_IREAD)
            try:
                rc_ro, _, err_ro = self.run_main(str(ro), "--in-place", "--no-backup")
                if rc_ro != 1:
                    self.assertEqual(rc_ro, 2, err_ro)
                    self.assertEqual(ro.read_bytes(), dirty)
                leftover_tmps = [p.name for p in d.iterdir() if p.name.endswith(".tmp")]
                self.assertEqual(leftover_tmps, [])
            finally:
                os.chmod(ro, stat.S_IWRITE | stat.S_IREAD)

    def test_cli_json_stdout_stability_exit_codes_and_no_backup(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            p = d / "article.txt"
            v0 = "Статья\u200b https://a.ru/?utm_source=chatgpt.com\n".encode("utf-8")
            v1 = "Статья https://a.ru/\n".encode("utf-8")
            v2 = "Статья\u2060 https://a.ru/\n".encode("utf-8")
            p.write_bytes(v0)

            # Dirty --in-place --json: rc=1, stdout is pure stable JSON, stderr has backup path.
            res1 = self.run_cli(str(p), "--in-place", "--json")
            self.assertEqual(res1.returncode, 1, res1.stderr)
            payload1 = json.loads(res1.stdout.decode("utf-8"))
            self.assertEqual(payload1, {
                "file": str(p),
                "changed": True,
                "counts": {"invisible": 1, "utm": 1},
            })
            self.assertIn("article.txt.bak", res1.stderr.decode("utf-8"))
            self.assertEqual(p.read_bytes(), v1)
            self.assertEqual((d / "article.txt.bak").read_bytes(), v0)

            # Clean repeat --in-place --json: rc=0, changed=False, stderr empty, no .bak.1.
            res_clean = self.run_cli(str(p), "--in-place", "--json")
            self.assertEqual(res_clean.returncode, 0, res_clean.stderr)
            self.assertEqual(json.loads(res_clean.stdout.decode("utf-8")), {
                "file": str(p),
                "changed": False,
                "counts": {},
            })
            self.assertEqual(res_clean.stderr, b"")
            self.assertFalse((d / "article.txt.bak.1").exists())

            # Dirty --in-place --json --exit-zero: rc=0, .bak.1 reported in stderr, JSON stdout unchanged.
            p.write_bytes(v2)
            res2 = self.run_cli(str(p), "--in-place", "--json", "--exit-zero")
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(json.loads(res2.stdout.decode("utf-8")), {
                "file": str(p),
                "changed": True,
                "counts": {"invisible": 1},
            })
            self.assertIn("article.txt.bak.1", res2.stderr.decode("utf-8"))
            self.assertEqual((d / "article.txt.bak").read_bytes(), v0)
            self.assertEqual((d / "article.txt.bak.1").read_bytes(), v2)

            # --in-place --no-backup --json: preserves existing .bak/.bak.1, creates no .bak.2, empty stderr.
            p.write_bytes(v2)
            res_nb = self.run_cli(str(p), "--in-place", "--no-backup", "--json")
            self.assertEqual(res_nb.returncode, 1, res_nb.stderr)
            self.assertEqual(res_nb.stderr, b"")
            self.assertFalse((d / "article.txt.bak.2").exists())
            self.assertEqual((d / "article.txt.bak").read_bytes(), v0)
            self.assertEqual((d / "article.txt.bak.1").read_bytes(), v2)
            self.assertEqual(p.read_bytes(), v1)

    def test_symlinks_dangling_symlinks_and_junctions_refused(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            dirty = "Текст\u200b для проверки.".encode("utf-8")
            victim_bytes = b"DO NOT TOUCH VICTIM"

            # Always test mocked symlink guard on .bak and .bak.1 regardless of OS privileges.
            mfile = d / "mocked.txt"
            mfile.write_bytes(dirty)
            (d / "mocked.txt.bak").write_bytes(b"legit-bak0")
            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(self_path):
                if self_path.name == "mocked.txt.bak.1":
                    return True
                return orig_is_symlink(self_path)

            with mock.patch.object(Path, "is_symlink", fake_is_symlink):
                rc_m, out_m, err_m = self.run_main(str(mfile), "--in-place")
            self.assertEqual(rc_m, 2)
            self.assertEqual(out_m, "")
            self.assertIn("символическая ссылка", err_m)
            self.assertEqual(mfile.read_bytes(), dirty)
            self.assertEqual((d / "mocked.txt.bak").read_bytes(), b"legit-bak0")
            self.assertFalse((d / "mocked.txt.bak.1").exists())

            # Real OS symlinks (valid + dangling on target, .bak, and .bak.1).
            if self._can_create_file_symlink(d):
                victim = d / "victim.txt"
                victim.write_bytes(victim_bytes)

                # 1) Target itself is a symlink to dirty file -> refused with rc=2.
                real_src = d / "real_src.txt"
                real_src.write_bytes(dirty)
                sym_target = d / "sym_target.txt"
                sym_target.symlink_to(real_src)
                rc_t, _, err_t = self.run_main(str(sym_target), "--in-place")
                self.assertEqual(rc_t, 2)
                self.assertTrue(
                    "символическая ссылка" in err_t or "символические ссылки" in err_t,
                    err_t,
                )
                self.assertEqual(real_src.read_bytes(), dirty)
                self.assertFalse((d / "sym_target.txt.bak").exists())

                # 2) .bak is a valid symlink to victim -> refused with rc=2, victim & target untouched.
                t1 = d / "t1.txt"
                t1.write_bytes(dirty)
                (d / "t1.txt.bak").symlink_to(victim)
                rc_b0, _, err_b0 = self.run_main(str(t1), "--in-place")
                self.assertEqual(rc_b0, 2)
                self.assertIn("символическая ссылка", err_b0)
                self.assertEqual(victim.read_bytes(), victim_bytes)
                self.assertEqual(t1.read_bytes(), dirty)
                self.assertFalse((d / "t1.txt.bak.1").exists())

                # 3) .bak is a DANGLING symlink (critical on Windows where O_CREAT|O_EXCL alone follows it!).
                t2 = d / "t2.txt"
                t2.write_bytes(dirty)
                nonexistent = d / "must_not_be_created.txt"
                (d / "t2.txt.bak").symlink_to(nonexistent)
                rc_d0, _, err_d0 = self.run_main(str(t2), "--in-place")
                self.assertEqual(rc_d0, 2)
                self.assertIn("символическая ссылка", err_d0)
                self.assertFalse(nonexistent.exists())
                self.assertEqual(t2.read_bytes(), dirty)

                # 4) .bak is a regular file, .bak.1 is a dangling symlink -> refused with rc=2.
                t3 = d / "t3.txt"
                t3.write_bytes(dirty)
                (d / "t3.txt.bak").write_bytes(b"first-backup")
                nonexistent_1 = d / "must_not_be_created_1.txt"
                (d / "t3.txt.bak.1").symlink_to(nonexistent_1)
                rc_d1, _, err_d1 = self.run_main(str(t3), "--in-place")
                self.assertEqual(rc_d1, 2)
                self.assertIn("символическая ссылка", err_d1)
                self.assertFalse(nonexistent_1.exists())
                self.assertEqual((d / "t3.txt.bak").read_bytes(), b"first-backup")
                self.assertEqual(t3.read_bytes(), dirty)
                self.assertFalse((d / "t3.txt.bak.2").exists())

            # Windows NTFS directory junction at .bak -> refused as reparse name surrogate (never skipped/clobbered).
            if os.name == "nt":
                j_dir = d / "j_real_dir"
                j_dir.mkdir()
                j_target = d / "junc_case.txt"
                j_target.write_bytes(dirty)
                j_bak = d / "junc_case.txt.bak"
                mk = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(j_bak), str(j_dir)],
                    capture_output=True,
                )
                if mk.returncode == 0:
                    rc_j, _, err_j = self.run_main(str(j_target), "--in-place")
                    self.assertEqual(rc_j, 2)
                    self.assertIn("символическая ссылка", err_j)
                    self.assertEqual(j_target.read_bytes(), dirty)

    def test_concurrent_source_modification_aborts_stale_write(self):
        # 1) External modification BEFORE backup starts -> rc=2, no backup created, external edit kept.
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "race_pre.txt"
            initial = "Старый\u200b текст.".encode("utf-8")
            external = "Совсем другой авторский текст!\n".encode("utf-8")
            target.write_bytes(initial)

            real_clean = cp.clean

            def clean_and_mutate_before_backup(text):
                res = real_clean(text)
                target.write_bytes(external)
                return res

            with mock.patch.object(cp, "clean", side_effect=clean_and_mutate_before_backup):
                rc, out, err = self.run_main(str(target), "--in-place")
            self.assertEqual(rc, 2, err)
            self.assertEqual(out, "")
            self.assertIn("изменился", err)
            self.assertEqual(target.read_bytes(), external)
            self.assertFalse((d / "race_pre.txt.bak").exists())

        # 2) Same-length, same-timestamp in-place byte mutation AFTER backup completed (right before replace):
        #    completed .bak.1 stays intact with initial snapshot, stale replace is aborted (rc=2),
        #    external bytes on target stay intact, and .tmp is deleted!
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = d / "race_post.txt"
            # Note: U+200B and U+2060 are both 3-byte UTF-8 sequences, so byte length is identical!
            initial = "Фраза\u200b тут.\n".encode("utf-8")
            same_len_external = "Фраза\u2060 там!\n".encode("utf-8")
            self.assertEqual(len(initial), len(same_len_external))
            (d / "race_post.txt.bak").write_bytes(b"older-bak")
            target.write_bytes(initial)
            st0 = os.stat(target)

            real_create_bak = cp._create_exclusive_backup

            def backup_then_sneak_same_stat_mutation(arg_file, snap):
                bak_path = real_create_bak(arg_file, snap)
                with open(target, "r+b") as fh:
                    fh.seek(0)
                    fh.write(same_len_external)
                    fh.truncate()
                os.utime(target, ns=(st0.st_atime_ns, st0.st_mtime_ns))
                return bak_path

            with mock.patch.object(cp, "_create_exclusive_backup", side_effect=backup_then_sneak_same_stat_mutation):
                rc2, out2, err2 = self.run_main(str(target), "--in-place")
            self.assertEqual(rc2, 2, err2)
            self.assertEqual(out2, "")
            self.assertIn("race_post.txt.bak.1", err2)
            self.assertIn("изменился", err2)
            self.assertEqual(_dir_snapshot(d), {
                "race_post.txt": same_len_external,
                "race_post.txt.bak": b"older-bak",
                "race_post.txt.bak.1": initial,
            })

    def test_two_concurrent_processes_on_dirty_file(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for round_idx in range(6):
                sub = d / ("r%d" % round_idx)
                sub.mkdir()
                target = sub / "shared.txt"
                prior_bak = ("Prior backup %d\r\n" % round_idx).encode("utf-8")
                dirty = ("Конкурентный\u200b запуск [cite: 1] строка %d\r\n" % round_idx).encode("utf-8") * 20
                cleaned = ("Конкурентный запуск строка %d\r\n" % round_idx).encode("utf-8") * 20
                (sub / "shared.txt.bak").write_bytes(prior_bak)
                target.write_bytes(dirty)

                cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), str(target), "--in-place"]
                p1 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                p2 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                out1, err1 = p1.communicate(timeout=30)
                out2, err2 = p2.communicate(timeout=30)

                rcs = sorted([p1.returncode, p2.returncode])
                # At least one process cleans the file (rc=1); the sibling sees clean (0), aborts on race/lock (2),
                # or (if both verified before the first rename on POSIX) wrote the identical cleaned content (1).
                self.assertIn(1, rcs, (rcs, err1.decode("utf-8", "replace"), err2.decode("utf-8", "replace")))
                for rc in rcs:
                    self.assertIn(rc, (0, 1, 2))
                self.assertEqual(out1, b"")
                self.assertEqual(out2, b"")

                # Target is clean, pre-existing .bak is never clobbered, every new .bak.N has exact dirty bytes,
                # and zero temporary .tmp files remain.
                snap = _dir_snapshot(sub)
                self.assertEqual(snap["shared.txt"], cleaned)
                self.assertEqual(snap["shared.txt.bak"], prior_bak)
                self.assertFalse(any(name.endswith(".tmp") for name in snap), snap.keys())
                new_baks = [k for k in snap if k.startswith("shared.txt.bak.")]
                self.assertGreaterEqual(len(new_baks), 1)
                for k in new_baks:
                    self.assertEqual(snap[k], dirty, k)

            # Barrier-synchronized 2-process overlap: both processes read dirty input before either writes.
            bar_dir = d / "barrier_race"
            bar_dir.mkdir()
            bar_target = bar_dir / "race.txt"
            bar_prior = b"prior-sentinel\r\n"
            bar_dirty = "Синхронный\u200b старт [cite: 3]\r\n".encode("utf-8")
            bar_clean = "Синхронный старт\r\n".encode("utf-8")
            (bar_dir / "race.txt.bak").write_bytes(bar_prior)
            bar_target.write_bytes(bar_dirty)

            worker_code = (
                "import importlib.util, pathlib, sys, time\n"
                "from unittest import mock\n"
                "script, target, ready_file, go_file = sys.argv[1:5]\n"
                "spec = importlib.util.spec_from_file_location('cp_w', script)\n"
                "mod = importlib.util.module_from_spec(spec)\n"
                "sys.modules['cp_w'] = mod\n"
                "spec.loader.exec_module(mod)\n"
                "real_clean = mod.clean\n"
                "def synced_clean(txt):\n"
                "    res = real_clean(txt)\n"
                "    pathlib.Path(ready_file).write_bytes(b'1')\n"
                "    deadline = time.monotonic() + 10.0\n"
                "    while not pathlib.Path(go_file).exists() and time.monotonic() < deadline:\n"
                "        time.sleep(0.005)\n"
                "    return res\n"
                "with mock.patch.object(mod, 'clean', side_effect=synced_clean):\n"
                "    raise SystemExit(mod.main([target, '--in-place']))\n"
            )
            r1 = bar_dir / "_ready1"
            r2 = bar_dir / "_ready2"
            go = bar_dir / "_go"
            w1 = subprocess.Popen(
                [sys.executable, "-B", "-X", "utf8", "-c", worker_code, str(SCRIPT_PATH), str(bar_target), str(r1), str(go)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            w2 = subprocess.Popen(
                [sys.executable, "-B", "-X", "utf8", "-c", worker_code, str(SCRIPT_PATH), str(bar_target), str(r2), str(go)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            import time as _time
            deadline = _time.monotonic() + 15.0
            while not (r1.exists() and r2.exists()) and _time.monotonic() < deadline:
                _time.sleep(0.01)
            go.write_bytes(b"go")
            w_out1, w_err1 = w1.communicate(timeout=30)
            w_out2, w_err2 = w2.communicate(timeout=30)
            for sig in (r1, r2, go):
                if sig.exists():
                    sig.unlink()

            w_rcs = sorted([w1.returncode, w2.returncode])
            self.assertIn(1, w_rcs, (w_rcs, w_err1.decode("utf-8", "replace"), w_err2.decode("utf-8", "replace")))
            for rc in w_rcs:
                self.assertIn(rc, (1, 2))
            self.assertEqual(w_out1, b"")
            self.assertEqual(w_out2, b"")
            bar_snap = _dir_snapshot(bar_dir)
            self.assertEqual(bar_snap["race.txt"], bar_clean)
            self.assertEqual(bar_snap["race.txt.bak"], bar_prior)
            self.assertFalse(any(name.endswith(".tmp") for name in bar_snap), bar_snap.keys())
            bar_baks = [k for k in bar_snap if k.startswith("race.txt.bak.")]
            self.assertGreaterEqual(len(bar_baks), 1)
            for k in bar_baks:
                self.assertEqual(bar_snap[k], bar_dirty, k)


if __name__ == "__main__":
    unittest.main()
