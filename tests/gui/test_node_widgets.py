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


def switch_rows(panel: NodePanel, switch_id: int) -> list[int | str]:
    """The node id inputs of a switch's table."""
    switch_tag = f"{panel.tag}/node_{panel.node.id}/switch_{switch_id}"
    return find_items(
        switch_tag,
        type="mvInputText",
        predicate=lambda i: str(dpg.get_item_alias(i)).endswith("/text_input"),
    )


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

    trigger(switch_rows(panel, switch.switch_id)[-1], str(snd.id))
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
