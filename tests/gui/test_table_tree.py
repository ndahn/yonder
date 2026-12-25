from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.gui.widgets.table_tree_nodes import (
    add_lazy_table_tree_node,
    add_table_tree_node,
    is_foldable_row_expanded,
    set_foldable_row_status,
    table_tree_node,
)

from dpg_helpers import trigger


@pytest.fixture
def table(dpg_ctx):
    with dpg.window():
        with dpg.table(header_row=False) as tbl:
            dpg.add_table_column()
            yield tbl


def visible(row) -> bool:
    return dpg.get_item_configuration(row)["show"]


def test_nested_rows_fold_and_unfold(table):
    with table_tree_node("root", table=table, tag="root"):
        with table_tree_node("child", table=table, tag="child"):
            add_table_tree_node("grandchild", table=table, tag="grandchild", leaf=True)
        add_table_tree_node("leaf", table=table, tag="leaf", leaf=True)

    assert not is_foldable_row_expanded("root")
    assert not any(visible(r) for r in ("child", "grandchild", "leaf"))

    set_foldable_row_status("root", True)
    assert is_foldable_row_expanded("root")
    assert visible("child") and visible("leaf")
    # The child is still folded
    assert not visible("grandchild")

    set_foldable_row_status("child", True)
    assert visible("grandchild")

    # Folding the root hides everything below it, unfolding restores the child's state
    set_foldable_row_status("root", False)
    assert not any(visible(r) for r in ("child", "grandchild", "leaf"))
    set_foldable_row_status("root", True)
    assert visible("grandchild")


def test_click_and_fold_callbacks(table):
    clicks, folds = [], []
    add_table_tree_node(
        "row",
        table=table,
        tag="row",
        on_click_callback=lambda s, a, u: clicks.append(u),
        on_fold_callback=lambda row, expanded, u: folds.append((expanded, u)),
        user_data="data",
    )

    trigger("row_foldable_row_selectable", True)
    assert clicks == ["data"]

    trigger("row_foldable_row_button", None)
    trigger("row_foldable_row_button", None)
    assert folds == [(True, "data"), (False, "data")]


def test_lazy_node_creates_and_removes_children(table):
    calls = []

    def add_children(sender, anchor, user_data):
        calls.append(user_data)
        for i in range(2):
            add_table_tree_node(
                f"item {i}", table=table, before=anchor, leaf=True, tag=f"item_{i}"
            )

    add_lazy_table_tree_node("lazy", add_children, table=table, tag="lazy", user_data=7)
    add_table_tree_node("after", table=table, tag="after", leaf=True)

    trigger("lazy_foldable_row_button", None)
    assert calls == [7]
    rows = dpg.get_item_children(table, slot=1)
    ids = [dpg.get_alias_id(t) for t in ("lazy", "item_0", "item_1", "after")]
    assert rows == ids
    # Children are indented one level below the lazy node
    assert dpg.get_item_user_data("item_0").level == 1

    # Folding deletes the children but leaves the following sibling alone
    trigger("lazy_foldable_row_button", None)
    assert not dpg.does_item_exist("item_0") and not dpg.does_item_exist("item_1")
    assert dpg.does_item_exist("after")

    # Expanding again calls the content callback again
    set_foldable_row_status("lazy", True)
    assert calls == [7, 7]
    assert dpg.does_item_exist("item_0")
