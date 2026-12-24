"""Dialogs that create new sound structures."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import (
    Action,
    ActorMixer,
    Event,
    LayerContainer,
    RandomSequenceContainer,
    Sound,
    Soundbank,
    SwitchContainer,
)
from yonder.gui.dialogs.create_simple_sound_dialog import create_simple_sound_dialog

from dpg_helpers import click, find_item, find_items, flush_frames, new_windows, trigger
from helpers import write_test_wav, write_test_wem


@pytest.fixture
def bnk(empty_bank: Soundbank) -> Soundbank:
    empty_bank.save()
    return empty_bank


@pytest.fixture
def wems(tmp_path: Path) -> list[Path]:
    return [
        write_test_wem(tmp_path / "audio" / f"{100 + i}.wem", 0.5, 220 * (i + 1))
        for i in range(3)
    ]


def select_amx(selector_tag, amx: ActorMixer) -> None:
    """Pick an actor mixer through the selection dialog, like a user would."""
    before = set(dpg.get_windows())
    trigger(f"{selector_tag}/select_button", set_value=False)
    (dialog,) = [
        w for w in new_windows(before) if dpg.get_item_label(w) == "Select ActorMixer"
    ]

    row = (
        find_item(dialog, label=f"#{amx.id}", type="mvSelectable")
        if find_items(dialog, label=f"#{amx.id}", type="mvSelectable")
        else None
    )
    assert row, "actor mixer not listed"
    trigger(row, True)
    click(dialog, "Okay")
    assert not dpg.does_item_exist(dialog)


def run_simple_sound_dialog(
    bnk: Soundbank,
    file_dialogs,
    sounds: list[Path],
    mode: str = "Random",
    switches: tuple[str, list[str]] = None,
    **setup,
) -> tuple[Event, Event]:
    created = []
    dlg = create_simple_sound_dialog(
        bnk, lambda play, stop: created.append((play, stop))
    )

    dpg.set_value(dlg._t("name"), "s123456789")
    trigger(dlg._t("name"))
    amx = next(bnk.query(node_type=ActorMixer))
    select_amx(dlg._t("actor_mixer"), amx)

    trigger(dlg._t("mode"), mode)
    for key, val in setup.items():
        trigger(dlg._t(key), val)

    file_dialogs.answer(sounds)
    click(dlg.tag, "+ Add Sounds")
    flush_frames()

    if switches:
        group, values = switches
        trigger(f"{dlg._t('switch_group')}/combo", group)
        for idx, widget in sorted(dlg._switch_inputs.items()):
            trigger(f"{widget.tag}/combo", values[idx])

    click(dlg.tag, "Summon!")
    assert created, dpg.get_value(dlg._t("notification"))
    assert not dpg.does_item_exist(dlg.tag)
    return created[0]


def test_simple_sound_random(bnk: Soundbank, dpg_ctx, file_dialogs, wems):
    play, stop = run_simple_sound_dialog(bnk, file_dialogs, wems)

    assert play.name == "Play_s123456789"
    assert stop.name == "Stop_s123456789"
    action: Action = bnk[play.actions[0]]
    rsc = bnk[action.external_id]
    assert isinstance(rsc, RandomSequenceContainer)
    sounds = [bnk[c] for c in rsc.children]
    assert len(sounds) == 3
    assert all(isinstance(s, Sound) for s in sounds)
    assert {s.source_id for s in sounds} == {100, 101, 102}
    bnk.solve()
    assert bnk.verify() <= 1


def test_simple_sound_layer(bnk: Soundbank, dpg_ctx, file_dialogs, wems):
    play, _ = run_simple_sound_dialog(bnk, file_dialogs, wems, "Layer")
    lcs = list(bnk.query(node_type=LayerContainer))
    assert len(lcs) == 1
    assert len(lcs[0].children) == 3
    bnk.solve()
    assert bnk.verify() <= 1


def test_simple_sound_switch(bnk: Soundbank, dpg_ctx, file_dialogs, wems):
    from yonder.game import get_selected_game

    group, values = next(
        (g, list(v))
        for g, v in get_selected_game().game_syncs.switches.items()
        if len(v) >= 2
    )
    # Two sounds share a switch value
    assigned = [values[0], values[1], values[0]]
    run_simple_sound_dialog(bnk, file_dialogs, wems, "Switch", (group, assigned))

    (sc,) = bnk.query(node_type=SwitchContainer)
    assert sc.group_id == calc_hash(group)
    first = sc.get_nodes_for_switch(values[0])
    second = sc.get_nodes_for_switch(values[1])
    assert len(first) == 1 and len(second) == 1
    # The shared value randomizes between its sounds
    assert len(bnk[first[0]].children) == 2
    assert isinstance(bnk[second[0]], (Sound, RandomSequenceContainer))
    bnk.solve()
    assert bnk.verify() <= 1


@pytest.fixture
def simple_dialog(bnk: Soundbank, dpg_ctx):
    created = []
    dlg = create_simple_sound_dialog(
        bnk, lambda play, stop: created.append((play, stop))
    )
    dlg.created = created
    return dlg


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def test_simple_sound_validation(bnk: Soundbank, simple_dialog, file_dialogs, wems):
    dlg = simple_dialog

    dpg.set_value(dlg._t("name"), "")
    click(dlg.tag, "Summon!")
    assert message(dlg) == "Name not specified"

    dpg.set_value(dlg._t("name"), "not_a_valid_name")
    click(dlg.tag, "Summon!")
    assert message(dlg) == "Invalid name"

    dpg.set_value(dlg._t("name"), "s123456789")
    click(dlg.tag, "Summon!")
    assert message(dlg) == "ActorMixer not specified"

    select_amx(dlg._t("actor_mixer"), next(bnk.query(node_type=ActorMixer)))
    click(dlg.tag, "Summon!")
    assert message(dlg) == "No sounds specified"

    bnk.add_nodes(Event.new("Play_s123456789"))
    file_dialogs.answer(wems[:1])
    click(dlg.tag, "+ Add Sounds")
    click(dlg.tag, "Summon!")
    assert message(dlg) == "An event with this name already exists"
    assert not dlg.created


def test_simple_sound_hash_follows_name(simple_dialog):
    dlg = simple_dialog
    trigger(dlg._t("name"), "s987654321")
    assert dpg.get_value(dlg._t("hash")) == str(calc_hash("s987654321"))


def test_simple_sound_remove_sound(bnk: Soundbank, simple_dialog, file_dialogs, wems):
    dlg = simple_dialog
    file_dialogs.answer(wems)
    click(dlg.tag, "+ Add Sounds")
    assert dlg._soundfiles == wems

    remove_buttons = find_items(
        dlg._sound_table._table._t("table"), type="mvImageButton"
    )
    # The middle row's trash button
    trash = [b for b in remove_buttons if dpg.get_item_user_data(b) == 1]
    trigger(trash[0], set_value=False)
    assert dlg._soundfiles == [wems[0], wems[2]]
    assert dlg._sound_table.audiofiles == [wems[0], wems[2]]


def test_simple_sound_converts_wavs(
    bnk: Soundbank, simple_dialog, file_dialogs, tmp_path: Path, monkeypatch
):
    from yonder.gui.dialogs import create_simple_sound_dialog as module

    wav = write_test_wav(tmp_path / "audio" / "my_sound.wav", 0.5)
    converted = []

    def fake_wav2wem(wwise, wavs):
        converted.extend(wavs)
        return [write_test_wem(w.with_suffix(".wem"), 0.5) for w in wavs]

    monkeypatch.setattr(module, "wav2wem", fake_wav2wem)
    monkeypatch.setattr(dpg_ctx_config(), "locate_wwise", lambda: "WwiseConsole")

    dlg = simple_dialog
    select_amx(dlg._t("actor_mixer"), next(bnk.query(node_type=ActorMixer)))
    file_dialogs.answer([wav])
    click(dlg.tag, "+ Add Sounds")
    click(dlg.tag, "Summon!")

    assert converted == [wav]
    play, _ = dlg.created[0]
    rsc = bnk[bnk[play.actions[0]].external_id]
    (snd,) = [bnk[c] for c in rsc.children]
    assert snd.source_id == calc_hash("my_sound")


def dpg_ctx_config():
    from yonder.gui.config import get_config

    return get_config()
