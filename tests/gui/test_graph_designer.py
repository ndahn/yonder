"""The graph designer and its nodes."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.types import Soundbank

from dpg_helpers import click


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


@pytest.fixture
def designer(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.graph_designer import graph_designer_dialog
    from yonder.gui.designer import graph_designer_node

    # Themes are cached for the app's lifetime, each test has its own dpg context
    graph_designer_node._node_theme.cache_clear()

    created = []
    # Like the app, which deletes the dialog by its alias
    dlg = graph_designer_dialog(
        demo, created.extend, add_default_nodes=False, tag="graph_designer"
    )
    dlg.created = created
    return dlg


def message(dlg) -> str:
    tag = dlg._t("notification")
    if not dpg.does_item_exist(tag) or not dpg.is_item_shown(tag):
        return ""
    return dpg.get_value(tag)


def designer_nodes(dlg) -> list:
    return [data["node"] for _, data in dlg._g.nodes(data=True)]


def configure_nodes(dlg, tmp_path) -> None:
    """Fill in what a user would have to pick before creating a template."""
    from yonder.gui.designer import AMXNode, MTNode, SCNode, SoundNode
    from helpers import write_test_wem
    from dpg_helpers import trigger

    for i, node in enumerate(designer_nodes(dlg)):
        if isinstance(node, AMXNode):
            node._amx_selector.selected_node = next(
                n for n in dlg._bnk if n.type_name == "ActorMixer"
            )
        elif isinstance(node, (SoundNode, MTNode)):
            # Not named after a source ID yet
            wem = write_test_wem(tmp_path / f"sound_{i}.wem", duration=1.0)
            node._on_wem_path_changed(None, wem, None)
        elif isinstance(node, SCNode):
            trigger(node._switch_group_widget._t("input"), "yonder_switch")
            for j, (terminal, widget) in enumerate(node._switch_widgets.items()):
                trigger(widget._t("input"), f"yonder_switch_{j}")


@pytest.mark.parametrize(
    "template",
    ["Default", "Simple Sound", "Layered Sound", "Switchable Sound", "Music"],
)
def test_designer_templates(designer, tmp_path, template: str):
    from yonder.gui.designer import get_templates

    bnk = designer._bnk
    get_templates()[template](designer, bnk)
    click(designer.tag, "Create")
    assert message(designer), "unconfigured nodes must be refused"
    assert not designer.created

    configure_nodes(designer, tmp_path)
    click(designer.tag, "Create")
    assert not message(designer)
    assert designer.created
    assert not dpg.does_item_exist(designer.tag)

    for node in designer.created:
        assert node.id in bnk
    bnk.solve()
    assert bnk.verify() <= 1


def test_designer_template_ids(designer, tmp_path):
    from yonder.gui.designer import get_templates

    get_templates()["Simple Sound"](designer, designer._bnk)
    configure_nodes(designer, tmp_path)
    click(designer.tag, "Create")

    # Like any other new node, not a dpg item counter that is the same every session
    for node in designer.created:
        assert node.id >= 2**24, node


def test_designer_music_segment_duration(designer, tmp_path):
    from yonder.gui.designer import get_templates
    from yonder.types import MusicSegment

    get_templates()["Music"](designer, designer._bnk)
    configure_nodes(designer, tmp_path)
    click(designer.tag, "Create")

    segments = [n for n in designer.created if isinstance(n, MusicSegment)]
    assert len(segments) == 2
    for segment in segments:
        # The test wems are 1s long
        assert segment.duration == pytest.approx(1000.0, abs=1.0)
