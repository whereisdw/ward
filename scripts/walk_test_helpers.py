"""Shared helpers and timeout budgets for scripts/walk offline unit tests."""
from collections.abc import Callable, Iterable
import importlib.machinery
import importlib.util
import math
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
WALK_SCRIPT = ROOT / "scripts" / "walk"
DEFAULT_TEST_TIMEOUT = 60.0
DEFAULT_WAIT_TIMEOUT = 30.0
GRANDCHILD_SLEEP_MULTIPLIER = 4.0
MIN_GRANDCHILD_SLEEP = 120.0
TEST_TIMEOUT_ENV_CASES: tuple[tuple[str | None, float], ...] = (
    (None, DEFAULT_TEST_TIMEOUT),
    ("", DEFAULT_TEST_TIMEOUT),
    ("   ", DEFAULT_TEST_TIMEOUT),
    ("0", DEFAULT_TEST_TIMEOUT),
    ("-1", DEFAULT_TEST_TIMEOUT),
    ("-10.5", DEFAULT_TEST_TIMEOUT),
    ("not-a-number", DEFAULT_TEST_TIMEOUT),
    ("nan", DEFAULT_TEST_TIMEOUT),
    ("inf", DEFAULT_TEST_TIMEOUT),
    ("-inf", DEFAULT_TEST_TIMEOUT),
    ("0.5", 0.5),
    (" 45 ", 45.0),
    ("90.5", 90.5),
)

_WALK_MOD = None


def load_walk_module():
    global _WALK_MOD
    if _WALK_MOD is None:
        prev = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            loader = importlib.machinery.SourceFileLoader("ward_walk_shared_mod", str(WALK_SCRIPT))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            assert spec is not None
            mod = importlib.util.module_from_spec(spec)
            loader.exec_module(mod)
            _WALK_MOD = mod
        finally:
            sys.dont_write_bytecode = prev
    return _WALK_MOD


def test_timeout() -> float:
    return load_walk_module()._positive_float_env("WARD_WALK_TEST_TIMEOUT", DEFAULT_TEST_TIMEOUT)


def wait_timeout() -> float:
    return load_walk_module()._positive_float_env("WARD_WALK_WAIT_TIMEOUT", DEFAULT_WAIT_TIMEOUT)


def grandchild_sleep_seconds(wait_budget: float | None = None) -> float:
    budget = wait_timeout() if wait_budget is None else wait_budget
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError(f"wait_budget must be a positive finite number: {budget!r}")
    return max(budget * GRANDCHILD_SLEEP_MULTIPLIER, MIN_GRANDCHILD_SLEEP)


def assert_subprocess_uses_test_timeout(
    case: unittest.TestCase,
    invoke: Callable[[], object],
    *,
    cases: Iterable[tuple[str | None, float]] = TEST_TIMEOUT_ENV_CASES,
) -> None:
    """Assert `invoke()` forwards WARD_WALK_TEST_TIMEOUT (via test_timeout()) to subprocess.run."""
    old = os.environ.get("WARD_WALK_TEST_TIMEOUT")
    try:
        for raw, expected in cases:
            with case.subTest(raw=raw):
                if raw is None:
                    os.environ.pop("WARD_WALK_TEST_TIMEOUT", None)
                else:
                    os.environ["WARD_WALK_TEST_TIMEOUT"] = raw
                fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
                with mock.patch.object(subprocess, "run", return_value=fake_proc) as mocked_run:
                    invoke()
                case.assertEqual(mocked_run.call_count, 1)
                case.assertEqual(mocked_run.call_args.kwargs.get("timeout"), expected)
    finally:
        if old is None:
            os.environ.pop("WARD_WALK_TEST_TIMEOUT", None)
        else:
            os.environ["WARD_WALK_TEST_TIMEOUT"] = old
