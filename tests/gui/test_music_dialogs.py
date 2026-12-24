"""Dialogs that create new music structures."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import GroupType, PropID
from yonder.hash import calc_hash
from yonder.types import MusicSwitchContainer, MusicTrack, Soundbank
from yonder.types.base_types import MusicTransitionRule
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


def set_track_rules(matrix) -> None:
    """Rules between tracks, as the transition matrix creates them."""
    any_rule = MusicTransitionRule()
    two_to_zero = MusicTransitionRule()
    two_to_zero.source_ids = ["Track #2"]
    two_to_zero.destination_ids = ["Track #0"]
    from_one = MusicTransitionRule()
    from_one.source_ids = ["Track #1"]
    matrix.rules[:] = [any_rule, two_to_zero, from_one]
    matrix._on_transition_rules_changed(matrix.tag, matrix.rules, None)


def check_track_rules(rules) -> None:
    """Track 1 was removed: its rule is gone and track 2 moved down."""
    assert [(r.source_ids, r.destination_ids) for r in rules] == [
        ([-1], [-1]),
        (["Track #1"], ["Track #0"]),
    ]


def test_boss_track_remove_track(bnk: Soundbank, boss_dialog, file_dialogs, wems):
    from dpg_helpers import click_remove

    dlg = boss_dialog
    file_dialogs.answer(wems)
    click(dlg.tag, "+ Add Tracks")
    click_remove(dlg._players._table._t("table"), 0)
    assert [b.track.track for b in dlg.bgm_tracks] == wems[1:]
    assert dlg.phase_transition_matrix.targets == ["Track #0"]
    # Per track settings follow the tracks
    assert dpg.does_item_exist(dlg._t("play_intro:0"))
    assert not dpg.does_item_exist(dlg._t("play_intro:1"))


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


# === Area bgm ===


@pytest.fixture
def area_bnk(empty_bank: Soundbank) -> Soundbank:
    master = MusicSwitchContainer.new(
        empty_bank.new_id(),
        [("BgmPlaceType", GroupType.State), ("CommonPlaceType", GroupType.State)],
    )
    master.add_branch(["*", "*"], 0)
    empty_bank.add_nodes(master)
    empty_bank.save()
    return empty_bank


@pytest.fixture
def area_dialog(area_bnk: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.create_area_bgm_dialog import create_area_bgm_dialog

    created = []
    dlg = create_area_bgm_dialog(area_bnk, created.append)
    dlg.created = created
    return dlg


def tracks_table(dlg):
    (table,) = [
        t
        for t in find_items(dlg.tag, type="mvTable")
        if find_items(t, label="+ Add Branch", type="mvButton")
    ]
    return table


def add_branch(dlg, file_dialogs, regular: Path = None, battle: Path = None):
    table = tracks_table(dlg)
    click(table, "+ Add Branch")
    if regular or battle:
        open_buttons = [
            b
            for b in find_items(table, type="mvImageButton")
            if getattr(dpg.get_item_callback(b), "__name__", "") == "select_file"
        ]
        # Two per branch, regular first
        for button, path in zip(open_buttons[-2:], [regular, battle]):
            if path:
                file_dialogs.answer(path)
                trigger(button, set_value=False)


def select_area_master(dlg, bnk: Soundbank) -> MusicSwitchContainer:
    return select_master(dlg, bnk)


def set_location(dlg, *values: str) -> None:
    for idx, val in enumerate(values):
        trigger(dlg._area_state_widgets[idx]._t("input"), val)


def area_message(dlg) -> str:
    return message(dlg)


def test_area_bgm(area_bnk: Soundbank, area_dialog, file_dialogs, wems):
    dlg = area_dialog
    master = select_area_master(dlg, area_bnk)
    set_location(dlg, "Bgm_000_Green")
    add_branch(dlg, file_dialogs, *wems)
    assert dlg._bgm_tracks[0].regular.track == wems[0]
    assert dlg._bgm_tracks[0].battle.track == wems[1]

    click(dlg.tag, "Let there be light!")
    (nodes,) = dlg.created
    assert not dpg.does_item_exist(dlg.tag)

    flat = master.get_flat_tree(string_keys=False)
    area_msc = bnk_node = area_bnk[flat[(calc_hash("Bgm_000_Green"), 0)]]
    assert bnk_node is nodes[0]
    assert area_msc.has_argument("TimeZone")
    assert area_msc.has_argument("FieldBattleState")
    assert len(list(area_bnk.query(node_type=MusicTrack))) >= 2

    area_bnk.solve()
    assert area_bnk.verify() <= 1


def test_area_bgm_validation(area_bnk: Soundbank, area_dialog, file_dialogs, wems):
    dlg = area_dialog
    click(dlg.tag, "Let there be light!")
    assert area_message(dlg) == "Select MusicSwitchContainer first"

    select_area_master(dlg, area_bnk)
    add_branch(dlg, file_dialogs, *wems)
    click(dlg.tag, "Let there be light!")
    assert area_message(dlg) == "Location state path not specified"
    assert not dlg.created


def test_area_bgm_without_tracks(area_bnk: Soundbank, area_dialog):
    dlg = area_dialog
    select_area_master(dlg, area_bnk)
    set_location(dlg, "Bgm_000_Green")
    click(dlg.tag, "Let there be light!")
    assert area_message(dlg) == "No tracks added"


def test_area_bgm_redundant_paths(area_bnk: Soundbank, area_dialog, file_dialogs, wems):
    dlg = area_dialog
    select_area_master(dlg, area_bnk)
    set_location(dlg, "Bgm_000_Green")
    add_branch(dlg, file_dialogs, *wems)
    add_branch(dlg, file_dialogs, *wems)
    click(dlg.tag, "Let there be light!")
    assert not dlg.created
    assert area_message(dlg) == "State path 1 is redundant"


def test_area_bgm_missing_track(area_bnk: Soundbank, area_dialog, file_dialogs, wems):
    dlg = area_dialog
    select_area_master(dlg, area_bnk)
    set_location(dlg, "Bgm_000_Green")
    add_branch(dlg, file_dialogs)
    click(dlg.tag, "Let there be light!")
    assert not dlg.created
    assert area_message(dlg) == "Branch 0 has no regular track"

    # The battle track is optional
    dlg._bgm_tracks[0].regular.track = wems[0]
    click(dlg.tag, "Let there be light!")
    assert dlg.created
    (track,) = area_bnk.query(node_type=MusicTrack)
    assert track.source_ids == [200]


@pytest.mark.xfail(
    strict=True, reason="BUG: resetting a location state to * still counts as set"
)
def test_area_bgm_reset_location(area_bnk: Soundbank, area_dialog, file_dialogs, wems):
    dlg = area_dialog
    select_area_master(dlg, area_bnk)
    add_branch(dlg, file_dialogs, *wems)
    set_location(dlg, "Bgm_000_Green")
    set_location(dlg, "*")
    click(dlg.tag, "Let there be light!")
    assert not dlg.created
    assert area_message(dlg) == "Location state path not specified"


def test_area_bgm_clear_branches(area_dialog, file_dialogs):
    dlg = area_dialog
    add_branch(dlg, file_dialogs)
    add_branch(dlg, file_dialogs)
    click(tracks_table(dlg), "Clear")
    assert dlg._bgm_tracks == []


def test_area_bgm_remove_branch(area_dialog, file_dialogs):
    from dpg_helpers import click_remove

    dlg = area_dialog
    for _ in range(3):
        add_branch(dlg, file_dialogs)
    assert len(dlg._local_transitions_matrix.targets) == 3

    set_track_rules(dlg._local_transitions_matrix)
    click_remove(tracks_table(dlg), 1)
    assert len(dlg._bgm_tracks) == 2
    assert dlg._local_transitions_matrix.targets == ["Track #0", "Track #1"]
    check_track_rules(dlg.local_transitions)


@pytest.mark.xfail(
    strict=True,
    reason="BUG: renamed local states are not stored in the states table",
)
def test_area_bgm_local_states(area_dialog):
    from dpg_helpers import click_remove

    dlg = area_dialog
    table = dlg._area_states_table
    assert dlg.area_args == ["TimeZone", "FieldBattleState"]

    click(dlg.tag, "+ Add State")
    assert dlg.area_args == ["TimeZone", "FieldBattleState", "<empty>"]
    trigger(dlg._local_state_widgets[2]._t("input"), "OutdoorIndoor")
    assert dlg.area_args == ["TimeZone", "FieldBattleState", "OutdoorIndoor"]

    click_remove(table._t("table"), 0)
    assert dlg.area_args == ["FieldBattleState", "OutdoorIndoor"]
    # The rows are rebuilt from the table's items
    assert table.items == dlg.area_args


def test_boss_track_remove_track_rules(boss_dialog, file_dialogs, tmp_path: Path):
    from dpg_helpers import click_remove

    dlg = boss_dialog
    wems = [
        write_test_wem(tmp_path / "audio" / f"{300 + i}.wem", 0.5) for i in range(3)
    ]
    file_dialogs.answer(wems)
    click(dlg.tag, "+ Add Tracks")

    set_track_rules(dlg.phase_transition_matrix)
    click_remove(dlg._players._table._t("table"), 1)
    check_track_rules(dlg.phase_transitions)
