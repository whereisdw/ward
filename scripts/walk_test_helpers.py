"""Shared helpers and timeout budgets for scripts/walk offline unit tests."""
import importlib.machinery
import importlib.util
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WALK_SCRIPT = ROOT / "scripts" / "walk"
DEFAULT_TEST_TIMEOUT = 60.0
DEFAULT_WAIT_TIMEOUT = 30.0
GRANDCHILD_SLEEP_MULTIPLIER = 4.0
MIN_GRANDCHILD_SLEEP = 120.0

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
