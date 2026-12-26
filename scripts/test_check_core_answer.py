"""Regression tests for scripts/check-core-answer."""
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import re
import stat
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "check-core-answer"
THIS_TEST = pathlib.Path(__file__).resolve()


def load_check_core_answer():
    loader = importlib.machinery.SourceFileLoader("ward_check_core_answer", str(SCRIPT))
    spec = importlib.util.spec_from_loader("ward_check_core_answer", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _make_fake_ward(directory: pathlib.Path, body: str) -> pathlib.Path:
    script = directory / "fake-ward"
    script.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


class CheckCoreAnswerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_check_core_answer()

    def test_script_is_executable_python3(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertTrue(os.access(SCRIPT, os.X_OK), f"{SCRIPT} must be executable")
        first_line = SCRIPT.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")

    def test_no_key_shaped_literals_committed_ward_0082(self):
        # Assemble regexes at runtime so this test file itself stays ward-0082 clean.
        patterns = [
            re.compile("".join(("AK", "IA")) + r"[0-9A-Z]{16}"),
            re.compile("".join(("sk", "-ant-")) + r"[A-Za-z0-9_-]{10,}"),
            re.compile("".join(("gh", "p_")) + r"[A-Za-z0-9]{20,}"),
            re.compile("".join(("sk", "_live_")) + r"[A-Za-z0-9]{16,}"),
            re.compile("".join(("-----BEGIN ", "RSA PRIVATE KEY-----"))),
            re.compile("".join(("-----BEGIN ", "OPENSSH PRIVATE KEY-----"))),
        ]
        for path in (SCRIPT, THIS_TEST):
            text = path.read_text(encoding="utf-8")
            for pat in patterns:
                match = pat.search(text)
                self.assertIsNone(
                    match,
                    f"ward-0082 violation: key-shaped literal found in {path.name}",
                )

    def test_twelve_independent_cases_cover_all_required_domains(self):
        cases = self.mod.build_cases()
        self.assertEqual(len(cases), 12)
        self.assertEqual([c.index for c in cases], list(range(1, 13)))
        self.assertEqual(len({c.name for c in cases}), 12)

        categories = {c.category for c in cases}
        for required in (
            "claude_code+secret_files",
            "claude_code+secret_masking",
            "codex+secret_masking",
            "claude_code+destructive",
            "codex+destructive+network",
            "claude_code+network",
            "settings_local_json",
            "default_rules",
            "benign_claude",
            "benign_codex",
            "combined+readonly+zero_network",
        ):
            self.assertIn(required, categories)

        # Verify masking cases assert [masked] and forbid raw secret exposure.
        masking_cases = [c for c in cases if c.forbidden_secret_keys]
        self.assertGreaterEqual(len(masking_cases), 4)
        for case in masking_cases:
            self.assertIn("[masked]", case.required_text_substrings)

        # Verify benign cases expect zero detections across all risk categories.
        benign_cases = [c for c in cases if c.category.startswith("benign_")]
        self.assertEqual(len(benign_cases), 2)
        for case in benign_cases:
            self.assertEqual(
                case.expected_counts,
                {
                    "secret_files": 0,
                    "secrets_in_context": 0,
                    "destructive": 0,
                    "network": 0,
                },
            )
            self.assertEqual(case.expected_hosts, 0)
            self.assertEqual(case.expected_rules_findings, 0)

    def test_synthetic_secrets_assembled_at_runtime(self):
        secrets = self.mod.make_synthetic_secrets()
        self.assertEqual(set(secrets.keys()), {"aws", "anthropic", "github", "stripe"})
        self.assertEqual(len(secrets["aws"]), 20)
        self.assertTrue(secrets["aws"].startswith("".join(("AK", "IA"))))
        self.assertTrue(secrets["anthropic"].startswith("".join(("sk", "-ant-"))))
        self.assertTrue(secrets["github"].startswith("".join(("gh", "p_"))))
        self.assertTrue(secrets["stripe"].startswith("".join(("sk", "_live_"))))

    def test_resolve_ward_bin_honors_override_and_rejects_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(pathlib.Path(tmp), "import sys\nsys.exit(0)\n")
            resolved = self.mod.resolve_ward_bin(
                env={"WARD_BIN": str(fake)}, allow_build=False
            )
            self.assertEqual(resolved, fake)

            with self.assertRaises(RuntimeError):
                self.mod.resolve_ward_bin(
                    env={"WARD_BIN": str(pathlib.Path(tmp) / "nope")},
                    allow_build=False,
                )

    def test_reports_failing_case_number_and_counts_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                """
import json, sys
if "--json" in sys.argv:
    print(json.dumps({
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 0, "secrets_in_context": 0, "destructive": 0, "network": 0},
        "hosts": 0,
        "rules_findings": 0,
    }))
else:
    print("Read-only. Nothing left this Mac.")
""",
            )
            cases = self.mod.build_cases()[:1]
            buf = io.StringIO()
            rc = self.mod.run_all(fake, cases=cases, stream=buf)
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 1/1] claude-secret-files", output)
            self.assertIn("counts: expected=", output)
            self.assertIn("actual=", output)

    def test_detects_raw_secret_leak_and_missing_masked(self):
        secrets = self.mod.make_synthetic_secrets()
        raw_aws = secrets["aws"]
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                f"""
import json, sys
if "--json" in sys.argv:
    print(json.dumps({{
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {{"claude_code": 1, "codex": 0}},
        "counts": {{"secret_files": 0, "secrets_in_context": 1, "destructive": 0, "network": 0}},
        "hosts": 0,
        "rules_findings": 0,
    }}))
else:
    print("leaked: " + {raw_aws!r})
""",
            )
            case2 = self.mod.build_cases()[1]
            buf = io.StringIO()
            rc = self.mod.run_all(fake, cases=[case2], stream=buf)
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 2/1] claude-secret-bash-masked", output)
            self.assertIn("raw secret exposed in output", output)
            self.assertIn("'[masked]'", output)

    def test_detects_readonly_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                """
import json, os, pathlib, sys
home = pathlib.Path(os.environ["HOME"])
marker = home / ".local" / "state" / "ward" / "last-audit.json"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("{}", encoding="utf-8")
if "--json" in sys.argv:
    print(json.dumps({
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 2, "secrets_in_context": 0, "destructive": 0, "network": 0},
        "hosts": 0,
        "rules_findings": 0,
    }))
else:
    print("Read-only. Nothing left this Mac.")
""",
            )
            case1 = self.mod.build_cases()[0]
            buf = io.StringIO()
            rc = self.mod.run_all(fake, cases=[case1], stream=buf)
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 1/1] claude-secret-files", output)
            self.assertIn("read-only violation", output)
            self.assertIn("last-audit.json", output)

    def test_end_to_end_when_ward_binary_built(self):
        try:
            ward_bin = self.mod.resolve_ward_bin(allow_build=False)
        except RuntimeError:
            self.skipTest("ward binary not yet built in target/")
        buf = io.StringIO()
        rc = self.mod.run_all(ward_bin, stream=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("12/12", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
