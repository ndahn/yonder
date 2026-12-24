import atexit
import os
import threading
import time
from pathlib import Path

import pyo
import pytest

from yonder import Soundbank
from yonder.audio import audio_server

from helpers import empty_bank_data


def _collect_real_banks() -> list[Path]:
    """Collect soundbank.json files from the YONDER_TEST_BANKS environment variable.

    The variable holds one or more paths separated by os.pathsep. Each path may be a
    soundbank.json, an unpacked bank folder, or a folder containing unpacked banks.
    """
    paths = os.environ.get("YONDER_TEST_BANKS", "")
    banks = []

    for p in filter(None, paths.split(os.pathsep)):
        p = Path(p)
        if p.is_file():
            banks.append(p)
        elif (p / "soundbank.json").is_file():
            banks.append(p / "soundbank.json")
        elif p.is_dir():
            banks.extend(sorted(p.glob("*/soundbank.json")))

    return banks


REAL_BANKS = _collect_real_banks()


@pytest.fixture(autouse=True)
def _isolate_lookup_tables(monkeypatch):
    """Loading a soundbank activates its lookup table, which would leak into other
    tests."""
    from yonder import hash as yhash

    monkeypatch.setattr(yhash, "_lookup_tables", list(yhash._lookup_tables))
    monkeypatch.setattr(yhash, "_active_table", yhash._active_table)


@pytest.fixture(scope="session")
def sample_wem() -> Path:
    """Any wem from the YONDER_TEST_BANKS, since the repository contains no audio."""
    for bnk in REAL_BANKS:
        wem = next(bnk.parent.rglob("*.wem"), None)
        if wem:
            return wem

    pytest.skip("YONDER_TEST_BANKS contains no wems")


@pytest.fixture
def bank_dir(tmp_path: Path) -> Path:
    d = tmp_path / "test_bank"
    d.mkdir()
    return d


@pytest.fixture
def empty_bank(bank_dir: Path) -> Soundbank:
    """The bundled empty soundbank (2 attenuations, 2 actor mixers), not yet saved."""
    return Soundbank.from_dict(bank_dir / "soundbank.json", empty_bank_data())


@pytest.fixture
def real_bank_path(request) -> Path:
    return request.param


def pytest_generate_tests(metafunc):
    if "real_bank_path" in metafunc.fixturenames:
        metafunc.parametrize(
            "real_bank_path",
            REAL_BANKS
            or [
                pytest.param(
                    None,
                    marks=pytest.mark.skip(reason="YONDER_TEST_BANKS is not set"),
                )
            ],
            ids=[p.parent.name for p in REAL_BANKS] or ["no-banks"],
            indirect=True,
        )


@pytest.fixture(scope="session")
def pyo_server():
    """A pyo server that doesn't need an audio device."""
    server = pyo.Server(audio="manual", duplex=0)
    server.deactivateMidi()
    server.boot()
    server.start()

    audio_server._server = server
    # Players close themselves on exit, the server must outlive them. atexit runs
    # in reverse, and the players register themselves later
    atexit.register(audio_server._shutdown)

    # Players wait for callbacks from the server, so it has to keep running
    def run() -> None:
        while server.getIsStarted():
            server.process()
            time.sleep(0.001)

    threading.Thread(target=run, daemon=True).start()
    return server
