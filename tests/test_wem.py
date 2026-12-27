from __future__ import annotations
import sys
from pathlib import Path

import numpy as np
import pytest

from yonder import util
from yonder.audio.wavesignal import read_wav, write_wav
from yonder.wem import (
    create_prefetch_wem,
    get_wem_metadata,
    set_volume,
    trim_silence,
    wav2wem,
    wem2wav,
)

from helpers import (
    pad_wav,
    wave_open,
    write_fake_vgmstream,
    write_test_wav,
    write_test_wem,
)


def test_trim_silence(tmp_path: Path):
    tone = write_test_wav(tmp_path / "tone.wav")
    wav = pad_wav(write_test_wav(tmp_path / "padded.wav"), 1000, 1500)

    out = trim_silence(wav, out_file=tmp_path / "trimmed.wav")
    with wave_open(tone) as a, wave_open(out) as b:
        assert b.getparams() == a.getparams()
        assert b.readframes(b.getnframes()) == a.readframes(a.getnframes())


@pytest.mark.parametrize("sampwidth", [2, 3])
def test_set_volume(tmp_path: Path, sampwidth: int):
    t = np.arange(4800) / 48000
    signal = 0.5 * np.sin(2 * np.pi * 440 * t)
    wav = tmp_path / "tone.wav"
    write_wav(wav, np.stack([signal, signal], axis=1), 48000, sampwidth)
    original = wav.read_bytes()

    # No change keeps every sample
    set_volume(wav, 0.0, out_file=tmp_path / "same.wav")
    assert (tmp_path / "same.wav").read_bytes() == original

    out = set_volume(wav, -6.0, out_file=tmp_path / "quiet.wav")
    with wave_open(out) as f:
        assert f.getsampwidth() == sampwidth
        assert f.getnchannels() == 2

    quiet, _ = read_wav(out, fit_output=False)
    assert np.abs(quiet).max() == pytest.approx(0.5 * 10 ** (-6 / 20), abs=1e-3)


def test_create_prefetch_wem(tmp_path: Path):
    wem = write_test_wem(tmp_path / "1.wem", duration=2.0)
    snippet = create_prefetch_wem(wem, 500, out_file=tmp_path / "snippet.wem")

    meta = get_wem_metadata(wem)
    data = snippet.read_bytes()
    # The header and half a second of audio
    assert len(data) == meta["data_offset"] + int(meta["avg_bps"] / 2)
    assert wem.read_bytes().startswith(data)


# Writes a dummy wem for every source into <output>/Windows, like Wwise does
_FAKE_WWISE = f"""#!{sys.executable}
import re, sys
from pathlib import Path

args = sys.argv[1:]
if args[0] == "create-new-project":
    Path(args[1]).parent.mkdir(parents=True)
    Path(args[1]).write_text("")
elif args[0] == "convert-external-source":
    sources = Path(args[args.index("--source-file") + 1]).read_text()
    out_dir = Path(args[args.index("--output") + 1]) / "Windows"
    out_dir.mkdir(parents=True, exist_ok=True)
    for src in re.findall(r'Path="([^"]+)"', sources):
        (out_dir / (Path(src).stem + ".wem")).write_bytes(b"RIFF")
"""


@pytest.fixture
def fake_wwise(tmp_path: Path, monkeypatch) -> Path:
    if sys.platform == "win32":
        pytest.skip("The fake Wwise is a python script with a shebang")

    exe = tmp_path / "wwise"
    exe.write_text(_FAKE_WWISE)
    exe.chmod(0o755)
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "temp")
    (tmp_path / "temp").mkdir()
    return exe


def test_wav2wem_leaves_the_wave_folder_alone(fake_wwise: Path, tmp_path: Path):
    wav = write_test_wav(tmp_path / "waves" / "my_sound.wav")

    (wem,) = wav2wem(fake_wwise, wav)

    assert wem == tmp_path / "temp" / "my_sound.wem"
    assert wem.is_file()
    assert list(wav.parent.iterdir()) == [wav]
    # The wwise project and source list are gone
    assert list((tmp_path / "temp").iterdir()) == [wem]


def test_wem2wav_converts_to_the_temp_dir(tmp_path: Path, monkeypatch):
    vgmstream = write_fake_vgmstream(tmp_path / "vgmstream")
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "temp")
    (tmp_path / "temp").mkdir()
    wem = write_test_wem(tmp_path / "wems" / "123.wem")

    assert wem2wav(vgmstream, wem) == [tmp_path / "temp" / "123.wav"]
    assert (tmp_path / "temp" / "123.wav").is_file()
    assert list(wem.parent.iterdir()) == [wem]


def test_wav2wem_to_output_dir(fake_wwise: Path, tmp_path: Path):
    wav = write_test_wav(tmp_path / "waves" / "my_sound.wav")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    assert wav2wem(fake_wwise, [wav], out_dir) == [out_dir / "my_sound.wem"]
    assert (out_dir / "my_sound.wem").is_file()
