#!/usr/bin/env python3
"""Offline tests for scripts/pack-pypi and .github/workflows/pypi.yml."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import pathlib
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACK_SCRIPT = ROOT / "scripts" / "pack-pypi"
WORKFLOW_YML = ROOT / ".github" / "workflows" / "pypi.yml"
CARGO_TOML = ROOT / "Cargo.toml"
README_MD = ROOT / "README.md"
WHEEL_TAG = "py3-none-macosx_11_0_arm64"


def _load_cargo_pkg() -> dict[str, object]:
    return tomllib.loads(CARGO_TOML.read_text(encoding="utf-8"))["package"]


def _make_fake_binary(path: pathlib.Path, version_str: str) -> pathlib.Path:
    script = f"#!/bin/sh\nif [ \"${{1:-}}\" = \"--version\" ]; then\n  echo \"ward {version_str}\"\n  exit 0\nfi\necho \"ok\"\n"
    path.write_text(script, encoding="utf-8")
    os.chmod(path, 0o755)
    return path


def _make_release_dir(base_dir: pathlib.Path, binary_path: pathlib.Path, corrupt_sha: bool = False) -> pathlib.Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    tar_path = base_dir / "ward-darwin-arm64.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(binary_path, arcname="ward")
    digest = hashlib.sha256(tar_path.read_bytes()).hexdigest()
    if corrupt_sha:
        digest = ("0" if digest[0] != "0" else "1") + digest[1:]
    (base_dir / "ward-darwin-arm64.tar.gz.sha256").write_text(
        f"{digest}  ward-darwin-arm64.tar.gz\n",
        encoding="utf-8",
    )
    return base_dir


class PackPypiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pkg = _load_cargo_pkg()
        self.version = str(self.pkg["version"])
        self.dist_name = re.sub(r"[-_.]+", "_", str(self.pkg["name"])).lower()
        self.expected_wheel_name = f"{self.dist_name}-{self.version}-{WHEEL_TAG}.whl"

    def _run_pack(
        self,
        *args: str,
        cwd: pathlib.Path | None = None,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PACK_SCRIPT), *args],
            cwd=str(cwd or ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_wheel_entries_permissions_metadata_and_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-pack-test-") as td:
            tmp = pathlib.Path(td)
            fake_bin = _make_fake_binary(tmp / "ward", self.version)
            out_dir = tmp / "out"

            res = self._run_pack("--binary", str(fake_bin), "--out", str(out_dir))
            self.assertEqual(res.returncode, 0, msg=res.stderr)

            wheel_path = out_dir / self.expected_wheel_name
            self.assertTrue(wheel_path.is_file(), msg=f"expected wheel at {wheel_path}")
            self.assertEqual(pathlib.Path(res.stdout.strip()).resolve(), wheel_path.resolve())
            self.assertEqual(
                stat.S_IMODE(wheel_path.stat().st_mode),
                0o644,
                msg="wheel file must be world-readable (0644), not mkstemp 0600",
            )

            data_prefix = f"{self.dist_name}-{self.version}.data/scripts"
            dist_info = f"{self.dist_name}-{self.version}.dist-info"
            bin_bytes = fake_bin.read_bytes()

            with zipfile.ZipFile(wheel_path, "r") as zf:
                names = zf.namelist()
                self.assertIn(f"{data_prefix}/ward", names)
                self.assertIn(f"{data_prefix}/ward-audit", names)
                self.assertIn(f"{dist_info}/METADATA", names)
                self.assertIn(f"{dist_info}/WHEEL", names)
                self.assertIn(f"{dist_info}/RECORD", names)

                # Both script binaries have exact bytes and 0755 Unix permissions
                for script_name in (f"{data_prefix}/ward", f"{data_prefix}/ward-audit"):
                    info = zf.getinfo(script_name)
                    self.assertEqual(info.create_system, 3, msg=f"{script_name} must use Unix create_system")
                    self.assertEqual((info.external_attr >> 16) & 0o777, 0o755, msg=f"{script_name} must be 0755")
                    self.assertEqual(zf.read(script_name), bin_bytes)

                # METADATA pulls from Cargo.toml + README.md with absolute PyPI links
                metadata = zf.read(f"{dist_info}/METADATA").decode("utf-8")
                repo_url = str(self.pkg['repository']).rstrip("/")
                self.assertIn(f"Name: {self.pkg['name']}\n", metadata)
                self.assertIn(f"Version: {self.version}\n", metadata)
                self.assertIn(f"Summary: {' '.join(str(self.pkg['description']).split())}\n", metadata)
                self.assertIn(f"License: {self.pkg['license']}\n", metadata)
                self.assertIn(f"Project-URL: Repository, {repo_url}\n", metadata)
                self.assertIn("Description-Content-Type: text/markdown\n", metadata)

                long_desc = metadata.split("\n\n", 1)[1]
                raw_prefix = repo_url.replace("://github.com/", "://raw.githubusercontent.com/") + f"/v{self.version}"
                self.assertIn(f"({raw_prefix}/docs/og-card.png)", long_desc)
                self.assertIn(f"({repo_url}/blob/v{self.version}/src/main.rs)", long_desc)
                self.assertIn(f"({repo_url}#install-apple-silicon-macos)", long_desc)
                self.assertIn(f"({repo_url}#claude-code-plugin)", long_desc)

                # Zero relative Markdown links/images remain outside fenced code blocks
                in_fence = False
                for line in long_desc.splitlines():
                    if re.match(r"^\s*(`{3,}|~{3,})", line):
                        in_fence = not in_fence
                        continue
                    if in_fence:
                        continue
                    for target in re.findall(r"!?\[[^\]]*\]\(([^)\s]+)", line):
                        self.assertRegex(
                            target,
                            r"^(?:https?://|mailto:)",
                            msg=f"relative link left in METADATA long description: {target!r}",
                        )

                # WHEEL tag matches macOS arm64 platform wheel
                wheel_meta = zf.read(f"{dist_info}/WHEEL").decode("utf-8")
                self.assertIn("Root-Is-Purelib: false\n", wheel_meta)
                self.assertIn(f"Tag: {WHEEL_TAG}\n", wheel_meta)

                # RECORD hashes and sizes match every archive member
                record_name = f"{dist_info}/RECORD"
                rows = list(csv.reader(io.StringIO(zf.read(record_name).decode("utf-8"))))
                self.assertEqual(len(rows), len(names))
                record_map = {r[0]: (r[1], r[2]) for r in rows}
                self.assertEqual(set(record_map.keys()), set(names))
                self.assertEqual(record_map[record_name], ("", ""))

                for member in names:
                    if member == record_name:
                        continue
                    data = zf.read(member)
                    expected_digest = (
                        "sha256="
                        + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
                    )
                    self.assertEqual(record_map[member], (expected_digest, str(len(data))))

    def test_wheel_is_byte_for_byte_reproducible(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-pack-repro-") as td:
            tmp = pathlib.Path(td)
            fake_bin = _make_fake_binary(tmp / "ward", self.version)
            out_a = tmp / "a"
            out_b = tmp / "b"

            res_a = self._run_pack("--binary", str(fake_bin), "--out", str(out_a))
            res_b = self._run_pack("--binary", str(fake_bin), "--out", str(out_b))
            self.assertEqual(res_a.returncode, 0, msg=res_a.stderr)
            self.assertEqual(res_b.returncode, 0, msg=res_b.stderr)

            bytes_a = (out_a / self.expected_wheel_name).read_bytes()
            bytes_b = (out_b / self.expected_wheel_name).read_bytes()
            self.assertEqual(bytes_a, bytes_b)

    def test_rejects_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-pack-ver-") as td:
            tmp = pathlib.Path(td)
            wrong_bin = _make_fake_binary(tmp / "ward", "0.0.1")
            out_dir = tmp / "out"

            res = self._run_pack("--binary", str(wrong_bin), "--out", str(out_dir))
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("version mismatch", res.stderr.lower())
            self.assertFalse((out_dir / self.expected_wheel_name).exists())

    def test_release_download_verifies_sha256_and_rejects_mismatch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-pack-rel-") as td:
            tmp = pathlib.Path(td)
            fake_bin = _make_fake_binary(tmp / "ward", self.version)

            good_rel = _make_release_dir(tmp / "rel-good", fake_bin, corrupt_sha=False)
            good_out = tmp / "out-good"
            res_ok = self._run_pack("--release-base-url", good_rel.as_uri(), "--out", str(good_out))
            self.assertEqual(res_ok.returncode, 0, msg=res_ok.stderr)
            wheel_path = good_out / self.expected_wheel_name
            self.assertTrue(wheel_path.is_file())
            with zipfile.ZipFile(wheel_path, "r") as zf:
                self.assertEqual(
                    zf.read(f"{self.dist_name}-{self.version}.data/scripts/ward"),
                    fake_bin.read_bytes(),
                )

            bad_rel = _make_release_dir(tmp / "rel-bad", fake_bin, corrupt_sha=True)
            bad_out = tmp / "out-bad"
            res_bad = self._run_pack("--release-base-url", bad_rel.as_uri(), "--out", str(bad_out))
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("sha256 mismatch", res_bad.stderr.lower())
            self.assertFalse((bad_out / self.expected_wheel_name).exists())

    def test_workflow_dispatch_only_split_jobs_trusted_publishing_pinned_sha(self) -> None:
        self.assertTrue(WORKFLOW_YML.is_file(), msg="missing .github/workflows/pypi.yml")
        text = WORKFLOW_YML.read_text(encoding="utf-8")

        # workflow_dispatch only (no push/release/pull_request triggers)
        self.assertRegex(text, r"(?m)^on:\s*\n\s+workflow_dispatch:")
        for forbidden_trigger in ("push:", "pull_request:", "release:", "schedule:"):
            self.assertNotIn(forbidden_trigger, text)

        # Split build & publish jobs, id-token: write only on publish job
        self.assertRegex(text, r"(?m)^  build:\s*$")
        self.assertRegex(text, r"(?m)^  publish:\s*$")
        self.assertRegex(text, r"(?m)^\s+needs:\s*build\s*$")
        self.assertEqual(len(re.findall(r"id-token:\s*write", text)), 1)
        build_part, publish_part = text.split("  publish:", 1)
        self.assertNotIn("id-token: write", build_part)
        self.assertIn("id-token: write", publish_part)

        # Trusted Publishing pinned to full 40-char commit SHA, no secret tokens
        self.assertRegex(
            publish_part,
            r"uses:\s*pypa/gh-action-pypi-publish@[0-9a-f]{40}\b",
        )
        for forbidden_secret in ("PYPI_TOKEN", "TWINE_PASSWORD", "password:", "secrets."):
            self.assertNotIn(forbidden_secret, text)

        # Every action in the workflow is pinned to a full 40-char commit SHA
        for uses_ref in re.findall(r"uses:\s*([^\s#]+)", text):
            self.assertRegex(uses_ref, r"@[0-9a-f]{40}$", msg=f"unpinned action: {uses_ref}")

    def test_binary_path_variants_do_not_fall_back_to_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-pack-relbin-") as td:
            tmp = pathlib.Path(td)
            # PATH directory containing a ward binary with the *matching* Cargo version
            path_matching = tmp / "path-matching"
            path_matching.mkdir()
            _make_fake_binary(path_matching / "ward", self.version)
            env_matching_path = os.environ.copy()
            env_matching_path["PATH"] = f"{path_matching}{os.pathsep}{env_matching_path.get('PATH', '')}"

            # PATH directory containing a ward binary with the *wrong* version
            path_wrong = tmp / "path-wrong"
            path_wrong.mkdir()
            _make_fake_binary(path_wrong / "ward", "0.0.1")
            env_wrong_path = os.environ.copy()
            env_wrong_path["PATH"] = f"{path_wrong}{os.pathsep}{env_wrong_path.get('PATH', '')}"

            # Local binaries in cwd (tmp) and subdirectory
            _make_fake_binary(tmp / "ward", "0.0.1")
            sub = tmp / "sub"
            sub.mkdir()
            _make_fake_binary(sub / "ward", "0.0.1")
            (tmp / "ward-link").symlink_to(tmp / "ward")
            good_local = _make_fake_binary(tmp / "ward-ok", self.version)
            good_local.write_text(good_local.read_text(encoding="utf-8") + "# local-ok\n", encoding="utf-8")
            os.chmod(good_local, 0o755)

            cases = [
                ("dot-slash wrong vs matching PATH", "./ward", env_matching_path, False),
                ("bare filename wrong vs matching PATH", "ward", env_matching_path, False),
                ("subdir relative wrong vs matching PATH", "sub/ward", env_matching_path, False),
                ("parent-relative wrong vs matching PATH", f"../{tmp.name}/ward", env_matching_path, False),
                ("relative symlink wrong vs matching PATH", "./ward-link", env_matching_path, False),
                ("dot-slash matching vs wrong PATH", "./ward-ok", env_wrong_path, True),
            ]
            for idx, (label, bin_arg, env, expect_ok) in enumerate(cases):
                with self.subTest(case=label):
                    out_dir = tmp / f"out-{idx}"
                    res = self._run_pack("--binary", bin_arg, "--out", str(out_dir), cwd=tmp, env=env)
                    wheel_path = out_dir / self.expected_wheel_name
                    if expect_ok:
                        self.assertEqual(res.returncode, 0, msg=res.stderr)
                        self.assertTrue(wheel_path.is_file())
                        with zipfile.ZipFile(wheel_path, "r") as zf:
                            self.assertEqual(
                                zf.read(f"{self.dist_name}-{self.version}.data/scripts/ward"),
                                good_local.read_bytes(),
                            )
                    else:
                        self.assertNotEqual(res.returncode, 0, msg=f"{label} should have failed")
                        self.assertIn("version mismatch", res.stderr.lower())
                        self.assertFalse(wheel_path.exists())

    def test_rewrite_readme_links_handles_relative_cases_and_preserves_code_fences(self) -> None:
        import importlib.machinery
        import importlib.util

        loader = importlib.machinery.SourceFileLoader("pack_pypi_mod", str(PACK_SCRIPT))
        spec = importlib.util.spec_from_loader("pack_pypi_mod", loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        repo = str(self.pkg["repository"]).rstrip("/")
        ver = self.version
        raw = repo.replace("://github.com/", "://raw.githubusercontent.com/") + f"/v{ver}"
        ext_site = "https" + "://example.com/page"

        cases = [
            ("relative image", "![card](docs/og-card.png)", f"![card]({raw}/docs/og-card.png)"),
            ("dot-slash image with title", '![pic](./img/a.png "hi")', f'![pic]({raw}/img/a.png "hi")'),
            ("dot-slash dotfile image", "![icon](./.github/logo.png)", f"![icon]({raw}/.github/logo.png)"),
            ("relative file", "[`src/main.rs`](src/main.rs)", f"[`src/main.rs`]({repo}/blob/v{ver}/src/main.rs)"),
            ("dot-slash file with frag", "[fn](./src/main.rs#L10)", f"[fn]({repo}/blob/v{ver}/src/main.rs#L10)"),
            ("dot-slash dotfile link", "[plugin](./.claude-plugin/plugin.json)", f"[plugin]({repo}/blob/v{ver}/.claude-plugin/plugin.json)"),
            ("repeated dot-slash dotfile", "[ci](././.github/workflows/pypi.yml)", f"[ci]({repo}/blob/v{ver}/.github/workflows/pypi.yml)"),
            ("leading slash dotfile", "[meta](/.claude-plugin/x)", f"[meta]({repo}/blob/v{ver}/.claude-plugin/x)"),
            ("anchor link", "[Install](#install-apple-silicon-macos)", f"[Install]({repo}#install-apple-silicon-macos)"),
            ("ref-style def", "[code]: src/main.rs", f"[code]: {repo}/blob/v{ver}/src/main.rs"),
            ("absolute and mailto preserved", f"[ok]({ext_site}) [m](mailto:a@b.c)", f"[ok]({ext_site}) [m](mailto:a@b.c)"),
            ("code fence preserved", "```md\n![x](docs/a.png)\n[y](#z)\n```", "```md\n![x](docs/a.png)\n[y](#z)\n```"),
        ]
        for label, src, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(mod.rewrite_readme_links(src, repo, ver), expected)

    @staticmethod
    def _load_pack_module():
        import importlib.machinery
        import importlib.util

        loader = importlib.machinery.SourceFileLoader("pack_pypi_mod", str(PACK_SCRIPT))
        spec = importlib.util.spec_from_loader("pack_pypi_mod", loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod

    @staticmethod
    def _make_macho_arm64_bytes(payload: bytes) -> bytes:
        import struct

        return b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000C) + b"\x00" * 24 + payload

    def test_non_mac_host_passes_macho_arm64_and_rejects_wrong_format_or_version(self) -> None:
        import contextlib
        import struct
        from unittest import mock

        mod = self._load_pack_module()

        with (
            mock.patch.object(mod.platform, "system", return_value="Linux"),
            mock.patch.object(mod.platform, "machine", return_value="x86_64"),
            mock.patch.object(
                mod.subprocess,
                "run",
                side_effect=AssertionError("must not execute macOS binary on non-macOS host"),
            ),
        ):
            with tempfile.TemporaryDirectory(prefix="ward-pack-nonmac-") as td:
                tmp = pathlib.Path(td)

                # 1. Valid Mach-O 64-bit arm64 binary with matching Cargo.toml version -> passes
                good_bin = tmp / "ward-good"
                good_bytes = self._make_macho_arm64_bytes(f"ward {self.version}\x00".encode("ascii"))
                good_bin.write_bytes(good_bytes)
                good_out = tmp / "out-good"
                stderr_buf = io.StringIO()
                with contextlib.redirect_stderr(stderr_buf):
                    wheel_path = mod.build_wheel(good_bin, good_out, ROOT)
                self.assertTrue(wheel_path.is_file())
                self.assertIn("mach-o", stderr_buf.getvalue().lower())
                with zipfile.ZipFile(wheel_path, "r") as zf:
                    self.assertEqual(
                        zf.read(f"{self.dist_name}-{self.version}.data/scripts/ward"),
                        good_bytes,
                    )

                # 2. Non-Mach-O or non-arm64 binary -> fails even with matching version bytes
                wrong_format_cases = [
                    ("elf binary", b"\x7fELF\x02\x01\x01\x00" + f"ward {self.version}\x00".encode("ascii")),
                    (
                        "mach-o x86_64",
                        b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x01000007) + f"ward {self.version}\x00".encode("ascii"),
                    ),
                    ("shell script", f"#!/bin/sh\necho ward {self.version}\n".encode("ascii")),
                ]
                for idx, (label, data) in enumerate(wrong_format_cases):
                    with self.subTest(wrong_format=label):
                        bad_bin = tmp / f"ward-badfmt-{idx}"
                        bad_bin.write_bytes(data)
                        bad_out = tmp / f"out-badfmt-{idx}"
                        with self.assertRaisesRegex(RuntimeError, r"(?i)mach-o.*arm64"):
                            mod.build_wheel(bad_bin, bad_out, ROOT)
                        self.assertFalse((bad_out / self.expected_wheel_name).exists())

                # 3. Valid Mach-O 64-bit arm64 header with wrong or boundary-polluted version -> fails
                wrong_version_cases = [
                    ("different version", b"ward 0.0.1\x00"),
                    ("leading digit", f"ward 1{self.version}\x00".encode("ascii")),
                    ("trailing digit", f"ward {self.version}0\x00".encode("ascii")),
                    ("trailing dot", f"ward {self.version}.1\x00".encode("ascii")),
                    ("leading dot", f"ward .{self.version}\x00".encode("ascii")),
                ]
                for idx, (label, payload) in enumerate(wrong_version_cases):
                    with self.subTest(wrong_version=label):
                        bad_bin = tmp / f"ward-badver-{idx}"
                        bad_bin.write_bytes(self._make_macho_arm64_bytes(payload))
                        bad_out = tmp / f"out-badver-{idx}"
                        with self.assertRaisesRegex(RuntimeError, r"(?i)version mismatch"):
                            mod.build_wheel(bad_bin, bad_out, ROOT)
                        self.assertFalse((bad_out / self.expected_wheel_name).exists())

        # 4. pypi.yml must not use any macOS runner
        workflow_text = WORKFLOW_YML.read_text(encoding="utf-8")
        self.assertNotRegex(workflow_text, r"runs-on:\s*macos")
        build_part = workflow_text.split("  publish:", 1)[0]
        self.assertRegex(build_part, r"runs-on:\s*ubuntu-latest")


if __name__ == "__main__":
    unittest.main(verbosity=2)
