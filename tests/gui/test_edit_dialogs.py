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
