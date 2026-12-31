"""Shared solutions. Each recovery mode of the example case is solved once per test session."""
import logging
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))                        # test the code next to these tests, not an installed copy

from lvtraj import config
from lvtraj.problem import Mission

CASE = ROOT / "configs/generic_rtls.xml"
MODES = ("expendable", "downrange", "rtls")


def quiet_mission(overrides=None):
    return Mission(config.load(CASE, overrides or {}))


def solve(overrides=None, warm=None):
    return quiet_mission(overrides).solve(warm=warm)


@pytest.fixture(scope="session")
def solutions():
    """Solve on first use. A failure is kept as well, otherwise every test would wait for it again."""
    cache = {}

    def get(mode):
        if mode not in cache:
            try:
                cache[mode] = solve({"recovery/mode": mode})
            except Exception as e:  # noqa: BLE001 (kept, and raised again for every test)
                cache[mode] = e
        if isinstance(cache[mode], Exception):
            raise RuntimeError(f"the {mode} example case does not solve: {cache[mode]}") from cache[mode]
        return cache[mode]
    return get


@pytest.fixture(params=MODES)
def sol(request, solutions):
    return solutions(request.param)


@pytest.fixture
def rtls(solutions):
    return solutions("rtls")


@pytest.fixture(autouse=True)
def restore_logging():
    """The command line attaches the console that pytest replaces for each test."""
    yield
    logging.getLogger("lvtraj").handlers.clear()
    logging.getLogger("lvtraj.ipopt").setLevel(logging.NOTSET)
    logging.getLogger("lvtraj").setLevel(logging.NOTSET)
