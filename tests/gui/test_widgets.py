from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash

from dpg_helpers import find_item, find_items, trigger, walk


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
    # Only edits are reported, not the initial value
    assert changes == []

    widget.hash_value = calc_hash("Play_y")
    assert widget.hash_value == calc_hash("Play_y")
    assert changes[-1][0] == calc_hash("Play_y")


def test_hash_widget_initial_name(window):
    from yonder.gui.widgets.hash_widget import add_hash_widget

    widget = add_hash_widget(0, overrides={0: "*"}, parent=window)
    assert widget.string_value == "*"
    widget = add_hash_widget(1234, parent=window)
    assert widget.string_value == "<?>"


def test_flag_checkboxes_invalid_flags(window, logged_errors):
    from enum import IntFlag
    from yonder.gui.widgets.flags_widget import add_flag_checkboxes

    class Flags(IntFlag):
        A = 1
        B = 2

    tag = add_flag_checkboxes(Flags, None, active_flags="x", parent=window)
    assert logged_errors
    logged_errors.clear()
    assert dpg.get_value(f"{tag}_numeric") == 0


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


def test_curve_drawing_follows_edits(curve_widget, monkeypatch):
    from yonder.enums import CurveInterpolation

    def drawn() -> list:
        return find_items(curve_widget._t("yaxis"), type="mvLineSeries")

    # Two segments and the extensions on both sides
    assert len(drawn()) == 4

    # Typed values move the drag point and the drawing
    curve_widget.select_point(1)
    trigger(curve_widget._t("point_y"), -24.0)
    dp = curve_widget._drag_points[1]
    assert tuple(dpg.get_value(dp)[:2]) == (10.0, -24.0)
    assert any((10.0, -24.0) in zip(*dpg.get_value(line)[:2]) for line in drawn())

    trigger(curve_widget._t("point_interpolation"), CurveInterpolation.Exp3.name)
    assert "Exp3" in dpg.get_item_label(dp)

    # Clicking near a point selects it
    monkeypatch.setattr(dpg, "is_item_hovered", lambda item: True)
    monkeypatch.setattr(dpg, "get_plot_mouse_pos", lambda: (20.1, -12.1))
    monkeypatch.setattr(dpg, "get_axis_limits", lambda axis: (-30.0, 30.0))
    monkeypatch.setattr(dpg, "get_item_rect_size", lambda item: (600, 600))
    curve_widget._on_mouse_click()
    assert curve_widget._selected == 2


def test_curves_table_keeps_picked_type(window):
    from yonder.gui.helpers import GraphCurve
    from yonder.gui.widgets.editable_table import add_curves_table
    from yonder.types.base_types import RTPCGraphPoint

    changes = []
    table = add_curves_table(
        [GraphCurve("A", [RTPCGraphPoint(0.0, 0.0)])],
        ["A", "B"],
        lambda s, c, u: changes.append([x.curve_type for x in c]),
        parent=window,
    )
    trigger(find_item(window, label="Type"), "B")
    assert changes[-1] == ["B"]

    # Editing the points afterwards doesn't bring back the old type
    edited = GraphCurve("A", [RTPCGraphPoint(0.0, 1.0)])
    table._on_curve_changed(None, edited, 0)
    assert changes[-1] == ["B"]


# === Flags ===


def test_flag_checkboxes(window):
    from enum import IntFlag
    from yonder.gui.widgets.generic_input_widget import add_generic_widget

    class Opts(IntFlag):
        NONE = 0
        A = 1
        B = 2
        C = 4

    values = []
    tag = add_generic_widget(
        Opts, "Opts", lambda s, a, u: values.append(a), default=Opts.A, parent=window
    )
    assert dpg.get_value(f"{tag}_A")
    assert not dpg.get_value(f"{tag}_B")

    trigger(f"{tag}_C", True)
    assert values[-1] == Opts.A | Opts.C
    assert dpg.get_value(f"{tag}_numeric") == 5

    trigger(f"{tag}_A", False)
    assert values[-1] == Opts.C

    # Typing the number sets the boxes
    trigger(f"{tag}_numeric", 3)
    assert values[-1] == Opts.A | Opts.B
    assert dpg.get_value(f"{tag}_A") and dpg.get_value(f"{tag}_B")
    assert not dpg.get_value(f"{tag}_C")


