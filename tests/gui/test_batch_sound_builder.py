from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.types import ActorMixer, LayerContainer, RandomSequenceContainer, Soundbank
from yonder.enums import SoundType
from yonder.gui.dialogs.batch_sound_builder import (
    BatchGroup,
    create_batch_sound_builder_dialog,
)

from dpg_helpers import (
    click,
    click_remove,
    find_items,
    select_in_node_dialog,
    trigger,
)
from helpers import write_test_wem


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


@pytest.fixture
def builder(bnk: Soundbank, dpg_ctx):
    created = []
    dlg = create_batch_sound_builder_dialog(bnk, created.extend)
    dlg.created = created
    return dlg


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def groups_table(dlg) -> str:
    return dlg._w_groups._t("table")


def sounds_table(dlg) -> str:
    return dlg._w_soundfiles._table._t("table")


def select_group(dlg, idx: int) -> None:
    (button,) = [
        b
        for b in find_items(groups_table(dlg), type="mvButton")
        if dpg.get_item_user_data(b) == idx
    ]
    trigger(button, set_value=False)


def add_sounds(dlg, file_dialogs, sounds: list[Path]) -> None:
    file_dialogs.answer(sounds)
    click(dlg.tag, "+ Add Sounds")


def set_amx(dlg, bnk: Soundbank) -> ActorMixer:
    amx = next(bnk.query(node_type=ActorMixer))
    select_in_node_dialog(dlg._t("actormixer"), "Select ActorMixer", amx.id)
    return amx


def test_single_group(bnk: Soundbank, builder, file_dialogs, wems):
    dlg = builder
    set_amx(dlg, bnk)
    trigger(dlg._t("name"), "s100200300")
    add_sounds(dlg, file_dialogs, wems[:2])
    click(dlg.tag, "For the Horde!")

    assert message(dlg) == ""
    ((play, stop),) = dlg.created
    assert play.name == "Play_s100200300"
    assert stop.name == "Stop_s100200300"
    rsc = bnk[bnk[play.actions[0]].external_id]
    assert isinstance(rsc, RandomSequenceContainer)
    assert len(rsc.children) == 2

    # The dialog stays open until the user closes it
    assert dpg.get_item_label(dlg._t("button_okay")) == "Yay!"
    click(dlg.tag, "Yay!")
    assert not dpg.does_item_exist(dlg.tag)


def test_name_with_soundtype_prefix(builder):
    dlg = builder
    trigger(dlg._t("name"), "c100200300")
    assert dlg.groups[0].name == "100200300"
    assert dlg.groups[0].soundtype == SoundType.Character
    assert message(dlg) == ""

    trigger(dlg._t("name"), "my_sound")
    assert message(dlg) == "Name has non-standard format"


def test_name_from_first_file(bnk: Soundbank, builder, file_dialogs, wems):
    dlg = builder
    set_amx(dlg, bnk)
    trigger(dlg._t("name"), "")
    add_sounds(dlg, file_dialogs, wems[:1])
    click(dlg.tag, "For the Horde!")

    ((play, _),) = dlg.created
    assert play.name == "Play_s000000100"


def test_multiple_groups(bnk: Soundbank, builder, file_dialogs, wems):
    dlg = builder
    set_amx(dlg, bnk)
    trigger(dlg._t("name"), "s100200300")
    add_sounds(dlg, file_dialogs, wems[:1])

    click(dlg.tag, "Add Group")
    assert len(dlg.groups) == 2
    select_group(dlg, 1)
    trigger(dlg._t("name"), "s100200400")
    add_sounds(dlg, file_dialogs, wems[1:])

    assert dlg.groups[0].soundfiles == wems[:1]
    assert dlg.groups[1].soundfiles == wems[1:]

    click(dlg.tag, "For the Horde!")
    names = sorted(play.name for play, _ in dlg.created)
    assert names == ["Play_s100200300", "Play_s100200400"]
    bnk.solve()
    assert bnk.verify() <= 1


def test_validation(bnk: Soundbank, builder, file_dialogs, wems):
    from yonder.types import Event

    dlg = builder
    click(dlg.tag, "For the Horde!")
    assert message(dlg) == "ActorMixer of first group cannot be empty"

    set_amx(dlg, bnk)
    trigger(dlg._t("name"), "s100200300")
    click(dlg.tag, "For the Horde!")
    assert message(dlg) == "Group 100200300 has no files"

    add_sounds(dlg, file_dialogs, wems[:1])
    bnk.add_nodes(Event.new("Play_s100200300"))
    click(dlg.tag, "For the Horde!")
    assert message(dlg) == "Group 100200300 already exists in soundbank"

    click(dlg.tag, "Add Group")
    select_group(dlg, 1)
    trigger(dlg._t("name"), "s100200400")
    add_sounds(dlg, file_dialogs, wems[1:2])
    select_group(dlg, 0)
    trigger(dlg._t("name"), "s100200400")
    click(dlg.tag, "For the Horde!")
    assert message(dlg) == "Duplicate group 100200400"
    assert not dlg.created


