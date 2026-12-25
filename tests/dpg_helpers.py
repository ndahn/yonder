"""Helpers for simulating user interaction in GUI tests, see tests/gui/conftest.py."""

from __future__ import annotations
import inspect
from typing import Any, Callable

from dearpygui import dearpygui as dpg

from yonder.gui import frame_tasks


def flush_frames(rounds: int = 10) -> None:
    """Run all tasks queued with call_in_frames, including those they queue."""
    for _ in range(rounds):
        if not frame_tasks._pending:
            return

        for frame in sorted(frame_tasks._pending):
            frame_tasks._run(None, None, frame)


def call_dpg_callback(
    callback: Callable, sender: Any = None, app_data: Any = None, user_data: Any = None
) -> Any:
    """Call a callback like dpg does: with as many of (sender, app_data, user_data)
    as it accepts."""
    if callback is None:
        return None

    args = (sender, app_data, user_data)
    params = inspect.signature(callback).parameters.values()
    if any(p.kind == p.VAR_POSITIONAL for p in params):
        return callback(*args)

    num = sum(
        1 for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    )
    return callback(*args[:num])


def trigger(item: int | str, value: Any = None, *, set_value: bool = True) -> Any:
    """Simulate a user interaction with an item: set its value, then call its
    callback with the item's user_data."""
    if set_value and value is not None:
        dpg.set_value(item, value)

    app_data = value if value is not None else dpg.get_value(item)
    return call_dpg_callback(
        dpg.get_item_callback(item), item, app_data, dpg.get_item_user_data(item)
    )


def walk(root: int | str):
    """All items below root, depth first."""
    for children in dpg.get_item_children(root).values():
        for child in children:
            yield child
            yield from walk(child)


def find_items(
    root: int | str,
    *,
    label: str = None,
    type: str = None,
    predicate: Callable[[int | str], bool] = None,
) -> list[int | str]:
    """Items below root matching all given criteria. type is the end of the dpg type
    name, e.g. "mvButton"."""
    ret = []
    for item in walk(root):
        if label is not None and dpg.get_item_label(item) != label:
            continue
        if type is not None and not dpg.get_item_type(item).endswith(type):
            continue
        if predicate and not predicate(item):
            continue
        ret.append(item)

    return ret


def find_item(root: int | str, **kwargs) -> int | str:
    """The single item below root matching the criteria, see find_items."""
    items = find_items(root, **kwargs)
    assert len(items) == 1, f"Expected one item matching {kwargs}, found {len(items)}"
    return items[0]


def click(root: int | str, label: str) -> Any:
    """Click the button with the given label below root."""
    return trigger(find_item(root, label=label, type="mvButton"), set_value=False)


def new_windows(before: set) -> list[int | str]:
    """Windows created since before was taken with set(dpg.get_windows())."""
    return [w for w in dpg.get_windows() if w not in before]


def find_dialog(text: str) -> int | str:
    """The window containing a text item with the given text."""
    for window in dpg.get_windows():
        for item in walk(window):
            if dpg.get_item_type(item).endswith("mvText") and text in str(
                dpg.get_value(item)
            ):
                return window

    raise AssertionError(f"No window with text {text!r}")


def select_in_node_dialog(selector_tag: int | str, title: str, node_id: int) -> None:
    """Pick a node through the selection dialog of a node selector widget."""
    before = set(dpg.get_windows())
    trigger(f"{selector_tag}/select_button", set_value=False)
    (dialog,) = [w for w in new_windows(before) if dpg.get_item_label(w) == title]

    # Rows are labelled "#<id>" or "[<type>] #<id>"
    rows = find_items(
        dialog,
        type="mvSelectable",
        predicate=lambda i: dpg.get_item_label(i).split(" ")[-1] == f"#{node_id}",
    )
    assert rows, f"node {node_id} not listed"
    trigger(rows[0], True)
    click(dialog, "Okay")
    assert not dpg.does_item_exist(dialog)


def click_remove(table: int | str, idx: int) -> None:
    """Click the trash button of a row in an editable table."""
    rows = dpg.get_item_children(table, slot=1)
    # Only the table's own buttons, rows may contain nested tables
    (button,) = [
        b
        for b in find_items(table, type="mvImageButton")
        if dpg.get_item_parent(b) in rows and dpg.get_item_user_data(b) == idx
    ]
    trigger(button, set_value=False)