# === Attenuation plot and node palette ===


def test_attenuation_plot(window):
    from yonder.gui.widgets.attenuation_plot import add_attenuation_plot
    from yonder.types import Attenuation

    positions = []
    with dpg.group(parent=window):
        plot = add_attenuation_plot(
            Attenuation.new(1234), lambda s, pos, u: positions.append(pos)
        )

    # Angles are relative to the cone's axis, which points up
    plot.set_distance_angle(50.0, 0.0)
    x, y = dpg.get_value(plot._t("drag_point"))[:2]
    assert (x, y) == (pytest.approx(0.0, abs=1e-6), pytest.approx(50.0))

    # Dragging beyond the max distance is clamped, positions are reported in degrees
    dpg.set_value(plot._t("drag_point"), (300.0, 0.0))
    trigger(plot._t("drag_point"), set_value=False)
    assert positions[-1] == (pytest.approx(100.0), pytest.approx(-90.0))
    assert dpg.get_value(plot._t("drag_point"))[0] == pytest.approx(100.0)

    plot.reset()
    assert positions[-1] == (0, 0)
    plot.add_attenuation(Attenuation.new(5678))
    plot.remove_attenuation(0)
    plot.clear()


@pytest.mark.parametrize(
    "angle, highlighted",
    [(0.0, "inner"), (60.0, "outer"), (-60.0, "outer"), (180.0, None)],
)
def test_attenuation_plot_cone(window, angle: float, highlighted: str):
    from yonder.gui.widgets.attenuation_plot import add_attenuation_plot
    from yonder.types import Attenuation

    att = Attenuation.new(1234)
    att.is_cone_enabled = 1
    att.cone_params.inside_degrees = 90.0
    att.cone_params.outside_degrees = 180.0
    with dpg.group(parent=window):
        plot = add_attenuation_plot(att, distance=50.0, angle=angle)

    def highlighted_wedges() -> list[str]:
        (outer, inner) = plot._cone_wedges()
        return [
            name for name, w in (("outer", outer), ("inner", inner)) if w[2][3] > 100
        ]

    assert highlighted_wedges() == ([highlighted] if highlighted else [])

    # The outer cone spans 180 degrees and opens upwards, in plot units
    outline = find_items(plot._t("background"), type="mvDrawPolygon")[0]
    points = dpg.get_item_configuration(outline)["points"]
    assert min(p[1] for p in points) == pytest.approx(0.0, abs=1e-6)
    assert max(p[1] for p in points) == pytest.approx(100.0)
    assert {round(p[0]) for p in points} >= {-100, 100}

    # Both cones are filled, each in two pieces left and right of the center
    assert len(find_items(plot._t("yaxis"), type="mvShadeSeries")) == 4

    # Moving the listener updates the highlight
    plot.set_distance_angle(50.0, 0.0)
    assert highlighted_wedges() == ["inner"]


def test_sector_shade_stays_inside_the_sector(window):
    import math
    from yonder.gui.widgets.dpg_draw import add_sector_shade

    with dpg.plot(parent=window):
        dpg.add_plot_axis(dpg.mvXAxis)
        yaxis = dpg.add_plot_axis(dpg.mvYAxis)

    # A cone of 200 degrees pointing up crosses below the center on both sides
    for shade in add_sector_shade(100.0, -10.0, 190.0, parent=yaxis):
        x, lower, upper = dpg.get_value(shade)[:3]
        for px, y0, y1 in zip(x, lower, upper):
            limit = math.sqrt(max(100.0**2 - px**2, 0.0))
            assert -limit - 1e-6 <= y0 <= y1 <= limit + 1e-6
            # Nothing below the cone's edges
            assert y0 >= -abs(px) * math.tan(math.radians(10)) - 1e-6


