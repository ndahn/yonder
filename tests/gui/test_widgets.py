from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash


@pytest.fixture
def window(dpg_ctx):
    with dpg.window() as wnd:
        yield wnd


# === Hash widget ===


@pytest.mark.parametrize("hex", [False, True])
def test_hash_widget_set_value(window, hex: bool):
    from yonder.gui.widgets.hash_widget import add_hash_widget

    changes = []
    widget = add_hash_widget(
        calc_hash("Play_x"), lambda s, a, u: changes.append(a), hex=hex, parent=window
    )
    assert widget.hash_value == calc_hash("Play_x")

    widget.hash_value = calc_hash("Play_y")
    assert widget.hash_value == calc_hash("Play_y")
    assert changes[-1][0] == calc_hash("Play_y")
