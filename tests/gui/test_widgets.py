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


def test_generic_enum_widget(window):
    from yonder.enums import RtpcType
    from yonder.gui.widgets.generic_input_widget import add_generic_widget

    values = []
    tag = add_generic_widget(
        RtpcType,
        "Type",
        lambda s, a, u: values.append(a),
        default=RtpcType.GameParameter,
        parent=window,
    )
    assert dpg.get_value(tag) == RtpcType.GameParameter.name

    trigger(tag, RtpcType.Modulator.name)
    assert values == [RtpcType.Modulator]


# === Choice dialogs ===


def test_simple_choice_dialog(dpg_ctx):
    from yonder.gui.dialogs.choice_dialog import simple_choice_dialog
    from dpg_helpers import click

    picks = []
    dlg = simple_choice_dialog(
        "Pick", ["A", "B"], lambda s, a, u: picks.append((s, a, u)), user_data=7
    )
    click(dlg.tag, "B")
    assert picks == [(dlg.tag, 1, 7)]
    assert not dpg.does_item_exist(dlg.tag)


def test_simple_combo_dialog(dpg_ctx):
    from yonder.gui.dialogs.choice_dialog import simple_combo_dialog
    from dpg_helpers import click

    picks = []
    dlg = simple_combo_dialog("Pick", ["A", "B"], lambda s, a, u: picks.append((s, a)))
    dpg.set_value(dlg._t("choice"), "B")
    click(dlg.tag, "Okay")
    assert picks == [(dlg.tag, "B")]


# === Incomplete enums ===


def test_incomplete_int_enum(window):
    from enum import IntEnum
    from yonder.gui.widgets.incomplete_enum import add_incomplete_int_enum

    class Color(IntEnum):
        Red = 0
        Green = 1

    values = []
    widget = add_incomplete_int_enum(
        Color, Color.Red, "<unknown>", lambda s, a, u: values.append(a)
    )
    trigger(widget._t("combo"), "Green")
    assert values == [1]
    assert dpg.get_value(widget._t("value")) == 1

    # Values the enum doesn't know
    trigger(widget._t("value"), 7)
    assert values[-1] == 7
    assert dpg.get_value(widget._t("combo")) == "<unknown>"


# === Interpolation curves ===


@pytest.fixture
def curve_widget(window):
    from yonder.enums import CurveInterpolation
    from yonder.gui.helpers import GraphCurve
    from yonder.gui.widgets.interpolation_curve import add_interpolation_curve
    from yonder.types.base_types import RTPCGraphPoint

    curve = GraphCurve(
        "None_",
        [
            RTPCGraphPoint(0.0, 0.0, CurveInterpolation.Linear),
            RTPCGraphPoint(10.0, -6.0, CurveInterpolation.Linear),
            RTPCGraphPoint(20.0, -12.0, CurveInterpolation.Linear),
        ],
    )
    changes = []
    widget = add_interpolation_curve(curve, lambda s, c, u: changes.append(c))
    widget.changes = changes
    return widget


def test_curve_negative_values(curve_widget):
    # Attenuation and volume curves go below 0
    assert not dpg.get_item_configuration(curve_widget._t("point_y"))["min_clamped"]

    curve_widget.select_point(1)
    trigger(curve_widget._t("point_y"), -24.0)
    assert curve_widget.changes[-1][1].to == -24.0


def test_curve_points_stay_sorted(curve_widget):
    curve_widget.select_point(1)
    trigger(curve_widget._t("point_x"), 50.0)
    assert list(curve_widget.changes[-1].x) == sorted(curve_widget.changes[-1].x)


def test_curve_add_remove_points(curve_widget):
    curve_widget.select_point(0)
    trigger(curve_widget._t("add"), set_value=False)
    curve = curve_widget.changes[-1]
    assert len(curve) == 4
    assert curve[1].coords == (5.0, -3.0)

    trigger(curve_widget._t("remove"), set_value=False)
    assert len(curve_widget.changes[-1]) == 3
