#!/usr/bin/env python3
"""The walk's Scanning line limit follows elapsed time, not a fixed line count."""
import importlib.machinery
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_walk():
    loader = importlib.machinery.SourceFileLoader("ward_walk_rate", str(ROOT / "scripts" / "walk"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class WalkScanRateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.walk = _load_walk()

    def test_interval_matches_product_source(self) -> None:
        source = (ROOT / "src" / "main.rs").read_text(encoding="utf-8")
        m = re.search(r"^const NON_TTY_PROGRESS_INTERVAL_MS: u64 = ([\d_]+);", source, re.MULTILINE)
        self.assertIsNotNone(m, msg="NON_TTY_PROGRESS_INTERVAL_MS not found in src/main.rs")
        self.assertEqual(self.walk.NON_TTY_PROGRESS_INTERVAL_MS, int(m.group(1)))

    def test_slow_walk_at_product_rate_passes(self) -> None:
        # 2026-12-25 measurement: a 31s run with 16 lines is the product behaving as designed.
        self.assertLessEqual(16, self.walk.scanning_line_limit(31_000))
        self.assertEqual(self.walk.scanning_line_limit(31_000), 17)

    def test_burst_in_a_fast_walk_fails(self) -> None:
        self.assertEqual(self.walk.scanning_line_limit(1_000), 2)
        self.assertGreater(11, self.walk.scanning_line_limit(1_000))

    def test_environment_override_wins(self) -> None:
        self.assertEqual(self.walk.scanning_line_limit(31_000, "3"), 3)
        self.assertEqual(self.walk.scanning_line_limit(1_000, "40"), 40)
        self.assertEqual(self.walk.scanning_line_limit(1_000, "0"), 0)


if __name__ == "__main__":
    unittest.main()
