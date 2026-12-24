"""The attribute widgets of the node panel."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.types import HIRCNode, Soundbank

from dpg_helpers import click, find_items, trigger


class NodePanel:
    """Widgets for a single node, recording the panel's callbacks."""

    def __init__(self, bnk: Soundbank, node: HIRCNode):
        from yonder.gui.panels.node_widgets import create_node_widgets

        self.bnk = bnk
        self.node = node
        self.changed: list[HIRCNode] = []
        self.selected: list[HIRCNode | int] = []
        self.structure_changed = 0
        self.pinned: list[list[HIRCNode]] = []

        def on_structure_changed() -> None:
            self.structure_changed += 1

        with dpg.window() as self.window:
            self.tag = create_node_widgets(
                bnk,
                node,
                lambda s, n, u: self.changed.append(n),
                lambda s, n, u: self.selected.append(n),
                on_structure_changed,
                self.pinned.append,
            )


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


def node_of_type(bnk: Soundbank, type_name: str) -> HIRCNode:
    return next(n for n in bnk if n.type_name == type_name)


# === Switch container ===


def test_switch_container_add_node(demo: Soundbank, dpg_ctx):
    from yonder.types import Sound

    sc = node_of_type(demo, "SwitchContainer")
    switch = sc.switch_groups[0]
    snd = Sound.new(demo.new_id())
    demo.add_nodes(snd)

    panel = NodePanel(demo, sc)
    switch_tag = f"{panel.tag}/node_{sc.id}/switch_{switch.switch_id}"
    click(switch_tag, "+ Add Node")
    # The new row has no node yet
    assert 0 not in sc.children
    assert 0 not in sc.get_nodes_for_switch(switch.switch_id)

    pick_node(switch_tag, snd.id)
    assert snd.id in sc.get_nodes_for_switch(switch.switch_id)
    assert snd.id in sc.children
    assert snd.parent == sc.id
    assert any(p.node_id == snd.id for p in sc.switch_params)
    assert panel.changed
    demo.solve()
    assert demo.verify() <= 1


def test_switch_container_remove_node(demo: Soundbank, dpg_ctx):
    from dpg_helpers import click_remove

    sc = node_of_type(demo, "SwitchContainer")
    switch = next(g for g in sc.switch_groups if g.nodes)
    (nid,) = switch.nodes

    panel = NodePanel(demo, sc)
    switch_tag = f"{panel.tag}/node_{sc.id}/switch_{switch.switch_id}"
    (table,) = [t for t in find_items(switch_tag, type="mvTable")]
    click_remove(table, 0)

    assert sc.get_nodes_for_switch(switch.switch_id) == []
    # Still a child, it is just not assigned to any switch
    assert nid in sc.children
    demo.solve()
    assert demo.verify() <= 1


# === Hierarchy ===


def row_widgets(anchor: str, type: str) -> list[int | str]:
    """Widgets in the same row as the given text item."""
    return find_items(dpg.get_item_parent(anchor), type=type)


def select_buttons(root: int | str) -> list[str]:
    return [
        str(dpg.get_item_alias(b))
        for b in find_items(root, type="mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("/select_button")
    ]


def pick_node(root: int | str, node_id: int, index: int = -1) -> None:
    """Pick a node with one of the node selectors below root."""
    from dpg_helpers import select_in_node_dialog

    selector = select_buttons(root)[index].removesuffix("/select_button")
    select_in_node_dialog(selector, "Select Node", node_id)


def test_change_actor_mixer(demo: Soundbank, dpg_ctx):
    from yonder.gui.widgets import DpgItem
    from yonder.types import ActorMixer
    from dpg_helpers import new_windows

    old_amx, new_amx = demo.query(node_type=ActorMixer)
    snd = demo[1002]
    root = demo[1001]
    assert root.parent == old_amx.id

    panel = NodePanel(demo, snd)
    (button,) = [
        b
        for b in row_widgets(f"{panel.tag}/amx_is", "mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("/select_button")
    ]
    before = set(dpg.get_windows())
    trigger(button, set_value=False)
    (dialog,) = [
        w for w in new_windows(before) if dpg.get_item_label(w) == "Select ActorMixer"
    ]
    dlg = DpgItem.get_instance(dialog)
    trigger(dlg._row_tags[new_amx.id].selectable, True)
    click(dialog, "Okay")

    # The branch root is what hangs below the actor mixer
    assert root.parent == new_amx.id
    assert root.id in new_amx.children
    assert root.id not in old_amx.children
    assert panel.structure_changed
    demo.solve()
    assert demo.verify() <= 1


def test_change_parent(demo: Soundbank, dpg_ctx):
    snd = demo[1002]
    old_parent = demo[1001]
    new_parent = demo[1020]

    panel = NodePanel(demo, snd)
    pick_node(dpg.get_item_parent(f"{panel.tag}/parent_is"), new_parent.id)

    assert snd.parent == new_parent.id
    assert snd.id in new_parent.children
    assert snd.id not in old_parent.children
    assert panel.structure_changed
    demo.solve()
    assert demo.verify() <= 1


def test_change_parent_invalid(demo: Soundbank, dpg_ctx, logged_errors):
    snd = demo[1002]
    old_parent = demo[1001]
    evt = next(n for n in demo if n.type_name == "Event")

    panel = NodePanel(demo, snd)
    pick_node(dpg.get_item_parent(f"{panel.tag}/parent_is"), evt.id)

    # Nothing changed
    assert snd.parent == old_parent.id
    assert snd.id in old_parent.children
    assert logged_errors
    logged_errors.clear()


# === Actions ===


def test_action_change_target(demo: Soundbank, dpg_ctx):
    play = demo[1030]
    new_target = demo[1020]

    panel = NodePanel(demo, play)
    (target_text,) = [
        t
        for t in find_items(panel.tag, type="mvText")
        if dpg.get_value(t) == "Target: "
    ]
    pick_node(dpg.get_item_parent(target_text), new_target.id)
    assert play.external_id == new_target.id
    assert panel.structure_changed


def test_action_change_target_invalid(demo: Soundbank, dpg_ctx, logged_errors):
    play = demo[1030]
    target = play.external_id

    panel = NodePanel(demo, play)
    (target_text,) = [
        t
        for t in find_items(panel.tag, type="mvText")
        if dpg.get_value(t) == "Target: "
    ]
    # Actions can't target other actions
    pick_node(dpg.get_item_parent(target_text), demo[1031].id)
    assert play.external_id == target
    assert logged_errors
    logged_errors.clear()


# === Random sequence container ===


def test_rsc_playlist_is_readonly(demo: Soundbank, dpg_ctx):
    rsc = demo[1001]
    panel = NodePanel(demo, rsc)
    table = f"{panel.tag}/randomsequencecontainer/playlist/table"
    # Items can be jumped to, but not replaced here
    inputs = find_items(
        table,
        type="mvInputText",
        predicate=lambda i: str(dpg.get_item_alias(i)).endswith("/text_input"),
    )
    assert len(inputs) == len(rsc.playlist.items)
    assert not select_buttons(table)
