"""Dialogs that create new music structures."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import GroupType, PropID
from yonder.hash import calc_hash
from yonder.types import MusicSwitchContainer, MusicTrack, Soundbank
from yonder.gui.dialogs.create_boss_track_dialog import create_boss_track_dialog

from dpg_helpers import click, find_items, select_in_node_dialog, trigger, walk
from helpers import write_test_wem


@pytest.fixture
def bnk(empty_bank: Soundbank) -> Soundbank:
    master = MusicSwitchContainer.new(
        empty_bank.new_id(),
        [("BgmEnemyType", GroupType.State), ("BossBattleState", GroupType.State)],
    )
    # Vanilla trees are never empty, which also fails verification
    master.add_branch(["*", "*"], 0)
    empty_bank.add_nodes(master)
    empty_bank.save()
    return empty_bank


@pytest.fixture
def wems(tmp_path: Path) -> list[Path]:
    return [
        write_test_wem(tmp_path / "audio" / f"{200 + i}.wem", 1.0, 220 * (i + 1))
        for i in range(2)
    ]


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def find_by_suffix(root, suffix: str, type: str = None):
    """Items below root whose alias ends with suffix."""
    return [
        item
        for item in walk(root)
        if str(dpg.get_item_alias(item) or "").endswith(suffix)
        and (not type or dpg.get_item_type(item).endswith(type))
    ]


@pytest.fixture
def boss_dialog(bnk: Soundbank, dpg_ctx):
    created = []
    dlg = create_boss_track_dialog(
        bnk, lambda name, nodes: created.append((name, nodes))
    )
    dlg.created = created
    return dlg


def select_master(dlg, bnk: Soundbank) -> MusicSwitchContainer:
    master = next(bnk.query(node_type=MusicSwitchContainer))
    (selector,) = find_by_suffix(dlg.tag, "/select_button", "mvImageButton")
    tag = dpg.get_item_alias(selector).removesuffix("/select_button")
    select_in_node_dialog(tag, "Select Node", master.id)
    return master


def test_boss_track(bnk: Soundbank, boss_dialog, file_dialogs, wems):
    dlg = boss_dialog
    master = select_master(dlg, bnk)
    trigger(dlg._bgm_enemy_type_widget._t("input"), "MyBoss")

    file_dialogs.answer(wems)
    click(dlg.tag, "+ Add Tracks")
    assert len(dlg.bgm_tracks) == 2
    assert [b.track.track for b in dlg.bgm_tracks] == wems

    click(dlg.tag, "Bring the heat!")
    ((name, nodes),) = dlg.created
    assert name == "MyBoss"
    assert not dpg.does_item_exist(dlg.tag)

    flat = master.get_flat_tree(string_keys=False)
    boss_id = flat[(calc_hash("MyBoss"), 0)]
    boss: MusicSwitchContainer = bnk[boss_id]
    assert boss.has_argument("BossBattleState")

    # The phase transition placeholders were replaced by actual nodes
    for rule in boss.music_trans_node_params.transition_rules:
        for nid in rule.source_ids + rule.destination_ids:
            assert nid in (-1, 0) or nid in bnk

    bnk.solve()
    assert bnk.verify() <= 1


def test_boss_track_validation(bnk: Soundbank, boss_dialog, file_dialogs, wems):
    dlg = boss_dialog
    click(dlg.tag, "Bring the heat!")
    assert message(dlg) == "Select MusicSwitchContainer first"

    click(dlg.tag, "State Path")
    assert message(dlg) == "Select MusicSwitchContainer first"

    select_master(dlg, bnk)
    click(dlg.tag, "Bring the heat!")
    assert message(dlg) == "BgmEnemyType not set"

    trigger(dlg._bgm_enemy_type_widget._t("input"), "MyBoss")
    click(dlg.tag, "Bring the heat!")
    assert message(dlg) == "No tracks added"

    file_dialogs.answer(wems[:1])
    click(dlg.tag, "+ Add Tracks")
    trigger(dlg._t("play_intro:0"), True)
    click(dlg.tag, "Bring the heat!")
    assert message(dlg) == "Track #0 has intro enabled but no loop_start"
    assert not dlg.created


def test_boss_track_rejects_other_msc(bnk: Soundbank, boss_dialog):
    other = MusicSwitchContainer.new(
        bnk.new_id(), [("PlayerLocation", GroupType.State)]
    )
    bnk.add_nodes(other)
    boss_dialog._on_music_switch_container_selected(None, other.id, None)
    assert message(boss_dialog) == "MSC does not have a BgmEnemyType argument"
    assert boss_dialog.msc is None


def test_boss_track_remove_track(bnk: Soundbank, boss_dialog, file_dialogs, wems):
    from dpg_helpers import click_remove

    dlg = boss_dialog
    file_dialogs.answer(wems)
    click(dlg.tag, "+ Add Tracks")
    click_remove(dlg._players._table._t("table"), 0)
    assert [b.track.track for b in dlg.bgm_tracks] == wems[1:]
    # Per track settings follow the tracks
    assert dpg.does_item_exist(dlg._t("play_intro:0"))
    assert not dpg.does_item_exist(dlg._t("play_intro:1"))


@pytest.mark.xfail(
    strict=True,
    reason="BUG: the properties of the boss bgm dialog are ignored",
)
def test_boss_track_properties(bnk: Soundbank, boss_dialog, file_dialogs, wems):
    dlg = boss_dialog
    master = select_master(dlg, bnk)
    trigger(dlg._bgm_enemy_type_widget._t("input"), "MyBoss")
    file_dialogs.answer(wems[:1])
    click(dlg.tag, "+ Add Tracks")

    dlg._properties.properties = {PropID.Volume: -3.0}
    click(dlg.tag, "Bring the heat!")

    boss = bnk[master.get_flat_tree(string_keys=False)[(calc_hash("MyBoss"), 0)]]
    assert boss.get_property(PropID.Volume) == -3.0
    # Not applied to the tracks as well, which would double the effect
    for track in bnk.query(node_type=MusicTrack):
        assert track.get_property(PropID.Volume, 0.0) == 0.0