def test_node_palette(window):
    from yonder.gui.widgets.node_palette import add_node_palette
    from yonder.types import RandomSequenceContainer, Sound
    from dpg_helpers import find_items, flush_frames

    picked = []
    with dpg.group(parent=window):
        palette = add_node_palette(
            {"Sounds": [Sound, RandomSequenceContainer]},
            lambda s, tp, u: picked.append(tp),
        )
    flush_frames()

    buttons = find_items(palette.tag, type="mvImageButton")
    assert len(buttons) == 2
    trigger(buttons[1], set_value=False)
    assert picked == [RandomSequenceContainer]


# === Graph view ===


@pytest.fixture
def demo(demo_bank_path):
    from yonder.types import Soundbank

    return Soundbank.load(demo_bank_path)


def test_graph_widget(window, demo):
    from yonder.gui.widgets.graph_view import add_graph_widget

    selected = []
    with dpg.group(parent=window):
        graph = add_graph_widget(demo, None, lambda s, n, u: selected.append(n))

    rsc = demo[1001]
    graph.regenerate(demo, demo.get_branch_root(rsc), rsc)
    assert {1001, 1002, 1003} <= set(graph._g)
    assert graph._selected_node == 1001
    assert graph.get_branches(1001) == list(graph._g.successors(1001))

    graph.select_node(1002)
    assert graph._selected_node == 1002


def test_graph_widget_shows_structure_changes(window, demo):
    from yonder.gui.widgets.graph_view import add_graph_widget
    from yonder.types import Sound

    with dpg.group(parent=window):
        graph = add_graph_widget(demo)

    rsc = demo[1001]
    root = demo.get_branch_root(rsc)
    graph.regenerate(demo, root, rsc)

    # Like the app after adding a child: same bank, root and selection
    snd = Sound.new(demo.new_id())
    demo.add_nodes(snd)
    rsc.attach(snd)
    graph.regenerate(demo, root, rsc)
    assert snd.id in graph._g


def test_graph_widget_collapses_branches(window, demo):
    from yonder.gui.widgets.graph_view import add_graph_widget
    from yonder.types import Sound

    rsc = demo[1001]
    for _ in range(4):
        snd = Sound.new(demo.new_id())
        demo.add_nodes(snd)
        rsc.attach(snd)

    with dpg.group(parent=window):
        graph = add_graph_widget(demo, max_children=3)
    graph.regenerate(demo, demo.get_branch_root(rsc), rsc)

    children = graph.get_branches(1001)
    assert len(children) == 6
    assert len(graph._layout.hidden_branches[1001]) == 5

    graph.select_branch(1001, children[3])
    assert graph.get_selected_branch(1001) == children[3]
    assert children[3] in graph._visible_g
    graph.reset_branches()
    assert graph.get_selected_branch(1001) == children[0]

    # Selecting a hidden node reveals it
    graph.select_branch_from_node(children[4])
    assert children[4] in graph._visible_g


def test_graph_widget_badges_hover_and_clicks(window, demo, monkeypatch):
    from yonder.gui.widgets.graph_view import add_graph_widget
    from yonder.types import Sound

    rsc = demo[1001]
    for _ in range(4):
        snd = Sound.new(demo.new_id())
        demo.add_nodes(snd)
        rsc.attach(snd)

    selected = []
    with dpg.group(parent=window):
        graph = add_graph_widget(
            demo, None, lambda s, n, u: selected.append(n), max_children=3
        )
    graph.regenerate(demo, demo.get_branch_root(rsc), rsc)

    # Collapsed nodes get a badge with the number of hidden branches
    labels = [dpg.get_item_label(b) for b in graph._badges]
    assert labels == ["+5"]

    graph._set_hovered(1001)
    tooltip = graph._t("tooltip")
    assert dpg.get_item_label(tooltip).endswith("(+5 more)")
    assert dpg.is_item_shown(tooltip)
    graph._set_hovered(0)
    assert not dpg.is_item_shown(tooltip)

    pos = graph._layout[1001].pos
    assert graph._node_at(pos) == 1001
    assert graph._node_at((pos[0] + 1000, pos[1])) == 0

    # Clicking the selected node again does nothing
    monkeypatch.setattr(graph, "_node_under_mouse", lambda: 1001)
    graph._on_mouse_click()
    assert selected == []

    child = graph.get_selected_branch(1001)
    monkeypatch.setattr(graph, "_node_under_mouse", lambda: child)
    graph._on_mouse_click()
    assert selected == [child]
    ring = dpg.get_item_configuration(graph._t("selection_ring"))
    assert tuple(ring["center"][:2]) == pytest.approx(graph._layout[child].pos)


