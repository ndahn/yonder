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


def right_click(item: int | str) -> None:
    """Run the click handlers bound to an item, like dpg does for a right click."""
    from dpg_helpers import call_dpg_callback

    registry = dpg.get_item_info(item)["handlers"]
    for handler in dpg.get_item_children(registry, slot=1):
        if dpg.get_item_type(handler).endswith("mvClickedHandler"):
            call_dpg_callback(
                dpg.get_item_callback(handler),
                handler,
                (dpg.mvMouseButton_Right, item),
                dpg.get_item_user_data(handler),
            )


def cell_buttons(matrix) -> list[list[int | str]]:
    """The matrix's cell buttons by source row, the first row and column are "any"."""
    from dpg_helpers import find_items

    rows = dpg.get_item_children(matrix.tag, slot=1)
    return [find_items(row, type="mvButton") for row in rows]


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


def test_transition_matrix_picks_most_specific_rules():
    from yonder.gui.widgets.transition_matrix import add_transition_matrix
    from yonder.types.base_types import MusicTransitionRule

    def rule(src: list[int], dst: list[int]) -> MusicTransitionRule:
        r = MusicTransitionRule()
        r.source_ids, r.destination_ids = src, dst
        return r

    rules = [
        rule([-1], [-1]),
        rule([5], [-1]),
        rule([-1], [7]),
        rule([5], [7]),
        rule([5], [7]),
        rule([8], [8]),
    ]
    best = add_transition_matrix._find_best_rules(rules, [-1, 5, 7, 9])

    assert best[5, 7] == (3, rules[3])
    assert best[5, 9][0] == 1
    assert best[9, 7][0] == 2
    assert best[9, 9][0] == 0
    # The wildcard row and column count as exact matches of rules with wildcards
    assert best[-1, 7][0] == 2

    best = add_transition_matrix._find_best_rules(rules[5:], [7, 8])
    assert list(best) == [(8, 8)]


def test_transition_matrix_add_and_edit_rule(dpg_ctx):
    from yonder.gui.widgets.transition_matrix import add_transition_matrix
    from yonder.types.base_types import MusicTransitionRule

    any_rule = MusicTransitionRule()
    changes = []
    with dpg.window():
        matrix = add_transition_matrix(
            [any_rule], [11, 12], lambda s, rules, u: changes.append(list(rules))
        )

    # Rows and columns: any, 11, 12
    cells = cell_buttons(matrix)
    assert len(cells) == 3 and all(len(row) == 3 for row in cells)

    # Add a rule for 11 -> 12 through the context menu
    right_click(cells[1][2])
    trigger(find_item_by_label(matrix._t("context_menu"), "Add rule"), set_value=False)
    dlg = matrix._t("add_rule_dialog")
    trigger(f"{dlg}/edit_transition/src_transition_time", 2000)
    click(dlg, "Okay")

    assert len(matrix.rules) == 2
    new_rule = matrix.rules[1]
    assert (new_rule.source_ids, new_rule.destination_ids) == ([11], [12])
    assert new_rule.source_transition_rule.transition_time == 2000
    assert changes

    # Clicking the cell edits the most specific rule
    cells = cell_buttons(matrix)
    assert dpg.get_item_user_data(cells[1][2]) is new_rule
    assert dpg.get_item_user_data(cells[2][1]) is any_rule
    trigger(cells[1][2], set_value=False)
    dlg = matrix._t(f"edit_rule_dialog_{id(new_rule)}")
    trigger(f"{dlg}/edit_transition/dst_transition_time", 700)
    click(dlg, "Okay")
    assert len(matrix.rules) == 2
    assert new_rule.destination_transition_rule.transition_time == 700

    # The any -> any rule cannot be deleted
    cells = cell_buttons(matrix)
    right_click(cells[0][0])
    trigger(
        find_item_by_label(matrix._t("context_menu"), "Delete rule"), set_value=False
    )
    assert matrix.rules[0] is any_rule

    right_click(cells[1][2])
    trigger(
        find_item_by_label(matrix._t("context_menu"), "Delete rule"), set_value=False
    )
    assert matrix.rules == [any_rule]


def test_transition_matrix_shares_one_tooltip(dpg_ctx):
    from dpg_helpers import find_items
    from yonder.gui.widgets.transition_matrix import add_transition_matrix
    from yonder.types.base_types import MusicTransitionRule

    rule = MusicTransitionRule()
    rule.source_ids = [11]
    rule.destination_ids = [12]
    with dpg.window():
        matrix = add_transition_matrix([MusicTransitionRule(), rule], [11, 12])

    def tooltip_lines() -> list[str]:
        texts = dpg.get_item_children(matrix._tooltip, slot=1)
        return [dpg.get_value(t) for t in texts]

    def tooltip_target() -> int:
        # Tooltips show for the item right before them
        row = dpg.get_item_children(dpg.get_item_parent(matrix._tooltip), slot=1)
        return row[row.index(matrix._tooltip) - 1]

    # The tooltip moves to the hovered cell and describes its rule
    cells = cell_buttons(matrix)
    matrix._on_cell_hovered(None, cells[1][2])
    assert tooltip_target() == cells[1][2]
    assert tooltip_lines()[:2] == ["Rule #1", "11 -> 12"]

    matrix._on_cell_hovered(None, cells[2][1])
    assert tooltip_target() == cells[2][1]
    assert tooltip_lines()[:2] == ["Rule #0", "any -> any"]
    assert len(find_items(matrix.tag, type="mvTooltip")) == 1

    # Regenerating removes it along with the cells, the next hover brings it back
    matrix.regenerate()
    cells = cell_buttons(matrix)
    matrix._on_cell_hovered(None, cells[1][2])
    assert tooltip_target() == cells[1][2]


