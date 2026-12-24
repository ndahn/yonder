"""Playback of node structures through pyo, without an audio device."""

from __future__ import annotations
from pathlib import Path

import pytest

from yonder import util
from yonder.audio import PlayContext
from yonder.types import MusicSegment, MusicTrack, Soundbank

from helpers import build_demo_bank, write_test_wav


@pytest.fixture
def demo(empty_bank: Soundbank, tmp_path: Path, monkeypatch):
    nodes = build_demo_bank(empty_bank)

    # Sounds are converted to wavs in the temp dir, which is checked first
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "cache")
    for source_id, _ in empty_bank.sound_sources():
        write_test_wav(tmp_path / "cache" / f"{source_id}.wav", duration=2.0)

    return nodes


@pytest.mark.xfail(
    strict=True,
    reason="BUG: segments without a duration (e.g. new ones) divide by zero",
)
def test_segment_without_duration(empty_bank: Soundbank, demo, pyo_server):
    seg: MusicSegment = demo["seg"]
    seg.duration = 0.0
    track: MusicTrack = demo["track"]
    assert track.duration > 0

    ctx = PlayContext(empty_bank)
    seg.play(ctx)
    assert seg.is_playing()
    seg.stop(ctx)
    seg.release_pyo(ctx, wait=True)
