#!/usr/bin/env python3
"""Offline tests verifying install.sh emits immediate stderr progress stages."""
import hashlib
import os
import pathlib
import selectors
import signal
import stat
import subprocess
import tarfile
import tempfile
import time
import typing
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
INSTALL_SH = ROOT / "install.sh"


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _stream_run(
    cmd: list[str],
    env: dict[str, str],
    timeout: float = 30.0,
    on_stderr: typing.Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        start_new_session=True,
    )
    assert proc.stdout is not None and proc.stderr is not None
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
    sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    deadline = t0 + timeout
    try:
        while sel.get_map():
            rem = deadline - time.monotonic()
            if rem <= 0:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    proc.kill()
                proc.wait()
                raise subprocess.TimeoutExpired(cmd, timeout)
            for key, _ in sel.select(timeout=min(rem, 0.1)):
                chunk = os.read(key.fd, 4096)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                if key.data == "stdout":
                    out_chunks.append(chunk)
                else:
                    err_chunks.append(chunk)
                    if on_stderr is not None:
                        on_stderr(b"".join(err_chunks).decode("utf-8", errors="replace"))
        rc = proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    finally:
        sel.close()
        proc.stdout.close()
        proc.stderr.close()
    return (
        rc,
        b"".join(out_chunks).decode("utf-8", errors="replace"),
        b"".join(err_chunks).decode("utf-8", errors="replace"),
    )