def test_destroy_container_destroys_wrapped_widgets(window):
    from yonder.gui.widgets import DpgItem

    destroyed = []

    class Widget(DpgItem):
        def destroy(self) -> None:
            destroyed.append(self.tag)

    with dpg.group(parent=window) as container:
        with dpg.group(tag="outer_widget"):
            dpg.add_group(tag="inner_widget")
    dpg.add_group(parent=window, tag="other_widget")
    widgets = [Widget(tag) for tag in ("outer_widget", "inner_widget", "other_widget")]

    # Children before their parents, and nothing outside the container
    DpgItem.destroy_container(container)
    assert destroyed == ["inner_widget", "outer_widget"]
    assert DpgItem.get_instance("inner_widget") is None
    assert DpgItem.get_instance("other_widget") is widgets[2]


def test_signal_preview_loop_test(window):
    import numpy as np
    from helpers import FakePlayer
    from yonder.gui.widgets.signal_preview import add_signal_preview

    with dpg.group(parent=window):
        preview = add_signal_preview(np.zeros(4 * 8000), 8000)

    # Without loop points only the loop test loops, and over the whole signal
    assert preview._playback_loop() is None
    preview.loop_preview_enabled = True
    assert preview._playback_loop() == (0.0, 4000.0)

    # The player stops at the end when it doesn't loop, the loop test restarts it
    player = FakePlayer(pos=4.0, playing=False)
    preview._player = player
    preview._want_playing = True
    preview._update_playback_pos()
    assert player.playing
    assert player.pos == 0.0

    # Loop points loop with or without the loop test
    preview.loop_preview_enabled = False
    preview.loop_points = (1000.0, 3000.0)
    assert preview._playback_loop() == (1000.0, 3000.0)
    assert preview._get_plot_pos(preview._t("loop_start")) == pytest.approx(1000.0)
    assert preview.playback_duration == pytest.approx(2000.0)


# === Paragraphs ===


def _texts(root) -> list[str]:
    return [
        dpg.get_value(i)
        for i in walk(root)
        if dpg.get_item_type(i).endswith(("mvText", "mvInputText"))
    ]


def test_paragraphs_wrap_and_bullets(window):
    from yonder.gui.widgets.paragraphs import add_paragraphs

    dpg.push_container_stack(window)
    container = add_paragraphs(
        "first line\nsecond line\n\n- bullet one\n- " + "word " * 20, line_width=40
    )
    dpg.pop_container_stack()

    texts = _texts(container)
    # Consecutive lines are joined into one paragraph
    assert texts[0] == "first line second line"
    assert texts[1] == "bullet one"
    # Long bullets continue on indented lines
    assert texts[2].startswith("word") and texts[3].startswith("   word")
    assert all(len(t) <= 40 for t in texts)


def test_paragraphs_sections_code_and_links(window, monkeypatch):
    from yonder.gui.widgets import paragraphs

    opened = []
    monkeypatch.setattr(paragraphs.webbrowser, "open", opened.append)

    dpg.push_container_stack(window)
    container = paragraphs.add_paragraphs(
        "intro\n# Section\ninside\n```\nsome code\n    indented\n```\n"
        "https://example.com\n\n\nafter"
    )
    dpg.pop_container_stack()

    section = find_item(container, label="Section", type="mvTreeNode")
    assert _texts(section) == ["inside", "some code\n    indented"]
    # Text before the header stays outside of the section, two empty lines end it
    assert _texts(container) == ["intro", "inside", "some code\n    indented", "after"]
    # Only placed paragraphs get a container
    assert len(find_items(container, type="mvChildWindow")) == 4

    trigger(find_item(section, label="https://example.com"), None)
    assert opened == ["https://example.com"]
