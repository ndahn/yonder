from __future__ import annotations
import sys
from pathlib import Path

import pytest
from pydub import AudioSegment

from yonder import util
from yonder.wem import (
    create_prefetch_wem,
    find_silence,
    get_wem_metadata,
    trim_silence,
    wav2wem,
)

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


def test_wav2wem_to_output_dir(fake_wwise: Path, tmp_path: Path):
    wav = write_test_wav(tmp_path / "waves" / "my_sound.wav")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    assert wav2wem(fake_wwise, [wav], out_dir) == [out_dir / "my_sound.wem"]
    assert (out_dir / "my_sound.wem").is_file()
