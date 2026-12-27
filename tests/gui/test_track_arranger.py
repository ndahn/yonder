"""The multi-track arranger and the markers dialog built on it. Playback is not
covered here."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import PropID
from yonder.hash import calc_hash
from yonder.gui.widgets.track_arranger import AudioTrack, add_track_arranger

from dpg_helpers import find_item, find_items, trigger
from helpers import write_test_wav


class Recorder:
    """Collects every callback of an arranger by name."""

    def __init__(self):
        self.calls: dict[str, list] = {}

    def __call__(self, name: str):
        def record(sender, info, user_data) -> None:
            self.calls.setdefault(name, []).append(info)

        return record

    def last(self, name: str):
        return self.calls[name][-1]


@pytest.fixture
def wavs(tmp_path: Path) -> list[Path]:
    return [
        write_test_wav(tmp_path / "a.wav", duration=2.0),
        write_test_wav(tmp_path / "b.wav", duration=1.0),
    ]


@pytest.fixture
def arranger(dpg_ctx, wavs: list[Path]):
    rec = Recorder()
    with dpg.window():
        widget = add_track_arranger(
            [AudioTrack(wavs[0]), AudioTrack(wavs[1], offset=500.0)],
            loop_points=(100.0, 0.0),
            on_loop_changed=rec("loop"),
            on_trims_changed=rec("trims"),
            user_markers={"Entry": 250.0},
            on_user_markers_changed=rec("markers"),
            on_track_moved=rec("moved"),
            on_track_toggled=rec("toggled"),
            on_track_added=rec("added"),
            on_track_removed=rec("removed"),
            on_track_properties_changed=rec("properties"),
        )
    widget.rec = rec
    return widget


def row_menu(arranger, idx: int) -> int:
    return arranger._rows[idx].popup


def test_arranger_tracks(arranger):
    assert arranger.duration == pytest.approx(2.0)
    tracks = arranger.tracks
    assert [t.label for t in tracks] == ["a", "b"]
    assert tracks[1].offset == pytest.approx(500.0)
    assert arranger.get_loop_points(True) == (100.0, 0.0)
    assert arranger.get_user_markers(True) == {calc_hash("Entry"): 250.0}


def test_arranger_trims_and_offset(arranger):
    row = arranger._rows[1]

    trigger(row.begin_trim_input, 200.0)
    assert arranger.rec.last("trims") == (1, (pytest.approx(200.0), 0.0))
    trigger(row.end_trim_input, -300.0)
    assert arranger.rec.last("trims") == (
        1,
        (pytest.approx(200.0), pytest.approx(-300.0)),
    )

    # Trims can't eat the whole clip
    trigger(row.begin_trim_input, 5000.0)
    begin, end = arranger.get_trims(1, True)
    assert begin + abs(end) < 1000.0

    trigger(row.offset_input, 1500.0)
    assert arranger.rec.last("moved") == (1, pytest.approx(1500.0))
    assert arranger.duration > 2.0

    # The audible part can't start before zero
    trigger(row.offset_input, -5000.0)
    assert arranger.tracks[1].offset == pytest.approx(-begin)


def test_arranger_trim_silence(arranger, tmp_path: Path):
    from helpers import pad_wav

    # 1s of silence, the tone of track a and 1.5s of silence
    row = arranger._rows[0]
    pad_wav(row.path, 1000, 1500)
    row.duration += 2.5

    trigger(find_item(row_menu(arranger, 0), label="Trim silence"), set_value=False)
    begin, end = arranger.get_trims(0, True)
    assert begin == pytest.approx(1000.0, abs=20)
    assert end == pytest.approx(-1500.0, abs=20)
    assert arranger.rec.last("trims") == (0, (begin, end))


def test_arranger_loop_test(dpg_ctx, wavs: list[Path]):
    from helpers import FakePlayer

    with dpg.window():
        arranger = add_track_arranger([AudioTrack(wavs[0])])

    # Without loop points only the loop test loops, and over the whole timeline
    assert arranger._playback_loop() is None
    arranger.loop_preview_enabled = True
    assert arranger._playback_loop() == (0.0, pytest.approx(2.0))

    # Enabled during playback the player doesn't loop, so it is restarted
    player = FakePlayer(pos=2.0, playing=False)
    arranger._player = player
    arranger._want_playing = True
    arranger._update_playback_pos()
    assert player.playing
    assert player.pos == 0.0


def test_arranger_loop_points_loop_without_loop_test(arranger):
    assert not arranger.loop_preview_enabled
    assert arranger._playback_loop() == (pytest.approx(0.1), pytest.approx(2.0))


def test_arranger_toggle_track(arranger):
    row = arranger._rows[0]
    toggle = find_item(row_menu(arranger, 0), label="Enabled")
    trigger(toggle, False)
    assert arranger.rec.last("toggled") == (0, False)
    # Only the 1s track at 0.5s is left
    assert arranger.duration == pytest.approx(1.5)
    assert not row.enabled


def test_arranger_remove_track(arranger):
    trigger(find_item(row_menu(arranger, 0), label="Remove track"), set_value=False)
    assert arranger.rec.last("removed") == 0
    assert [t.label for t in arranger.tracks] == ["b"]


def test_arranger_add_track(arranger, file_dialogs, tmp_path: Path):
    new_wav = write_test_wav(tmp_path / "c.wav", duration=0.5)
    file_dialogs.answer(str(new_wav))

    trigger(find_item(row_menu(arranger, 1), label="Add track"), set_value=False)
    # Inserted before the row whose menu was used
    assert [t.label for t in arranger.tracks] == ["a", "c", "b"]
    assert arranger.rec.last("added") == (1, new_wav)


def test_arranger_track_properties(arranger):
    row = arranger._rows[0]
    slider = row.prop_sliders[PropID.Volume]

    trigger(slider, -6.0)
    assert arranger.rec.last("properties") == (0, {PropID.Volume: -6.0})
    assert arranger.tracks[0].properties[PropID.Volume] == -6.0

    # Right click resets
    arranger._on_slider_right_clicked(None, (0, slider), None)
    assert arranger.rec.last("properties") == (0, {PropID.Volume: 0.0})


def test_arranger_mute_and_minimize(arranger):
    row = arranger._rows[0]
    trigger(row.mute_button, set_value=False)
    assert arranger.tracks[0].muted
    trigger(row.mute_button, set_value=False)
    assert not arranger.tracks[0].muted

    trigger(row.minimize_button, set_value=False)
    assert row.minimized
    assert dpg.is_item_shown(row.header_label)


def marker_table(arranger):
    return arranger._marker_table


def test_arranger_loop_markers(arranger):
    loop_start, loop_end = marker_table(arranger).items[:2]

    trigger(loop_start.pos_input, 300.0)
    assert arranger.rec.last("loop") == (pytest.approx(300.0), 0.0)

    trigger(loop_end.pos_input, 1800.0)
    assert arranger.rec.last("loop") == (pytest.approx(300.0), pytest.approx(1800.0))

    # Positions are kept on the timeline
    trigger(loop_end.pos_input, 9000.0)
    assert arranger.get_loop_points(True)[1] == pytest.approx(2000.0)


def test_arranger_user_markers(arranger):
    from dpg_helpers import click, click_remove

    table = marker_table(arranger)
    click(table._t("table"), "+ Add Marker")
    assert len(arranger.rec.last("markers")) == 2
    names = arranger.get_user_marker_names()
    assert sorted(names.values()) == ["Entry", "Marker 1"]

    # Rename the new marker
    (new_row,) = [
        r for r in table.items if r.kind == "user" and r.mid != calc_hash("Entry")
    ]
    name_input = find_items(dpg.get_item_parent(new_row.pos_input), type="mvInputText")[
        0
    ]
    trigger(name_input, "Exit")
    assert calc_hash("Exit") in arranger.rec.last("markers")
    assert new_row.mid == calc_hash("Exit")

    trigger(new_row.pos_input, 1200.0)
    assert arranger.rec.last("markers")[calc_hash("Exit")] == pytest.approx(1200.0)

    # Loop markers can't be removed, Entry is the third row
    click_remove(table._t("table"), 2)
    assert list(arranger.rec.last("markers")) == [calc_hash("Exit")]
    assert arranger.get_loop_points(True) is not None


# === Markers dialog ===


def test_markers_dialog_apply(dpg_ctx, wavs: list[Path]):
    from yonder.gui.dialogs.edit_markers_dialog import edit_markers_dialog
    from dpg_helpers import click

    rec = Recorder()
    dlg = edit_markers_dialog(
        wavs[0],
        accept_on_okay=True,
        loop_points=(100.0, -500.0),
        on_loop_changed=rec("loop"),
        trims=(0.0, 0.0),
        on_trims_changed=rec("trims"),
    )
    # A negative loop end is measured from the end of the sound
    assert dlg._get_loop() == (pytest.approx(100.0), pytest.approx(1500.0))

    trigger(dlg._viz._rows[0].begin_trim_input, 250.0)
    assert not rec.calls, "changes wait for Apply"

    click(dlg.tag, "Apply")
    assert rec.last("loop") == (pytest.approx(100.0), pytest.approx(1500.0))
    assert rec.last("trims") == (pytest.approx(250.0), 0.0)
    assert not dpg.does_item_exist(dlg.tag)


def test_markers_dialog_live(dpg_ctx, wavs: list[Path]):
    from yonder.gui.dialogs.edit_markers_dialog import edit_markers_dialog
    from dpg_helpers import flush_frames

    rec = Recorder()
    dlg = edit_markers_dialog(
        wavs[0],
        trims=(0.0, 0.0),
        on_trims_changed=rec("trims"),
        track_offset=1000.0,
        balance_trims=True,
    )
    trigger(dlg._viz._rows[0].begin_trim_input, 400.0)
    assert rec.last("trims") == (pytest.approx(400.0), 0.0)

    # The audible part keeps starting where it did
    flush_frames()
    assert dlg._viz.tracks[0].offset == pytest.approx(600.0)


# === From a music segment ===


@pytest.fixture
def segment_arranger(dpg_ctx, demo_bank_path):
    from yonder.types import Soundbank

    bnk = Soundbank.load(demo_bank_path)
    segment = bnk[2012]
    rec = Recorder()
    with dpg.window():
        widget = add_track_arranger.from_music_segment(
            bnk,
            segment,
            on_segment_changed=rec("segment"),
            on_track_changed=rec("track"),
            on_markers_changed=rec("markers"),
            enable_track_properties=True,
        )
    widget.rec = rec
    widget.bnk = bnk
    widget.segment = segment
    return widget


def test_segment_arranger_edits(segment_arranger):
    from yonder.enums import MarkerId

    arranger = segment_arranger
    segment = arranger.segment
    track = arranger.bnk[2013]
    row = arranger._rows[0]
    assert len(arranger._rows) == 1

    trigger(row.begin_trim_input, 100.0)
    trigger(row.offset_input, 250.0)
    assert track.playlist[0].begin_trim_offset == pytest.approx(100.0)
    assert track.playlist[0].play_at == pytest.approx(250.0)

    trigger(row.prop_sliders[PropID.Volume], -3.0)
    assert track.get_property(PropID.Volume) == -3.0
    trigger(row.prop_sliders[PropID.Volume], 0.0)
    assert track.get_property(PropID.Volume, None) is None

    loop_start = arranger._marker_table.items[0]
    trigger(loop_start.pos_input, 500.0)
    assert segment.get_marker_pos(MarkerId.LoopStart) == pytest.approx(500.0)
    assert arranger.rec.calls["markers"]


def test_segment_arranger_user_markers(segment_arranger):
    from dpg_helpers import click, click_remove

    arranger = segment_arranger
    segment = arranger.segment
    table = arranger._marker_table
    num_markers = len(segment.markers)

    click(table._t("table"), "+ Add Marker")
    assert len(segment.markers) == num_markers + 1
    marker_id = calc_hash("Marker 1")
    assert segment.get_marker_pos(marker_id, None) is not None

    # Loop start and end come first
    click_remove(table._t("table"), 2)
    assert segment.get_marker_pos(marker_id, None) is None
    assert len(segment.markers) == num_markers


def test_segment_arranger_adds_wav_tracks(
    segment_arranger, file_dialogs, tmp_path: Path, monkeypatch
):
    from helpers import write_test_wem
    from yonder.gui.config import get_config
    from yonder.gui.widgets import track_arranger as module

    def fake_wav2wem(wwise, waves, out_dir=None):
        (tmp_path / "out").mkdir(exist_ok=True)
        return [write_test_wem(tmp_path / "out" / "555000333.wem", 0.5)]

    monkeypatch.setattr(module, "wav2wem", fake_wav2wem)
    monkeypatch.setattr(get_config(), "locate_wwise", lambda: "WwiseConsole")

    arranger = segment_arranger
    file_dialogs.answer(str(write_test_wav(tmp_path / "c.wav", duration=0.5)))
    trigger(find_item(row_menu(arranger, 0), label="Add track"), set_value=False)

    # The converted wem becomes a new track in front of the old one
    children = list(arranger.segment.children)
    assert len(children) == 2 and children[1] == 2013
    assert arranger.bnk[children[0]].source_ids == [555000333]
    assert arranger.bnk.get_wem_path(555000333)
