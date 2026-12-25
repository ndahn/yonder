import atexit
import gc
import math
import os
import threading
import time
from pathlib import Path

import numpy as np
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


class ManualAudio:
    """Drives the pyo server of the tests, which doesn't need an audio device.

    A background thread keeps it running, since players wait for callbacks from
    the server. Tests that inspect signals pause it and process audio by hand,
    which makes recordings exact and repeatable.
    """

    def __init__(self):
        self.server = pyo.Server(audio="manual", duplex=0)
        self.server.deactivateMidi()
        self.server.boot()
        self.server.start()
        self.samplerate = self.server.getSamplingRate()
        self.paused = False
        self._lock = threading.Lock()

        audio_server._server = self.server
        # Players close themselves on exit, the server must outlive them. atexit
        # runs in reverse, and the players register themselves later
        atexit.register(audio_server._shutdown)

        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while self.server.getIsStarted():
            if not self.paused:
                with self._lock:
                    self.server.process()
            time.sleep(0.001)

    def pause(self, paused: bool) -> None:
        with self._lock:
            # Whatever a paused test left behind is dropped while nothing is
            # processing, freeing pyo objects mid buffer crashes the interpreter
            gc.collect()
            self.paused = paused

    def run(self, seconds: float) -> None:
        """Process at least `seconds` of audio, in whole buffers."""
        bufsize = self.server.getBufferSize()
        with self._lock:
            for _ in range(math.ceil(seconds * self.samplerate / bufsize)):
                self.server.process()

    def record(self, obj: pyo.PyoObject, seconds: float) -> np.ndarray:
        """Process `seconds` of audio and return what `obj` put out during them,
        shaped (frames, channels)."""
        table = pyo.NewTable(seconds, chnls=len(obj))
        rec = pyo.TableRec(obj, table).play()
        # The recorder only starts with the next buffer
        self.run(seconds + self.server.getBufferSize() / self.samplerate)
        rec.stop()
        return (
            np.array(table.getTable(all=True), dtype=np.float32).reshape(len(obj), -1).T
        )


@pytest.fixture(scope="session")
def _manual_audio() -> ManualAudio:
    return ManualAudio()


@pytest.fixture
def pyo_server(_manual_audio: ManualAudio) -> pyo.Server:
    """A pyo server that keeps running in the background."""
    _manual_audio.pause(False)
    return _manual_audio.server


@pytest.fixture
def audio(_manual_audio: ManualAudio) -> ManualAudio:
    """The pyo server, paused so the test can process audio by hand."""
    _manual_audio.pause(True)
    return _manual_audio