class InstallProgressTests(unittest.TestCase):
    def _prepare_mock_env(
        self,
        tmp: pathlib.Path,
        *,
        release_file: pathlib.Path | None = None,
    ) -> dict[str, str]:
        home = tmp / "home"
        home.mkdir()
        mock_bin = tmp / "mock-bin"
        mock_bin.mkdir()
        dist = tmp / "dist"
        dist.mkdir()

        fake_ward = _make_exec(
            dist / "ward",
            """#!/bin/sh
echo "Scanning 1 session logs..." >&2
echo "Read-only. Nothing left this Mac."
""",
        )
        tarball = dist / "ward-darwin-arm64.tar.gz"
        with tarfile.open(tarball, "w:gz") as tf:
            tf.add(fake_ward, arcname="ward")
        digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
        sha_file = dist / "ward-darwin-arm64.tar.gz.sha256"
        sha_file.write_text(f"{digest}  ward-darwin-arm64.tar.gz\n", encoding="utf-8")

        _make_exec(
            mock_bin / "uname",
            """#!/bin/sh
if [ "$1" = "-s" ]; then echo "Darwin"; else echo "arm64"; fi
""",
        )
        barrier_cmd = (
            f'while [ ! -f "{release_file}" ]; do sleep 0.02; done\n'
            if release_file is not None
            else ""
        )
        _make_exec(
            mock_bin / "curl",
            f"""#!/bin/sh
set -eu
url=""
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
case "$url" in
  *.sha256) cp "{sha_file}" "$out" ;;
  *) {barrier_cmd}cp "{tarball}" "$out" ;;
esac
""",
        )

        env = dict(os.environ)
        env["HOME"] = str(home)
        env["PATH"] = f"{mock_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}"
        return env

    def test_install_sh_emits_three_progress_stages_to_stderr_immediately(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-inst-prog-") as td:
            tmp = pathlib.Path(td)
            release_file = tmp / "curl-release"
            env = self._prepare_mock_env(tmp, release_file=release_file)
            err_at_release: str | None = None

            def _release_on_downloading(err_so_far: str) -> None:
                nonlocal err_at_release
                if err_at_release is None and "downloading" in err_so_far.lower():
                    err_at_release = err_so_far
                    release_file.write_text("go\n", encoding="utf-8")

            try:
                rc, out, err = _stream_run(
                    ["/bin/sh", str(INSTALL_SH)],
                    env,
                    on_stderr=_release_on_downloading,
                )
            finally:
                release_file.touch(exist_ok=True)

            self.assertEqual(rc, 0, msg=f"out={out!r} err={err!r}")
            self.assertIsNotNone(
                err_at_release,
                msg=f"expected Downloading on stderr to release mock curl barrier, got err={err!r}",
            )
            assert err_at_release is not None
            at_release_lower = err_at_release.lower()
            self.assertIn("downloading", at_release_lower)
            self.assertNotIn(
                "verifying checksum",
                at_release_lower,
                msg=f"checksum stage emitted before download barrier released: {err_at_release!r}",
            )
            self.assertNotIn(
                "installing",
                at_release_lower,
                msg=f"install stage emitted before download barrier released: {err_at_release!r}",
            )

            err_lower = err.lower()
            i_dl = err_lower.find("downloading")
            i_sum = err_lower.find("verifying checksum")
            i_inst = err_lower.find("installing")
            self.assertNotEqual(i_dl, -1, msg=f"missing download progress in stderr: {err!r}")
            self.assertNotEqual(i_sum, -1, msg=f"missing checksum progress in stderr: {err!r}")
            self.assertNotEqual(i_inst, -1, msg=f"missing install progress in stderr: {err!r}")
            self.assertLess(i_dl, i_sum)
            self.assertLess(i_sum, i_inst)

            self.assertIn("ward installed:", out)
            self.assertIn("Read-only. Nothing left this Mac.", out)

    def test_install_sh_keeps_stdout_clean_when_skip_audit_set(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-inst-skip-") as td:
            tmp = pathlib.Path(td)
            env = self._prepare_mock_env(tmp)
            env["WARD_SKIP_AUDIT"] = "1"
            rc, out, err = _stream_run(["/bin/sh", str(INSTALL_SH)], env)

            self.assertEqual(rc, 0, msg=f"out={out!r} err={err!r}")
            self.assertIn("ward installed:", out)
            self.assertNotIn("Downloading", out)
            self.assertNotIn("Verifying checksum", out)
            self.assertIn("Downloading", err)
            self.assertIn("Verifying checksum", err)
            self.assertIn("Installing", err)

    def test_install_sh_registers_path_idempotently_without_manual_prompt(self) -> None:
        export_line = 'export PATH="$HOME/.local/bin:$PATH"'
        cases = [
            ("/bin/zsh", ".zshrc"),
            ("/bin/bash", ".bash_profile"),
            ("/bin/sh", ".profile"),
        ]
        for shell_path, rc_name in cases:
            with self.subTest(shell=shell_path, rc=rc_name):
                with tempfile.TemporaryDirectory(prefix="ward-inst-path-") as td:
                    tmp = pathlib.Path(td)
                    env = self._prepare_mock_env(tmp)
                    home = pathlib.Path(env["HOME"])
                    env["SHELL"] = shell_path
                    env["WARD_SKIP_AUDIT"] = "1"
                    path_parts = [p for p in env["PATH"].split(":") if p != str(home / ".local/bin")]
                    env["PATH"] = ":".join(path_parts)

                    rc1, out1, err1 = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
                    self.assertEqual(rc1, 0, msg=f"out={out1!r} err={err1!r}")
                    self.assertNotIn("Add to PATH:", out1)
                    self.assertNotIn("Add to PATH:", err1)

                    rc_file = home / rc_name
                    self.assertTrue(rc_file.is_file(), msg=f"expected {rc_file} to be created")
                    lines1 = rc_file.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(lines1.count(export_line), 1, msg=f"unexpected rc content: {lines1!r}")

                    rc2, out2, err2 = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
                    self.assertEqual(rc2, 0, msg=f"out={out2!r} err={err2!r}")
                    self.assertNotIn("Add to PATH:", out2)
                    self.assertNotIn("Add to PATH:", err2)
                    lines2 = rc_file.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(lines2.count(export_line), 1, msg=f"duplicate PATH line: {lines2!r}")

                    check = subprocess.run(
                        ["/bin/sh", "-c", f'. "$HOME/{rc_name}" && command -v ward'],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    self.assertEqual(check.returncode, 0, msg=f"stderr={check.stderr!r}")
                    self.assertEqual(check.stdout.strip(), str(home / ".local/bin/ward"))

    def test_install_sh_prints_path_hint_and_next_steps_to_stderr(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-inst-next-") as td:
            tmp = pathlib.Path(td)
            env = self._prepare_mock_env(tmp)
            home = pathlib.Path(env["HOME"])
            env["SHELL"] = "/bin/zsh"
            env.pop("WARD_SKIP_AUDIT", None)
            path_parts = [p for p in env["PATH"].split(":") if p != str(home / ".local/bin")]
            env["PATH"] = ":".join(path_parts)

            # Default run: ward audit runs first, then Next/Share and PATH hint appear on stderr.
            rc, out, err = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
            self.assertEqual(rc, 0, msg=f"out={out!r} err={err!r}")
            self.assertIn("Read-only. Nothing left this Mac.", out)
            self.assertIn("PATH updated in ~/.zshrc", err)
            self.assertIn("source ~/.zshrc", err)
            self.assertIn("Next — daily delta check: ward audit --since-last", err)
            self.assertIn("Share — anonymous 5-line summary (no paths or secrets): ward audit --share | pbcopy", err)
            self.assertNotIn("Add to PATH:", err)
            self.assertNotIn("PATH updated", out)
            self.assertNotIn("--since-last", out)
            self.assertNotIn("--share", out)
            self.assertLess(err.index("Installing"), err.index("Scanning 1 session logs..."))
            self.assertLess(err.index("Scanning 1 session logs..."), err.index("Next — daily delta check"))
            self.assertLess(err.index("Next — daily delta check"), err.index("Share — anonymous 5-line summary"))

            # When ~/.local/bin is already in PATH (default run), skip PATH reload hint but keep Next/Share after audit.
            env_in_path = dict(env)
            env_in_path["PATH"] = f"{home / '.local/bin'}:{env['PATH']}"
            rc2, out2, err2 = _stream_run(["/bin/sh", str(INSTALL_SH)], env_in_path)
            self.assertEqual(rc2, 0, msg=f"out={out2!r} err={err2!r}")
            self.assertIn("Read-only. Nothing left this Mac.", out2)
            self.assertNotIn("PATH updated in", err2)
            self.assertIn("Next — daily delta check: ward audit --since-last", err2)
            self.assertIn("Share — anonymous 5-line summary (no paths or secrets): ward audit --share | pbcopy", err2)
            self.assertNotIn("--since-last", out2)
            self.assertNotIn("--share", out2)
            self.assertLess(err2.index("Scanning 1 session logs..."), err2.index("Next — daily delta check"))

            # WARD_SKIP_AUDIT=1: omit Next/Share from stderr so wait-screen progress stays clean.
            env_skip = dict(env)
            env_skip["WARD_SKIP_AUDIT"] = "1"
            rc3, out3, err3 = _stream_run(["/bin/sh", str(INSTALL_SH)], env_skip)
            self.assertEqual(rc3, 0, msg=f"out={out3!r} err={err3!r}")
            self.assertIn("PATH updated in ~/.zshrc", err3)
            self.assertNotIn("Next — daily delta check", err3)
            self.assertNotIn("ward audit --since-last", err3)
            self.assertNotIn("Share — anonymous 5-line summary", err3)
            self.assertNotIn("ward audit --share | pbcopy", err3)
            self.assertNotIn("--since-last", out3)
            self.assertNotIn("--share", out3)

    def test_release_script_copies_install_sh_verbatim_and_skip_audit_table(self) -> None:
        release_sh = (ROOT / "scripts" / "release").read_text(encoding="utf-8")
        self.assertIn('out=dist; rm -rf "$out"; mkdir -p "$out"', release_sh)
        self.assertIn('cp install.sh "$out/install.sh"', release_sh)

        cases = [
            ("default_unset_path_missing", None, False, True, True),
            ("default_zero_path_missing", "0", False, True, True),
            ("default_empty_path_present", "", True, True, False),
            ("default_false_path_present", "false", True, True, False),
            ("skip_audit_1_path_missing", "1", False, False, True),
            ("skip_audit_1_path_present", "1", True, False, False),
        ]
        for label, skip_val, in_path, expect_audit_and_next, expect_path_hint in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-inst-tbl-{label}-") as td:
                    tmp = pathlib.Path(td)
                    env = self._prepare_mock_env(tmp)
                    home = pathlib.Path(env["HOME"])
                    env["SHELL"] = "/bin/zsh"
                    if skip_val is None:
                        env.pop("WARD_SKIP_AUDIT", None)
                    else:
                        env["WARD_SKIP_AUDIT"] = skip_val
                    path_parts = [p for p in env["PATH"].split(":") if p != str(home / ".local/bin")]
                    if in_path:
                        env["PATH"] = f"{home / '.local/bin'}:{':'.join(path_parts)}"
                    else:
                        env["PATH"] = ":".join(path_parts)

                    rc, out, err = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
                    self.assertEqual(rc, 0, msg=f"case={label} out={out!r} err={err!r}")
                    self.assertNotIn("--since-last", out)
                    self.assertNotIn("--share", out)
                    if expect_path_hint:
                        self.assertIn("PATH updated in ~/.zshrc", err)
                    else:
                        self.assertNotIn("PATH updated in", err)
                    if expect_audit_and_next:
                        self.assertIn("Read-only. Nothing left this Mac.", out)
                        self.assertIn("Next — daily delta check: ward audit --since-last", err)
                        self.assertIn("Share — anonymous 5-line summary (no paths or secrets): ward audit --share | pbcopy", err)
                        self.assertLess(err.index("Scanning 1 session logs..."), err.index("Next — daily delta check"))
                        self.assertLess(err.index("Next — daily delta check"), err.index("Share — anonymous 5-line summary"))
                    else:
                        self.assertNotIn("Read-only. Nothing left this Mac.", out)
                        self.assertNotIn("Next — daily delta check", err)
                        self.assertNotIn("ward audit --since-last", err)
                        self.assertNotIn("Share — anonymous 5-line summary", err)
                        self.assertNotIn("ward audit --share | pbcopy", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
