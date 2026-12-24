from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash

from dpg_helpers import trigger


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


# === Generic widgets ===


def test_generic_path_widget(window, file_dialogs, tmp_path):
    from yonder.gui.widgets.generic_input_widget import add_generic_widget
    from dpg_helpers import find_item

    values = []
    tag = add_generic_widget(
        Path, "File", lambda s, a, u: values.append(a), parent=window
    )
    # Paths must be typeable, not restricted to digits
    assert not dpg.get_item_configuration(tag)["decimal"]
    trigger(tag, str(tmp_path / "a.wav"))
    assert values == [tmp_path / "a.wav"]

    file_dialogs.answer(tmp_path / "b.wav")
    trigger(find_item(window, type="mvImageButton"), set_value=False)
    assert values[-1] == tmp_path / "b.wav"


def test_generic_large_int_widget(window):
    from yonder.gui.widgets.generic_input_widget import add_generic_widget

    values = []
    # Beyond the int32 range of dpg's int inputs
    tag = add_generic_widget(
        int, "Big", lambda s, a, u: values.append(a), default=2**40, parent=window
    )
    trigger(tag, str(2**40 + 1))
    assert values == [2**40 + 1]
