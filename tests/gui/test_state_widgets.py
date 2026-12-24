from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.gui.widgets import add_state_value_input

from dpg_helpers import trigger


@pytest.fixture
def state_input(dpg_ctx):
    received = []
    with dpg.window():
        widget = add_state_value_input(
            ["DayTime", "NightTime"],
            lambda s, value, u: received.append(value),
            default_value="*",
            custom_values={"*": 0},
        )
    widget.received = received
    return widget


def test_state_value_input_known_value(state_input):
    trigger(state_input._t("combo"), "NightTime")
    assert state_input.received == [(calc_hash("NightTime"), "NightTime")]
    assert state_input.string_value == "NightTime"
    assert state_input.value == calc_hash("NightTime")


def test_state_value_input_raw_hash(state_input):
    trigger(state_input._t("input"), "#1234")
    assert state_input.received[-1][0] == 1234
    assert state_input.value == 1234


def test_state_value_input_set_value(state_input):
    state_input.value = calc_hash("DayTime")
    assert state_input.string_value == "DayTime"
    state_input.value = 0
    assert state_input.string_value == "*"


@pytest.mark.xfail(
    strict=True, reason="BUG: custom values are reported as #<hash> instead of by name"
)
def test_state_value_input_custom_value(state_input):
    trigger(state_input._t("combo"), "DayTime")
    trigger(state_input._t("combo"), "*")
    assert state_input.received[-1] == (0, "*")
    assert state_input.string_value == "*"
