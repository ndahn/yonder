from __future__ import annotations
from pathlib import Path

import pytest
from pydub import AudioSegment

from yonder.wem import create_prefetch_wem, find_silence, get_wem_metadata, trim_silence

from helpers import write_test_wav, write_test_wem


@pytest.fixture
def tone(tmp_path: Path) -> AudioSegment:
    return AudioSegment.from_file(str(write_test_wav(tmp_path / "tone.wav")))


@pytest.mark.parametrize("head, tail", [(0, 0), (1000, 0), (0, 1500), (1000, 1500)])
def test_find_silence(tone: AudioSegment, head: int, tail: int):
    audio = AudioSegment.silent(head, tone.frame_rate) + tone
    audio += AudioSegment.silent(tail, tone.frame_rate)

    found = find_silence(audio)
    assert found == (pytest.approx(head, abs=20), pytest.approx(tail, abs=20))


def test_trim_silence(tone: AudioSegment, tmp_path: Path):
    wav = tmp_path / "padded.wav"
    padded = AudioSegment.silent(1000, tone.frame_rate) + tone
    padded += AudioSegment.silent(1000, tone.frame_rate)
    padded.export(str(wav), format="wav")

    out = trim_silence(wav, out_file=tmp_path / "trimmed.wav")
    trimmed = AudioSegment.from_file(str(out))
    assert len(trimmed) == pytest.approx(len(tone), abs=20)


def test_create_prefetch_wem(tmp_path: Path):
    wem = write_test_wem(tmp_path / "1.wem", duration=2.0)
    snippet = create_prefetch_wem(wem, 500, out_file=tmp_path / "snippet.wem")

    meta = get_wem_metadata(wem)
    data = snippet.read_bytes()
    # The header and half a second of audio
    assert len(data) == meta["data_offset"] + int(meta["avg_bps"] / 2)
    assert wem.read_bytes().startswith(data)
