"""Exercise the two real protected shell steps with synthetic local endpoints, no Docker/network."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]


def bash():
    # Git for Windows supplies the same shell as the native CI matrix. Do not
    # accidentally launch the WSL compatibility shim or access another distro.
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            # Git may be in cmd, bin, mingw64/bin or ucrt64/bin.
            for root in Path(git).resolve().parents[1:3]:
                shell = root / "bin" / "bash.exe"
                if shell.is_file():
                    return str(shell)
        raise RuntimeError("Git Bash is required on Windows for the protected-step contract test")
    shell = shutil.which("bash")
    if not shell:
        raise RuntimeError("bash is required for the protected-step contract test")
    return shell


def real_step(name):
    lines = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").splitlines()
    start, = (i for i, line in enumerate(lines) if line == "      - name: " + name)
    body = lines.index("        run: |", start + 1) + 1
    end = next((i for i in range(body, len(lines))
                if lines[i] and not lines[i].startswith("          ")), len(lines))
    return textwrap.dedent("\n".join(lines[body:end]))


STUB = r"""
docker() {
  local list=" $* "
  [[ "$1" == run && "$list" == *" --pull=never "* && "$list" == *" --network=none "* &&
     "$list" == *" --read-only "* && "$list" == *" --log-driver=none "* &&
     "$list" == *" --cap-drop=ALL "* && "$list" == *" --security-opt=no-new-privileges "* &&
     "$list" == *" --user=65534:65534 "* && "$list" != *" -v "* && "$list" != *" --mount"* ]] || return 9
  printf 'synthetic diagnostic; must not be logged\n' >&2
  if [[ "$list" == *" --entrypoint python image-input "* ]]; then
    [[ "$list" == *" --workdir=/input "* && "$list" != *image-policy* &&
       "$list" == *" scripts/release_v2_witness.py base " ]] || return 10
    printf 'synthetic-witness\n'
    return "$W_EXIT"
  fi
  [[ "$list" == *" -i "* && "$list" == *" --workdir=/ "* &&
     "$list" != *image-input* && "$list" != *"/input"* &&
     "$list" == *" --entrypoint python image-policy -I -B /opt/humanizer-v2/release_v2_entry.py base head 23 54 digest $STRICT_RC 100 " ]] || return 11
  local got
  read -r got && [[ "$got" == synthetic-witness ]] || return 12
  printf 'synthetic-private-verdict\n'
  return "$P_EXIT"
}
"""


class WorkflowAdmission(unittest.TestCase):
    def call(self, name, setup, env):
        # No shell startup files, user env, checkout mutation, model call or image pull.
        clean = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH") if k in os.environ}
        return subprocess.run([bash(), "--noprofile", "--norc", "-c", setup + "\n" + real_step(name)],
                              env={**clean, **env}, capture_output=True, text=True, timeout=20)

    def test_original_exit_is_retained_including_failure(self):
        original = r'''
offline_tool() {
  [[ "$*" == "python -I -B scripts/check_scripts.py --isolated --against base" ]] || return 8
  return "$ORIGINAL"
}
'''
        for rc in (0, 1, 2, 125):
            with self.subTest(rc=rc), tempfile.TemporaryDirectory() as td:
                output, summary = Path(td) / "output", Path(td) / "summary"
                res = self.call("Protected baseline and properties", original, {
                    "OFFLINE_TOOL": "offline_tool", "ORIGINAL": str(rc), "PUBLIC_BASE": "base",
                    "GITHUB_OUTPUT": output.as_posix(), "GITHUB_STEP_SUMMARY": summary.as_posix(),
                })
                self.assertEqual(res.returncode, 0 if rc in (0, 1) else 2, res.stderr)
                self.assertEqual(output.read_text(encoding="ascii").splitlines(), [f"strict_rc={rc}"])
                self.assertIn(f"exit: {rc} ", summary.read_text(encoding="ascii"))

    def test_independent_private_pipe_and_mandatory_statuses(self):
        for strict, witness, policy, passed in [
                ("0", 0, 0, True), ("1", 0, 0, True), ("1", 1, 0, False),
                ("1", 2, 0, False), ("0", 0, 1, False), ("1", 0, 2, False),
                ("1", 125, 125, False), ("2", 0, 0, False), ("", 0, 0, False)]:
            with self.subTest(strict=strict, witness=witness, policy=policy):
                res = self.call("Protected V2 admission", STUB, {
                    "STRICT_RC": strict, "W_EXIT": str(witness), "P_EXIT": str(policy),
                    "SEALED_IMAGE": "image-input", "POLICY_IMAGE": "image-policy", "PUBLIC_BASE": "base",
                    "GITHUB_SHA": "head", "PUBLIC_RUN": "23", "GITHUB_RUN_ID": "54",
                    "PUBLIC_MANIFEST": "digest", "GITHUB_REPOSITORY_ID": "100",
                })
                self.assertIs(res.returncode == 0, passed)
                self.assertEqual((res.stdout, res.stderr), ("", ""))


if __name__ == "__main__":
    unittest.main()
