"""Small editing dialogs opened from other widgets."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import MusicRandomSequenceContainer, Soundbank

from dpg_helpers import click, new_windows, select_in_node_dialog, trigger


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


# === State path dialog ===


def test_state_path_dialog_names(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.edit_state_path_dialog import edit_state_path_dialog

    paths = []
    dlg = edit_state_path_dialog(
        demo,
        ["BgmEnemyType", "BgmBossPhase"],
        lambda s, keys, node_id: paths.append(keys),
        state_path=["*", "*"],
        hide_node_id=True,
    )
    trigger(dlg._t("arg_BgmEnemyType") + "/input", "yonder_enemy")
    click(dlg.tag, "Okay")

    assert paths == [["yonder_enemy", "*"]]
    assert not dpg.does_item_exist(dlg.tag)


def test_state_path_dialog_requires_node(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.edit_state_path_dialog import edit_state_path_dialog

    paths = []
    dlg = edit_state_path_dialog(
        demo, ["BgmEnemyType"], lambda *args: paths.append(args)
    )
    click(dlg.tag, "Okay")
    assert not paths
    assert dpg.is_item_shown(dlg._t("notification"))


def test_decision_tree_add_branch(demo: Soundbank, dpg_ctx):
    from yonder.gui.widgets.decision_tree_editor import add_decision_tree_editor

    msc = demo[2010]
    mrsc = MusicRandomSequenceContainer.new(2030)
    demo.add_nodes(mrsc)

    with dpg.window():
        editor = add_decision_tree_editor(msc, None, bnk=demo)

    before = set(dpg.get_windows())
    click(editor.tag, "+ Branch")
    (dlg,) = new_windows(before)

    # The argument's name is not in the lookup table here
    (arg_input,) = [
        a
        for a in dpg.get_aliases()
        if a.startswith(f"{dlg}/arg_") and a.endswith("/input")
    ]
    trigger(arg_input, "yonder_music_b")
    select_in_node_dialog(f"{dlg}/node", "Select Node", mrsc.id)
    click(dlg, "Okay")

    tree = msc.get_flat_tree(string_keys=False)
    assert tree[(calc_hash("yonder_music_b"),)] == mrsc.id
    assert mrsc.parent == msc.id


# === Transition dialog and matrix ===


@pytest.mark.parametrize("targets", [[11, 12], ["Track #0", "Track #1"]])
def test_transition_dialog(dpg_ctx, targets: list):
    from yonder.enums import CurveInterpolation
    from yonder.gui.dialogs.edit_transition_dialog import edit_transition_dialog
    from yonder.types.base_types import MusicTransitionRule

    rule = MusicTransitionRule()
    changes = []
    dlg = edit_transition_dialog(
        rule, targets, lambda s, r, u: changes.append((r, u)), user_data=5
    )

    trigger(dlg._t("edit_transition/src_transition_time"), 1500)
    trigger(dlg._t("edit_transition/dst_fade_offset"), -200)
    trigger(dlg._t("edit_transition/dst_fade_curve"), CurveInterpolation.SCurve.name)

    # Replace "any" with the second target
    trigger(dlg._t("source_ids_add_item"), str(targets[1]))
    click(dlg._t("src_ids_table"), "+")
    assert rule.source_ids == [-1], "edits only apply on okay"

    click(dlg.tag, "Okay")
    assert changes == [(rule, 5)]
    assert rule.source_ids == [targets[1]]
    assert rule.destination_ids == [-1]
    assert rule.source_transition_rule.transition_time == 1500
    assert rule.destination_transition_rule.fade_offet == -200
    assert rule.destination_transition_rule.fade_curve == CurveInterpolation.SCurve
    assert not dpg.does_item_exist(dlg.tag)


def test_transition_dialog_remove_id(dpg_ctx):
    from yonder.gui.dialogs.edit_transition_dialog import edit_transition_dialog
    from yonder.types.base_types import MusicTransitionRule

    rule = MusicTransitionRule()
    rule.destination_ids = [11, 12]
    dlg = edit_transition_dialog(rule, [11, 12], lambda *_: None)

    table = dlg._t("dst_ids_table")
    click_row = dpg.get_item_children(table, slot=1)[0]
    click(click_row, "-")
    click(dlg.tag, "Okay")
    assert rule.destination_ids == [12]