def test_groups_from_files(builder, file_dialogs, tmp_path: Path):
    dlg = builder
    files = [
        write_test_wem(tmp_path / "audio" / "s100200300_a.wem", 0.2),
        write_test_wem(tmp_path / "audio" / "s100200300_b.wem", 0.2),
        write_test_wem(tmp_path / "audio" / "c400500600.wem", 0.2),
        write_test_wem(tmp_path / "audio" / "unnamed.wem", 0.2),
    ]
    dpg.set_value(dlg._t("bulk/start"), "000000500")
    dpg.set_value(dlg._t("bulk/step"), 10)

    file_dialogs.answer(files)
    click(dlg.tag, "Groups from Files")

    by_name = {(g.soundtype, g.name): g.soundfiles for g in dlg.groups}
    assert by_name[(SoundType.Sfx, "100200300")] == files[:2]
    assert by_name[(SoundType.Character, "400500600")] == files[2:3]
    assert by_name[(SoundType.Sfx, "000000500")] == files[3:]


def test_layers(bnk: Soundbank, builder, file_dialogs, wems):
    dlg = builder
    set_amx(dlg, bnk)
    trigger(dlg._t("name"), "s100200300")
    add_sounds(dlg, file_dialogs, wems)
    assert dlg.groups[0].layers == [0, 1, 2]

    # Move the last sound into the first layer
    row = dpg.get_item_children(dlg._t("layer_row_2"), slot=1)
    trigger(row[1], True)
    assert dlg.groups[0].layers == [0, 1, 0]
    assert [dpg.get_value(c) for c in row[1:]] == [True, False, False]

    click(dlg.tag, "For the Horde!")
    ((play, _),) = dlg.created
    rsc = bnk[bnk[play.actions[0]].external_id]
    lcs = [bnk[c] for c in rsc.children if isinstance(bnk[c], LayerContainer)]
    assert len(lcs) == 1


def test_remove_sound(builder, file_dialogs, wems):
    dlg = builder
    add_sounds(dlg, file_dialogs, wems)
    click_remove(sounds_table(dlg), 1)
    assert dlg.groups[0].soundfiles == [wems[0], wems[2]]
    assert dlg.groups[0].layers == [0, 1]


def test_remove_sound_keeps_layers_valid(builder, file_dialogs, wems):
    dlg = builder
    add_sounds(dlg, file_dialogs, wems)
    # The first two sounds play together
    trigger(dpg.get_item_children(dlg._t("layer_row_1"), slot=1)[1], True)
    assert dlg.groups[0].layers == [0, 0, 2]

    click_remove(sounds_table(dlg), 0)
    layers = dlg.groups[0].layers
    assert all(0 <= layer < len(layers) for layer in layers)
    assert layers[0] != layers[1]


def test_clear_sounds(builder, file_dialogs, wems):
    dlg = builder
    add_sounds(dlg, file_dialogs, wems)
    click(dlg.tag, "Clear")
    assert dlg.groups[0].soundfiles == []
    assert dlg.groups[0].layers == []


def test_remove_selected_group(builder, file_dialogs, wems):
    dlg = builder
    dlg.groups[0].name = "100200300"
    click(dlg.tag, "Add Group")
    select_group(dlg, 1)
    trigger(dlg._t("name"), "s100200400")

    click_remove(groups_table(dlg), 1)
    assert [g.name for g in dlg.groups] == ["100200300"]

    # Edits must go to a group that still exists
    trigger(dlg._t("name"), "s100200500")
    assert [g.name for g in dlg.groups] == ["100200500"]


def test_default_groups(bnk: Soundbank, dpg_ctx, wems):
    groups = [BatchGroup("100200300", soundfiles=wems[:1], layers=[0])]
    dlg = create_batch_sound_builder_dialog(bnk, None, groups)
    assert dpg.get_value(dlg._t("name")) == "100200300"
    assert dlg._w_soundfiles.audiofiles == wems[:1]


def test_remove_group_before_selected(builder):
    dlg = builder
    dlg.groups[0].name = "100200300"
    click(dlg.tag, "Add Group")
    select_group(dlg, 1)
    trigger(dlg._t("name"), "s100200400")

    click_remove(groups_table(dlg), 0)
    assert dpg.get_value(dlg._t("name")) == "100200400"
    trigger(dlg._t("name"), "s100200500")
    assert [g.name for g in dlg.groups] == ["100200500"]


def test_remove_last_group(builder):
    dlg = builder
    click_remove(groups_table(dlg), 0)
    assert len(dlg.groups) == 1
    assert dlg._w_groups.items == dlg.groups
    trigger(dlg._t("name"), "s100200500")
    assert dlg.groups[0].name == "100200500"