def find_item_by_label(root: int | str, label: str) -> int | str:
    from dpg_helpers import find_item

    return find_item(root, label=label)


# === Compare nodes ===


def shown_lines(dlg, side: str) -> list[tuple[str, str]]:
    """(line number, text) of each line shown on one side of the comparison."""
    ret = []
    for row in dpg.get_item_children(dlg._t(f"node_{side}_lines"), slot=1):
        texts = [dpg.get_value(t) for t in dpg.get_item_children(row, slot=1)]
        if len(texts) == 1:
            texts.insert(0, "")
        ret.append((texts[0].strip(), texts[1]))
    return ret


def test_compare_nodes(demo: Soundbank, dpg_ctx, clipboard):
    from yonder.gui.dialogs.compare_nodes_dialog import compare_nodes_dialog

    a = demo[1002]
    b = demo[1003]
    pinned = []
    dlg = compare_nodes_dialog(a, b, pin_callback=pinned.append)

    lines_a = shown_lines(dlg, "a")
    lines_b = shown_lines(dlg, "b")
    assert [text for _, text in lines_a if text] == a.json().splitlines()
    assert [text for _, text in lines_b if text] == b.json().splitlines()
    assert lines_a[0] == ("0", a.json().splitlines()[0])

    # Only the differences, with their correct line numbers
    trigger(dlg._t("differences_only"), True)
    trigger(dlg._t("diff_context"), 1)
    json_a = a.json().splitlines()
    for num, text in shown_lines(dlg, "a"):
        if num:
            assert json_a[int(num)] == text
    assert len(shown_lines(dlg, "a")) < len(json_a)

    click(dlg.tag, "Swap")
    assert dlg.node_a is b and dlg.node_b is a

    menu = dlg._t("context_popup_left")
    from dpg_helpers import find_item

    trigger(find_item(menu, label="Pin"), set_value=False)
    trigger(find_item(menu, label="Copy"), set_value=False)
    assert pinned == [b]
    assert clipboard[-1] == b.json()


def test_compare_nodes_single(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.compare_nodes_dialog import compare_nodes_dialog

    a = demo[1002]
    dlg = compare_nodes_dialog(node_a=a)
    assert dpg.get_value(dlg._t("node_a_title")) == str(a)
    assert len(shown_lines(dlg, "a")) == len(a.json().splitlines())
    assert not shown_lines(dlg, "b")

    dlg.swap()
    assert dpg.get_value(dlg._t("node_b_title")) == str(a)
    assert not dpg.get_value(dlg._t("node_a_title"))
    assert not shown_lines(dlg, "a")


# === Loop point candidates ===


@pytest.fixture
def loop_signal():
    import numpy as np

    # A few seconds of a chord that repeats every second
    framerate = 8000
    t = np.arange(4 * framerate) / framerate
    sig = 0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 3 * t)
    return sig.astype(np.float32), framerate


def test_loop_candidates_apply(dpg_ctx, loop_signal):
    from yonder.gui.dialogs.loop_point_candidates_dialog import (
        loop_point_candidates_dialog,
    )

    sig, framerate = loop_signal
    applied = []
    dlg = loop_point_candidates_dialog(
        sig, framerate, on_apply=lambda s, loop, u: applied.append(loop)
    )
    candidates = dlg._candidates
    assert candidates
    assert dlg.selected_index == 0
    for c in candidates:
        assert 0.0 <= c.start <= c.end <= 4000.0

    # Editing a row selects it, bounds stay ordered and on the signal
    last = len(candidates) - 1
    trigger(candidates[last].end_input, 99999.0)
    assert dlg.selected_index == last
    assert candidates[last].end == pytest.approx(4000.0)
    trigger(candidates[last].start_input, 5000.0)
    assert candidates[last].start == candidates[last].end

    trigger(candidates[last].start_input, 1000.0)
    click(dlg.tag, "Apply")
    assert applied == [(1000.0, pytest.approx(4000.0))]
    assert not dpg.does_item_exist(dlg.tag)


def test_loop_candidates_current(dpg_ctx, loop_signal):
    from yonder.gui.dialogs.loop_point_candidates_dialog import (
        loop_point_candidates_dialog,
    )

    sig, framerate = loop_signal
    dlg = loop_point_candidates_dialog(
        sig, framerate, current_loop_points=(500.0, 3500.0)
    )
    current = dlg._candidates[0]
    assert (current.start, current.end) == (500.0, 3500.0)
    assert not current.editable
    assert dlg.loop_points == (500.0, 3500.0)

    # The rows are a radio group
    trigger(current.check, False)
    assert dpg.get_value(current.check)
    if len(dlg._candidates) > 1:
        trigger(dlg._candidates[1].check, True)
        assert dlg.selected_index == 1
        assert not dpg.get_value(current.check)

    # Searching again without refining keeps the current loop as the first row
    trigger(dlg._t("mode_refine"), False)
    assert dlg._candidates[0].label == "Current"
    dlg.close()
