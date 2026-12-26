#!/usr/bin/env python3
"""Offline tests validating GitHub Release notes template in scripts/release."""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RELEASE_SCRIPT = ROOT / "scripts" / "release"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
INSTALL_URL = f"{REPO_URL}/releases/latest/download/install.sh"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"


class ReleaseNotesTests(unittest.TestCase):
    def _extract_notes(self) -> str:
        self.assertTrue(RELEASE_SCRIPT.is_file(), msg=f"missing release script: {RELEASE_SCRIPT}")
        text = RELEASE_SCRIPT.read_text(encoding="utf-8")
        match = re.search(r"<<NOTES\n(.*?)\nNOTES(?:\n|$)", text, flags=re.DOTALL)
        self.assertIsNotNone(match, msg="missing <<NOTES ... NOTES heredoc in scripts/release")
        assert match is not None
        return match.group(1)

    def _render_notes_via_sh(self) -> str:
        raw_notes = self._extract_notes()
        res = subprocess.run(
            ["sh", "-c", f"cat <<NOTES\n{raw_notes}\nNOTES"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"heredoc expansion failed:\n{res.stderr}")
        return res.stdout

    def _run_release_offline(self, subject: str, body: str) -> tuple[subprocess.CompletedProcess[str], str, str, pathlib.Path]:
        real_git = shutil.which("git")
        self.assertIsNotNone(real_git, msg="git not found on PATH")
        assert real_git is not None

        tmp = tempfile.TemporaryDirectory(prefix="ward-release-notes-")
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        repo = root / "repo"
        fake_bin = root / "bin"
        repo.mkdir()
        fake_bin.mkdir()
        (repo / "scripts").mkdir()
        (repo / "target" / "release").mkdir(parents=True)

        calls_log = root / "calls.log"
        notes_out = root / "notes.txt"
        formula_b64 = root / "formula.b64"
        fp_count = root / "fp.count"

        (repo / ".gitignore").write_text("target/\ndist/\n", encoding="utf-8")
        (repo / "Cargo.toml").write_text('[package]\nname = "ward-audit"\nversion = "0.1.69"\n', encoding="utf-8")
        (repo / "install.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        shutil.copy2(RELEASE_SCRIPT, repo / "scripts" / "release")
        (repo / "scripts" / "release").chmod(0o755)

        ward_bin = repo / "target" / "release" / "ward"
        ward_bin.write_text("#!/bin/sh\necho 'ward 0.1.69'\n", encoding="utf-8")
        ward_bin.chmod(0o755)

        fp_script = repo / "scripts" / "ship-fingerprint"
        fp_script.write_text(
            "#!/bin/sh\n"
            f'if [ -f "{fp_count}" ]; then\n'
            '  echo "v0.1.69 aaaaaaaaaaaaaaaa 1111111111111111"\n'
            "else\n"
            f'  : > "{fp_count}"\n'
            '  echo "v0.1.68 0000000000000000 1111111111111111"\n'
            "fi\n",
            encoding="utf-8",
        )
        fp_script.chmod(0o755)

        try_install = repo / "scripts" / "try-install"
        try_install.write_text("#!/bin/sh\necho 'ward 0.1.69'\n", encoding="utf-8")
        try_install.chmod(0o755)

        fake_cargo = fake_bin / "cargo"
        fake_cargo.write_text(
            "#!/bin/sh\n"
            f'printf "cargo %s\\n" "$*" >> "{calls_log}"\n',
            encoding="utf-8",
        )
        fake_cargo.chmod(0o755)

        fake_git = fake_bin / "git"
        fake_git.write_text(
            "#!/bin/sh\n"
            'if [ "${1:-}" = "push" ]; then\n'
            f'  printf "git %s\\n" "$*" >> "{calls_log}"\n'
            "  exit 0\n"
            "fi\n"
            f'exec "{real_git}" "$@"\n',
            encoding="utf-8",
        )
        fake_git.chmod(0o755)

        fake_gh = fake_bin / "gh"
        fake_gh.write_text(
            "#!/bin/sh\n"
            f'printf "gh %s\\n" "$*" >> "{calls_log}"\n'
            'if [ "${1:-}" = "release" ] && [ "${2:-}" = "create" ]; then\n'
            f'  cat > "{notes_out}"\n'
            "  exit 0\n"
            "fi\n"
            'if [ "${1:-}" = "api" ]; then\n'
            '  case " $* " in\n'
            '    *" -X PUT "*)\n'
            '      for arg in "$@"; do\n'
            '        case "$arg" in\n'
            f'          content=*) printf "%s" "${{arg#content=}}" > "{formula_b64}" ;;\n'
            "        esac\n"
            "      done\n"
            "      exit 0 ;;\n"
            '    *" .sha "*)\n'
            '      echo "deadbeef"\n'
            "      exit 0 ;;\n"
            '    *" .content "*)\n'
            f'      cat "{formula_b64}"\n'
            "      exit 0 ;;\n"
            "  esac\n"
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        fake_gh.chmod(0o755)

        git_env = dict(
            os.environ,
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        subprocess.run([real_git, "init", "-q"], cwd=repo, env=git_env, check=True)
        subprocess.run([real_git, "add", "."], cwd=repo, env=git_env, check=True)
        commit_msg = f"{subject}\n\n{body}" if body else subject
        subprocess.run(
            [
                real_git,
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                "commit",
                "-q",
                "--no-verify",
                "-m",
                commit_msg,
            ],
            cwd=repo,
            env=git_env,
            check=True,
        )

        env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}")
        res = subprocess.run(
            ["sh", str(repo / "scripts" / "release")],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        notes = notes_out.read_text(encoding="utf-8") if notes_out.exists() else ""
        calls = calls_log.read_text(encoding="utf-8") if calls_log.exists() else ""
        return res, notes, calls, repo

    def test_release_script_is_valid_posix_shell(self) -> None:
        res = subprocess.run(["sh", "-n", str(RELEASE_SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=f"sh -n failed:\n{res.stderr}")

    def test_release_notes_include_all_install_methods_and_landing_link(self) -> None:
        notes = self._extract_notes()
        # Unquoted heredoc must escape all markdown backticks so sh does not evaluate them.
        self.assertNotRegex(notes, r"(?<!\\)`")

        rendered = self._render_notes_via_sh()
        self.assertIn(f"curl -fsSL {INSTALL_URL} | sh", rendered)
        self.assertIn("ward audit", rendered)
        self.assertIn("brew install whereisdw/ward/ward", rendered)
        self.assertIn("/plugin marketplace add whereisdw/ward", rendered)
        self.assertIn("/plugin install ward@ward", rendered)
        self.assertIn(f"`cargo install --git {REPO_URL}`", rendered)
        self.assertIn(PAGES_URL, rendered)

    def test_release_notes_include_daily_check_and_anonymous_share_guidance(self) -> None:
        rendered = self._render_notes_via_sh()
        self.assertIn("`ward audit --since-last`", rendered)
        self.assertIn("`ward audit --share`", rendered)
        matching_lines = [
            line for line in rendered.splitlines()
            if "--since-last" in line and "--share" in line
        ]
        self.assertEqual(
            len(matching_lines),
            1,
            msg="expected a single 1-line guidance entry covering both --since-last and --share",
        )

    def test_what_changed_section_filters_bullets_and_preserves_install_guide_bytes(self) -> None:
        body = "\n".join([
            "Summary paragraph that is not a bullet.",
            "- Mask multi-line PEM private keys before output.",
            "- Count commands chained after a single ampersand.",
            "- Internal: refresh local benchmark fixture.",
            "Plugin manifests: bumped to 0.1.69.",
            "Co-Authored-By: Test Bot <bot@example.com>",
        ])
        res, notes, calls, _ = self._run_release_offline("Release 0.1.69", body)
        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout}\nstderr={res.stderr}")
        self.assertIn("gh release create", calls)

        expected_prefix = (
            "## What changed\n\n"
            "- Mask multi-line PEM private keys before output.\n"
            "- Count commands chained after a single ampersand.\n\n"
        )
        expected_install = self._render_notes_via_sh()
        self.assertEqual(
            notes.encode("utf-8"),
            (expected_prefix + expected_install).encode("utf-8"),
            msg="What changed header/bullets or trailing install guide bytes drifted",
        )
        self.assertNotIn("Internal:", notes)
        self.assertNotIn("Plugin manifests", notes)
        self.assertNotIn("Co-Authored-By", notes)

    def test_missing_what_changed_bullets_aborts_before_cargo_test_and_push(self) -> None:
        for label, body in (
            ("empty body", ""),
            (
                "only internal and trailers",
                "\n".join([
                    "- Internal: bump version metadata.",
                    "-   ",
                    "Plugin manifests: synced.",
                    "Co-Authored-By: Test Bot <bot@example.com>",
                ]),
            ),
        ):
            with self.subTest(case=label):
                res, notes, calls, _ = self._run_release_offline("Release 0.1.69", body)
                self.assertNotEqual(res.returncode, 0, msg=f"expected non-zero exit for {label}")
                self.assertEqual(notes, "", msg="gh release create must not run when What changed is empty")
                self.assertEqual(len(res.stderr.strip().splitlines()), 1, msg=f"expected 1-line reason: {res.stderr!r}")
                self.assertNotIn("cargo", calls, msg=f"cargo ran before What changed check:\n{calls}")
                self.assertNotIn("git push", calls, msg=f"git push ran before What changed check:\n{calls}")

    def test_what_changed_preserves_backticks_and_dollar_signs_without_shell_eval(self) -> None:
        pwn_marker = "shell-eval-should-not-happen"
        line_backtick = f"- Fix `echo {pwn_marker}` handling in `ward audit --json` output."
        line_dollar = f"- Keep $HOME, $v, $(touch {pwn_marker}), and %s literal in previews."
        body = "\n".join([line_backtick, line_dollar])

        res, notes, _, repo = self._run_release_offline("Release 0.1.69", body)
        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout}\nstderr={res.stderr}")
        self.assertFalse((repo / pwn_marker).exists(), msg="command substitution inside commit body was executed")
        self.assertIn(line_backtick, notes)
        self.assertIn(line_dollar, notes)
        self.assertTrue(
            notes.endswith(self._render_notes_via_sh()),
            msg="trailing install guide must remain byte-for-byte identical",
        )

    def test_release_script_updates_dedicated_homebrew_ward_formula(self) -> None:
        text = RELEASE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("repos/whereisdw/homebrew-ward/contents/Formula/ward.rb", text)
        self.assertNotIn("whereisdw/homebrew-tap", text)

        match = re.search(r"<<FORMULA[^\n]*\n(.*?)\nFORMULA(?:\n|$)", text, flags=re.DOTALL)
        self.assertIsNotNone(match, msg="missing <<FORMULA ... FORMULA heredoc in scripts/release")
        assert match is not None
        raw_formula = match.group(1)

        res = subprocess.run(
            [
                "sh",
                "-c",
                f'repo_url="{REPO_URL}"; v=0.1.61; sha256=deadbeef; cat <<FORMULA\n{raw_formula}\nFORMULA',
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"formula heredoc expansion failed:\n{res.stderr}")
        rendered = res.stdout
        self.assertIn('class Ward < Formula', rendered)
        self.assertIn(f'homepage "{REPO_URL}"', rendered)
        self.assertIn(f'url "{REPO_URL}/releases/download/v0.1.61/ward-darwin-arm64.tar.gz"', rendered)
        self.assertIn('version "0.1.61"', rendered)
        self.assertIn('sha256 "deadbeef"', rendered)
        self.assertIn('depends_on arch: :arm64', rendered)
        self.assertIn('depends_on :macos', rendered)
        self.assertIn('shell_output("#{bin}/ward --version")', rendered)

    def test_offline_commit_ignores_global_gpgsign_and_hooks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-gpg-guard-") as td:
            td_path = pathlib.Path(td)
            hooks_dir = td_path / "hooks"
            hooks_dir.mkdir()
            pre_commit = hooks_dir / "pre-commit"
            pre_commit.write_text("#!/bin/sh\necho 'global hook must not run' >&2\nexit 1\n", encoding="utf-8")
            pre_commit.chmod(0o755)
            global_cfg = td_path / "gitconfig"
            global_cfg.write_text(
                "[commit]\n\tgpgsign = true\n"
                "[gpg]\n\tprogram = /usr/bin/false\n"
                f"[core]\n\thooksPath = {hooks_dir}\n",
                encoding="utf-8",
            )
            prev = os.environ.get("GIT_CONFIG_GLOBAL")
            os.environ["GIT_CONFIG_GLOBAL"] = str(global_cfg)
            try:
                res, notes, _, _ = self._run_release_offline(
                    "Release 0.1.69",
                    "- Isolate test commits from host GPG signing and global hooks.",
                )
            finally:
                if prev is None:
                    os.environ.pop("GIT_CONFIG_GLOBAL", None)
                else:
                    os.environ["GIT_CONFIG_GLOBAL"] = prev
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout}\nstderr={res.stderr}")
            self.assertIn("Isolate test commits from host GPG signing and global hooks.", notes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
