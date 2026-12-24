from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import SourceType
from yonder.types import MusicSegment, MusicTrack, Soundbank
from yonder.gui.dialogs.replace_music_dialog import replace_music_dialog

from dpg_helpers import click, find_items, select_in_node_dialog, trigger
from helpers import write_test_wav, write_test_wem


SHARED_SOURCE = 102013


@pytest.fixture
def bnk(demo_bank_path: Path) -> Soundbank:
    """The demo bank with a second segment whose track uses the same audio."""
    bnk = Soundbank.load(demo_bank_path)
    mrsc = bnk[2011]
    seg = MusicSegment.new(2014, parent=mrsc)
    seg.duration = 2000.0
    track = MusicTrack.new(2015)
    track.add_source(SHARED_SOURCE, 1024, 2000.0, source_type=SourceType.Streaming)
    seg.attach(track)
    mrsc.add_playlist_item(3, seg, parent=mrsc.playlist_items[0])
    bnk.add_nodes(seg, track)
    bnk.solve()
    return bnk


@pytest.fixture
def dialog(bnk: Soundbank, dpg_ctx):
    replaced = []
    dlg = replace_music_dialog(bnk, replaced.append)
    dlg.replaced = replaced
    select_in_node_dialog(dlg._t("msc"), "Select Node", 2010)
    return dlg


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def path_inputs(dlg) -> dict[tuple[int, int], int]:
    return {
        dpg.get_item_user_data(item): item
        for item in find_items(dlg._t("music_table"), type="mvInputText")
        if isinstance(dpg.get_item_user_data(item), tuple)
    }


def replace(dlg, file_dialogs, track: int, path: Path) -> None:
    item = path_inputs(dlg)[(track, 0)]
    (button,) = find_items(dpg.get_item_parent(item), type="mvImageButton")
    file_dialogs.answer(path)
    trigger(button, set_value=False)


def new_wem(tmp_path: Path, wem_id: int) -> Path:
    return write_test_wem(tmp_path / "new" / f"{wem_id}.wem", 1.0, 330)


@pytest.mark.xfail(
    strict=True, reason="BUG: only the first track of each branch can be replaced"
)
def test_lists_all_tracks(dialog):
    assert set(path_inputs(dialog)) == {(2013, 0), (2015, 0)}


def test_no_replacements(dialog):
    click(dialog.tag, "Let chaos reign!")
    assert message(dialog) == "No replacements"


def test_replace_track(bnk: Soundbank, dialog, file_dialogs, tmp_path: Path):
    dpg.set_value(dialog._t("replace_all"), False)
    dpg.set_value(dialog._t("delete_originals"), False)
    replace(dialog, file_dialogs, 2015, new_wem(tmp_path, 555000111))
    assert dialog._replacements == {(2015, 0): tmp_path / "new" / "555000111.wem"}

    click(dialog.tag, "Let chaos reign!")
    assert bnk[2015].source_ids == [555000111]
    assert bnk[2013].source_ids == [SHARED_SOURCE]
    assert (bnk.bnk_dir / "555000111.wem").is_file()
    assert (bnk.bnk_dir / f"{SHARED_SOURCE}.wem").is_file()
    assert dialog.replaced


def test_restore_track(dialog, file_dialogs, tmp_path: Path):
    dpg.set_value(dialog._t("replace_all"), False)
    replace(dialog, file_dialogs, 2015, new_wem(tmp_path, 555000111))
    assert dialog._replacements

    (restore,) = [
        b
        for b in find_items(dialog._t("music_table"), type="mvImageButton")
        if dpg.get_item_user_data(b) == (2015, 0)
        and dpg.get_item_callback(b) == dialog._on_restore_track
    ]
    trigger(restore, set_value=False)
    assert dialog._replacements == {}


@pytest.mark.xfail(
    strict=True,
    reason="BUG: replacing a wem used by several tracks fails when deleting originals",
)
def test_replace_all_instances(bnk: Soundbank, dialog, tmp_path: Path):
    dialog._on_music_path_changed(None, new_wem(tmp_path, 555000111), (2015, 0))
    assert set(dialog._replacements) == {(2015, 0), (2013, 0)}

    click(dialog.tag, "Let chaos reign!")
    assert bnk[2015].source_ids == [555000111]
    assert bnk[2013].source_ids == [555000111]
    assert (bnk.bnk_dir / "555000111.wem").is_file()
    assert not (bnk.bnk_dir / f"{SHARED_SOURCE}.wem").exists()


@pytest.mark.xfail(
    strict=True, reason="BUG: deleting originals removes wems other tracks still use"
)
def test_delete_originals_keeps_used_wems(
    bnk: Soundbank, dialog, file_dialogs, tmp_path: Path
):
    dpg.set_value(dialog._t("replace_all"), False)
    replace(dialog, file_dialogs, 2015, new_wem(tmp_path, 555000111))
    click(dialog.tag, "Let chaos reign!")

    assert bnk[2013].source_ids == [SHARED_SOURCE]
    assert (bnk.bnk_dir / f"{SHARED_SOURCE}.wem").is_file()


@pytest.mark.xfail(strict=True, reason="BUG: replacing music with a wav fails")
def test_replace_with_wav(
    bnk: Soundbank, dialog, file_dialogs, tmp_path: Path, monkeypatch
):
    from yonder.gui.config import get_config
    from yonder.gui.dialogs import replace_music_dialog as module

    def fake_wav2wem(wwise, waves, out_dir=None):
        if isinstance(waves, Path):
            waves = [waves]
        return [write_test_wem(out_dir / f"{w.stem}.wem", 0.5) for w in waves]

    monkeypatch.setattr(module, "wav2wem", fake_wav2wem)
    monkeypatch.setattr(get_config(), "locate_wwise", lambda: "WwiseConsole")

    wav = write_test_wav(tmp_path / "new" / "bgm_555000222.wav", 1.0)
    dpg.set_value(dialog._t("replace_all"), False)
    replace(dialog, file_dialogs, 2015, wav)
    click(dialog.tag, "Let chaos reign!")

    assert bnk[2015].source_ids == [555000222]
    assert (bnk.bnk_dir / "555000222.wem").is_file()


@pytest.mark.xfail(
    strict=True, reason="BUG: replacing music fails if the original wem is missing"
)
def test_replace_missing_original(bnk: Soundbank, dialog, file_dialogs, tmp_path: Path):
    (bnk.bnk_dir / f"{SHARED_SOURCE}.wem").unlink()
    dpg.set_value(dialog._t("replace_all"), False)
    replace(dialog, file_dialogs, 2015, new_wem(tmp_path, 555000111))
    click(dialog.tag, "Let chaos reign!")

    assert bnk[2015].source_ids == [555000111]
    assert (bnk.bnk_dir / "555000111.wem").is_file()
