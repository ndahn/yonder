"""Dialogs of the tools menu that work on files."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import Soundbank

from dpg_helpers import click, find_items, trigger
from helpers import write_test_wav, write_test_wem


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def pick_path(root, label: str, file_dialogs, answer) -> None:
    """Use the file button of the path widget with the given label."""
    (text,) = [t for t in find_items(root, type="mvText") if dpg.get_value(t) == label]
    (button,) = find_items(dpg.get_item_parent(text), type="mvImageButton")
    file_dialogs.answer(answer)
    trigger(button, set_value=False)


# === Export sounds ===


@pytest.fixture
def export_dialog(dpg_ctx, monkeypatch):
    from yonder.gui.dialogs import export_sounds_dialog as module

    opened = []
    monkeypatch.setattr(module, "exec_file_native", opened.append)
    dlg = module.export_sounds_dialog()
    dlg.opened = opened
    return dlg


@pytest.mark.parametrize("convert", [True, False])
def test_export_sounds(
    export_dialog, demo_bank_path: Path, file_dialogs, tmp_path: Path, convert
):
    dlg = export_dialog
    out_dir = tmp_path / "export"
    out_dir.mkdir()
    pick_path(dlg.tag, "Soundbank", file_dialogs, demo_bank_path)
    pick_path(dlg.tag, "Output folder", file_dialogs, out_dir)
    dpg.set_value(dlg._t("convert_to_wav"), convert)
    click(dlg.tag, "Yoink!")

    bnk = Soundbank.load(demo_bank_path)
    suffix = ".wav" if convert else ".wem"
    expected = {f"{sid}{suffix}" for sid, _ in bnk.sound_sources()}
    assert {p.name for p in out_dir.iterdir()} == expected
    assert dlg.opened == [out_dir]
    assert not dpg.does_item_exist(dlg.tag)


def test_export_sounds_failures(
    export_dialog, demo_bank_path: Path, file_dialogs, tmp_path: Path
):
    dlg = export_dialog
    bnk = Soundbank.load(demo_bank_path)
    sources = list(bnk.sound_sources())
    (bnk.bnk_dir / f"{sources[0][0]}.wem").unlink()

    out_dir = tmp_path / "export"
    out_dir.mkdir()
    pick_path(dlg.tag, "Soundbank", file_dialogs, demo_bank_path)
    pick_path(dlg.tag, "Output folder", file_dialogs, out_dir)
    dpg.set_value(dlg._t("convert_to_wav"), False)
    click(dlg.tag, "Yoink!")

    # Stays open so the result can be seen
    assert dpg.does_item_exist(dlg.tag)
    assert message(dlg) == f"Exported {len(sources) - 1}, 1 failed"
    assert dlg.opened == [out_dir]


def test_export_sounds_validation(export_dialog, demo_bank_path, file_dialogs):
    dlg = export_dialog
    click(dlg.tag, "Yoink!")
    assert message(dlg) == "No soundbank loaded"

    pick_path(dlg.tag, "Soundbank", file_dialogs, demo_bank_path)
    click(dlg.tag, "Yoink!")
    assert message(dlg) == "Invalid output directory"


# === Convert wavs ===


def wav_duration(path: Path) -> float:
    from helpers import wave_open

    with wave_open(path) as f:
        return f.getnframes() / f.getframerate()


@pytest.fixture
def convert_dialog(dpg_ctx, gui_config, monkeypatch):
    from yonder.gui.dialogs import convert_wav_dialog as module

    def fake_wav2wem(wwise, waves, out_dir=None):
        return [write_test_wem(out_dir / f"{w.stem}.wem", 0.5) for w in waves]

    opened = []
    monkeypatch.setattr(module, "wav2wem", fake_wav2wem)
    monkeypatch.setattr(module, "exec_file_native", opened.append)
    monkeypatch.setattr(gui_config, "locate_wwise", lambda: "WwiseConsole")

    converted = []
    dlg = module.convert_wavs_dialog(converted.append)
    dlg.converted = converted
    dlg.opened = opened
    return dlg


def add_wavs(dlg, file_dialogs, wavs: list[Path]) -> None:
    file_dialogs.answer(wavs)
    click(dlg._t("wavs_table") + "/table", "+ Add Files")


@pytest.fixture
def wavs(tmp_path: Path) -> list[Path]:
    return [write_test_wav(tmp_path / "wavs" / f"55500{i}.wav", 2.0) for i in range(2)]


def test_convert_wavs(convert_dialog, file_dialogs, wavs, tmp_path: Path):
    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs)
    # Defaults to a subfolder of the first wav's folder
    assert dlg.output_dir == wavs[0].parent / "converted"

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    pick_path(dlg.tag, "Output dir", file_dialogs, out_dir)
    click(dlg.tag, "Beat it!")

    (wems,) = dlg.converted
    assert [w.name for w in wems] == ["555000.wem", "555001.wem"]
    assert all(w.parent == out_dir for w in wems)
    assert dlg.opened == [out_dir]
    assert not dpg.does_item_exist(dlg.tag)


def test_convert_wavs_volume(convert_dialog, file_dialogs, wavs, tmp_path: Path):
    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    pick_path(dlg.tag, "Output dir", file_dialogs, out_dir)
    dpg.set_value(dlg._t("convert_to_wem"), False)
    dpg.set_value(dlg._t("adjust_volume"), True)
    dpg.set_value(dlg._t("target_volume"), -6.0)
    click(dlg.tag, "Beat it!")

    (out,) = dlg.converted[0]
    assert out == out_dir / wavs[0].name
    assert out.is_file()
    assert abs(wav_duration(out) - 2.0) < 0.01


def test_convert_wavs_trim_silence(convert_dialog, file_dialogs, wavs, tmp_path: Path):
    from pydub import AudioSegment

    # 1s of silence on both sides of the 2s tone
    tone = AudioSegment.from_file(str(wavs[0]))
    silent = AudioSegment.silent(1000, tone.frame_rate)
    (silent + tone + silent).export(str(wavs[0]), format="wav")

    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    pick_path(dlg.tag, "Output dir", file_dialogs, out_dir)
    dpg.set_value(dlg._t("convert_to_wem"), False)
    dpg.set_value(dlg._t("trim_silence"), True)
    click(dlg.tag, "Beat it!")

    # The default threshold only removes the silence
    (out,) = dlg.converted[0]
    assert wav_duration(out) == pytest.approx(2.0, abs=0.03)


def test_convert_wavs_prefetch_snippet(
    convert_dialog, file_dialogs, wavs, tmp_path: Path
):
    from yonder.wem import get_wem_metadata

    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    pick_path(dlg.tag, "Output dir", file_dialogs, out_dir)
    dpg.set_value(dlg._t("create_prefetch_snippet"), True)
    # In seconds
    dpg.set_value(dlg._t("snippet_length"), 0.1)
    click(dlg.tag, "Beat it!")

    wem, snippet = dlg.converted[0]
    assert wem == out_dir / "555000.wem"
    assert snippet == out_dir / "prefetch" / "555000.wem"
    # The beginning of the converted wem, not a separately converted clip
    full = wem.read_bytes()
    assert full.startswith(snippet.read_bytes())
    meta = get_wem_metadata(wem)
    assert len(snippet.read_bytes()) == meta["data_offset"] + int(meta["avg_bps"] / 10)


def test_convert_wavs_prefetch_needs_wems(convert_dialog, file_dialogs, wavs):
    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    dpg.set_value(dlg._t("convert_to_wem"), False)
    dpg.set_value(dlg._t("create_prefetch_snippet"), True)
    click(dlg.tag, "Beat it!")

    assert "cut from the converted wems" in dpg.get_value(dlg._t("notification"))
    assert not dlg.converted


def test_convert_wavs_default_dir(convert_dialog, file_dialogs, wavs):
    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    original = wavs[0].read_bytes()
    dpg.set_value(dlg._t("convert_to_wem"), False)
    dpg.set_value(dlg._t("adjust_volume"), True)
    click(dlg.tag, "Beat it!")

    (out,) = dlg.converted[0]
    assert out == wavs[0].parent / "converted" / wavs[0].name
    assert wavs[0].read_bytes() == original


def test_convert_wavs_keeps_originals(convert_dialog, file_dialogs, wavs):
    dlg = convert_dialog
    add_wavs(dlg, file_dialogs, wavs[:1])
    pick_path(dlg.tag, "Output dir", file_dialogs, wavs[0].parent)

    # Only converting is fine, the wems are written next to the wavs
    click(dlg.tag, "Beat it!")
    assert dlg.converted

    dlg = type(dlg)(dlg.converted.append)
    add_wavs(dlg, file_dialogs, wavs[:1])
    pick_path(dlg.tag, "Output dir", file_dialogs, wavs[0].parent)
    dpg.set_value(dlg._t("trim_silence"), True)
    click(dlg.tag, "Beat it!")
    assert message(dlg) == (
        "This would overwrite the original wave files, choose another output directory"
    )


def test_convert_wavs_validation(convert_dialog, file_dialogs, wavs):
    dlg = convert_dialog
    click(dlg.tag, "Beat it!")
    assert message(dlg) == "No wave files selected"


# === Unmangle soundbanks ===


@pytest.fixture
def unmangle(gui_config, dpg_ctx, demo_bank_path: Path, tmp_path: Path, monkeypatch):
    import shutil
    from yonder.gui.dialogs import unmangle_soundbanks_dialog as module

    # Unpacking needs rewwise, so "unpack" the demo bank instead
    def fake_unpack(bnk2json, path: Path) -> Path:
        dest = path.parent / path.stem
        shutil.copytree(demo_bank_path.parent, dest)
        return dest

    calls = []
    monkeypatch.setattr(module, "unpack_soundbank", fake_unpack)
    monkeypatch.setattr(module, "unmangle_soundbanks", lambda *args: calls.append(args))
    gui_config.bnk2json_exe = str(write_test_wav(tmp_path / "bnk2json.exe"))

    banks = tmp_path / "game"
    banks.mkdir()
    for name in ("cs_main", "cs_smain"):
        (banks / f"{name}.bnk").write_bytes(b"BKHD")

    dlg = module.unmangle_soundbanks_dialog()
    dlg.calls = calls
    dlg.banks = banks
    return dlg


def test_unmangle(unmangle, file_dialogs, tmp_path: Path):
    from yonder.enums import Game

    dlg = unmangle
    pick_path(dlg.tag, "Banks dir", file_dialogs, dlg.banks)
    # Not detected, but the game can be chosen manually
    assert message(dlg) == "Could not detect a supported game"
    click(dlg.tag, "Unmangle!")
    assert message(dlg) == "Select a valid game path first"

    trigger(dlg._t("selected_game"), "EldenRing")
    trigger(dlg._t("repack"), False)
    pick_path(dlg.tag, "Output dir", file_dialogs, tmp_path / "out")
    (tmp_path / "out").mkdir()
    click(dlg.tag, "Unmangle!")

    ((main, smain, game),) = dlg.calls
    assert game == Game.EldenRing
    assert main.bnk_dir == tmp_path / "out" / "cs_main"
    assert smain.bnk_dir == tmp_path / "out" / "cs_smain"
    # The originals are left alone
    assert sorted(p.name for p in dlg.banks.iterdir()) == [
        "cs_main.bnk",
        "cs_smain.bnk",
    ]
    assert not dpg.does_item_exist(dlg.tag)


# === Mass transfer ===


@pytest.fixture
def transfer_dialog(dpg_ctx, demo_bank_path, tmp_path, monkeypatch):
    from yonder.gui.dialogs import mass_transfer_dialog as module
    from helpers import empty_bank_data

    dst = Soundbank.from_dict(tmp_path / "dst" / "soundbank.json", empty_bank_data())
    dst.json_path.parent.mkdir(parents=True)
    dst.save()

    repacked = []
    monkeypatch.setattr(module, "repack_soundbank", lambda exe, d: repacked.append(d))
    monkeypatch.setattr(module, "yay", lambda: None)

    dlg = module.mass_transfer_dialog()
    dlg.repacked = repacked
    dlg.paths = (demo_bank_path, dst.json_path)
    return dlg


def ids_box(dlg, which: str) -> list[str]:
    return dpg.get_value(dlg._t(f"{which}_ids")).splitlines()


def test_mass_transfer(transfer_dialog, file_dialogs, gui_config, tmp_path):
    dlg = transfer_dialog
    src_path, dst_path = dlg.paths
    gui_config.bnk2json_exe = str(tmp_path / "bnk2json")
    (tmp_path / "bnk2json").touch()

    click(dlg.tag, "Scotty, beam them!")
    assert "source" in message(dlg)

    pick_path(dlg.tag, "Source Soundbank", file_dialogs, str(src_path))
    pick_path(dlg.tag, "Destination Soundbank", file_dialogs, str(dst_path))

    click(dlg.tag, "Select New")
    assert sorted(ids_box(dlg, "source")) == [
        "Play_m123456789",
        "Play_s123456789",
        "Stop_s123456789",
    ]
    assert ids_box(dlg, "dest") == ids_box(dlg, "source")

    # Implicit names are resolved to their play and stop events
    trigger(dlg._t("source_ids"), "s123456789")
    trigger(dlg._t("dest_ids"), "s987654321")
    trigger(dlg._t("skip_known_objects"), False)
    click(dlg.tag, "Scotty, beam them!")
    assert not message(dlg)

    dst = Soundbank.load(dst_path)
    assert "Play_s987654321" in dst
    assert "Stop_s987654321" in dst
    assert "Play_s123456789" not in dst
    assert dlg.repacked == [dst.bnk_dir]

    # Again, now that they exist
    click(dlg.tag, "Scotty, beam them!")
    assert "already exists" in message(dlg)


def test_mass_transfer_editing(transfer_dialog, file_dialogs):
    dlg = transfer_dialog
    src_path, dst_path = dlg.paths
    pick_path(dlg.tag, "Source Soundbank", file_dialogs, str(src_path))
    pick_path(dlg.tag, "Destination Soundbank", file_dialogs, str(dst_path))

    # Related events are pulled in
    trigger(dlg._t("source_ids"), "Play_s123456789")
    trigger(dlg._t("dest_ids"), "Play_s1")
    click(dlg.tag, "Collect Events")
    assert ids_box(dlg, "source") == ["Play_s123456789", "Stop_s123456789"]
    assert ids_box(dlg, "dest") == ["Play_s1", "Stop_s123456789"]

    click(dlg.tag, "Swap IDs")
    assert ids_box(dlg, "source") == ["Play_s1", "Stop_s123456789"]
    click(dlg.tag, "Swap IDs")

    # Unbalanced or mixed names are refused
    trigger(dlg._t("dest_ids"), "s1")
    click(dlg.tag, "Scotty, beam them!")
    assert message(dlg)
    trigger(dlg._t("source_ids"), "Play_s123456789")
    click(dlg.tag, "Scotty, beam them!")
    assert "explicit" in message(dlg)

    src_before = dlg._src_bnk
    click(dlg.tag, "Swap Banks")
    assert dlg._dst_bnk is src_before
    # The actor mixer override is picked from the destination bank
    assert dlg._amx_override._bnk is src_before


def test_mass_transfer_skip_invalid(transfer_dialog, file_dialogs):
    dlg = transfer_dialog
    src_path, dst_path = dlg.paths
    pick_path(dlg.tag, "Source Soundbank", file_dialogs, str(src_path))
    pick_path(dlg.tag, "Destination Soundbank", file_dialogs, str(dst_path))

    # The mixed pair and the unbalanced line are dropped instead of refused
    trigger(dlg._t("source_ids"), "Play_m123456789\ns123456789\nStop_s123456789")
    trigger(dlg._t("dest_ids"), "Play_m1\nPlay_s1")
    assert dlg._get_event_map(True) == {calc_hash("Play_m123456789"): "Play_m1"}
