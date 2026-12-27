#!/usr/bin/env python3
"""Offline tests verifying install.sh emits immediate stderr progress stages."""
from collections.abc import Callable
import hashlib
import os
import pathlib
import selectors
import stat
import subprocess
import tarfile
import tempfile
import time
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
    timeout: float = 60.0,
    on_stderr: Callable[[str], None] | None = None,
) -> tuple[int, str, str, int | None]:
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    assert proc.stdout is not None and proc.stderr is not None
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
    sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    first_err_ms: int | None = None
    deadline = t0 + timeout
    try:
        while sel.get_map():
            rem = deadline - time.monotonic()
            if rem <= 0:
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
                    if first_err_ms is None:
                        first_err_ms = int((time.monotonic() - t0) * 1000)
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
        first_err_ms,
    )


class InstallProgressTests(unittest.TestCase):
    def _prepare_mock_env(self, tmp: pathlib.Path, *, curl_gate: pathlib.Path | None = None) -> dict[str, str]:
        home = tmp / "home"
        home.mkdir()
        mock_bin = tmp / "mock-bin"
        mock_bin.mkdir()
        dist = tmp / "dist"
        dist.mkdir()

        fake_ward = _make_exec(
            dist / "ward",
            """#!/bin/sh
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
        gate_cmd = (
            f'while [ ! -f "{curl_gate}" ]; do sleep 0.02; done\n'
            if curl_gate is not None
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
  *) {gate_cmd}cp "{tarball}" "$out" ;;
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
            curl_gate = tmp / "curl.release"
            env = self._prepare_mock_env(tmp, curl_gate=curl_gate)
            saw_downloading_before_release = False

            def release_on_downloading(acc: str) -> None:
                nonlocal saw_downloading_before_release
                if not curl_gate.exists() and "downloading" in acc.lower():
                    saw_downloading_before_release = True
                    curl_gate.write_text("go\n", encoding="utf-8")

            rc, out, err, first_err_ms = _stream_run(
                ["/bin/sh", str(INSTALL_SH)], env, on_stderr=release_on_downloading
            )

            self.assertEqual(rc, 0, msg=f"out={out!r} err={err!r}")
            self.assertIsNotNone(first_err_ms, msg=f"expected stderr progress, got err={err!r}")
            self.assertTrue(
                saw_downloading_before_release,
                msg=f"expected 'Downloading' on stderr before mock curl was released: err={err!r}",
            )
            self.assertTrue(curl_gate.exists())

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
            rc, out, err, _ = _stream_run(["/bin/sh", str(INSTALL_SH)], env)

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

                    rc1, out1, err1, _ = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
                    self.assertEqual(rc1, 0, msg=f"out={out1!r} err={err1!r}")
                    self.assertNotIn("Add to PATH:", out1)
                    self.assertNotIn("Add to PATH:", err1)

                    rc_file = home / rc_name
                    self.assertTrue(rc_file.is_file(), msg=f"expected {rc_file} to be created")
                    lines1 = rc_file.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(lines1.count(export_line), 1, msg=f"unexpected rc content: {lines1!r}")

                    rc2, out2, err2, _ = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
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
                        timeout=60,
                    )
                    self.assertEqual(check.returncode, 0, msg=f"stderr={check.stderr!r}")
                    self.assertEqual(check.stdout.strip(), str(home / ".local/bin/ward"))

    def test_install_sh_prints_path_hint_and_next_steps_to_stderr(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-inst-next-") as td:
            tmp = pathlib.Path(td)
            env = self._prepare_mock_env(tmp)
            home = pathlib.Path(env["HOME"])
            env["SHELL"] = "/bin/zsh"
            env["WARD_SKIP_AUDIT"] = "1"
            path_parts = [p for p in env["PATH"].split(":") if p != str(home / ".local/bin")]
            env["PATH"] = ":".join(path_parts)

            rc, out, err, _ = _stream_run(["/bin/sh", str(INSTALL_SH)], env)
            self.assertEqual(rc, 0, msg=f"out={out!r} err={err!r}")
            self.assertIn("PATH updated in ~/.zshrc", err)
            self.assertIn("source ~/.zshrc", err)
            self.assertIn("ward audit --since-last", err)
            self.assertIn("ward audit --share | pbcopy", err)
            self.assertNotIn("Add to PATH:", err)
            self.assertNotIn("PATH updated", out)
            self.assertNotIn("--since-last", out)
            self.assertNotIn("--share", out)
            self.assertLess(err.index("Installing"), err.index("ward audit --since-last"))
            self.assertLess(err.index("ward audit --since-last"), err.index("ward audit --share | pbcopy"))

            # When ~/.local/bin is already in PATH, skip PATH reload hint but keep next-step lines.
            env_in_path = dict(env)
            env_in_path["PATH"] = f"{home / '.local/bin'}:{env['PATH']}"
            rc2, out2, err2, _ = _stream_run(["/bin/sh", str(INSTALL_SH)], env_in_path)
            self.assertEqual(rc2, 0, msg=f"out={out2!r} err={err2!r}")
            self.assertNotIn("PATH updated in", err2)
            self.assertIn("ward audit --since-last", err2)
            self.assertIn("ward audit --share | pbcopy", err2)
            self.assertNotIn("--since-last", out2)
            self.assertNotIn("--share", out2)

    def test_stream_run_barrier_and_timeout_contracts(self) -> None:
        """Table-driven regression for overload-safe timeout and deterministic stderr barrier."""
        import inspect

        cases = [
            "default_timeout_overload_safe",
            "barrier_releases_blocked_child",
            "barrier_handles_split_stderr_writes",
            "barrier_fires_before_child_finishes_stdout",
            "unreleased_child_raises_timeout_expired",
        ]
        for case in cases:
            with self.subTest(case=case):
                if case == "default_timeout_overload_safe":
                    default_timeout = inspect.signature(_stream_run).parameters["timeout"].default
                    self.assertGreaterEqual(
                        default_timeout,
                        60.0,
                        msg=f"_stream_run default timeout {default_timeout}s is too tight under host load",
                    )
                    continue

                with tempfile.TemporaryDirectory(prefix="ward-stream-reg-") as td:
                    gate = pathlib.Path(td) / "release.gate"
                    if case == "barrier_releases_blocked_child":
                        script = (
                            f'printf "Downloading ward...\\n" >&2; '
                            f'while [ ! -f "{gate}" ]; do sleep 0.02; done; '
                            f'printf "done\\n"'
                        )
                        released = False

                        def on_err(acc: str) -> None:
                            nonlocal released
                            if not released and "downloading" in acc.lower():
                                released = True
                                gate.write_text("go\n", encoding="utf-8")

                        rc, out, err, first_err_ms = _stream_run(
                            ["/bin/sh", "-c", script], dict(os.environ), timeout=10.0, on_stderr=on_err
                        )
                        self.assertEqual(rc, 0)
                        self.assertTrue(released)
                        self.assertIsNotNone(first_err_ms)
                        self.assertEqual(out.strip(), "done")
                        self.assertIn("Downloading", err)

                    elif case == "barrier_handles_split_stderr_writes":
                        script = (
                            f'printf "Down" >&2; sleep 0.03; printf "loading...\\n" >&2; '
                            f'while [ ! -f "{gate}" ]; do sleep 0.02; done; '
                            f'printf "ok\\n"'
                        )
                        released = False

                        def on_err_split(acc: str) -> None:
                            nonlocal released
                            if not released and "downloading" in acc.lower():
                                released = True
                                gate.write_text("go\n", encoding="utf-8")

                        rc, out, err, _ = _stream_run(
                            ["/bin/sh", "-c", script], dict(os.environ), timeout=10.0, on_stderr=on_err_split
                        )
                        self.assertEqual(rc, 0)
                        self.assertTrue(released)
                        self.assertEqual(out.strip(), "ok")
                        self.assertIn("Downloading", err)

                    elif case == "barrier_fires_before_child_finishes_stdout":
                        marker = pathlib.Path(td) / "after.marker"
                        script = (
                            f'printf "Downloading...\\n" >&2; '
                            f'while [ ! -f "{gate}" ]; do sleep 0.02; done; '
                            f'touch "{marker}"; '
                            f'printf "after-release\\n"'
                        )
                        saw_before_marker = False

                        def on_err_order(acc: str) -> None:
                            nonlocal saw_before_marker
                            if not gate.exists() and "downloading" in acc.lower():
                                saw_before_marker = not marker.exists()
                                gate.write_text("go\n", encoding="utf-8")

                        rc, out, _, _ = _stream_run(
                            ["/bin/sh", "-c", script], dict(os.environ), timeout=10.0, on_stderr=on_err_order
                        )
                        self.assertEqual(rc, 0)
                        self.assertTrue(saw_before_marker)
                        self.assertTrue(marker.exists())
                        self.assertEqual(out.strip(), "after-release")

                    elif case == "unreleased_child_raises_timeout_expired":
                        script = f'printf "waiting\\n" >&2; while [ ! -f "{gate}" ]; do sleep 0.05; done'
                        with self.assertRaises(subprocess.TimeoutExpired):
                            _stream_run(["/bin/sh", "-c", script], dict(os.environ), timeout=0.25)


if __name__ == "__main__":
    unittest.main(verbosity=2)
