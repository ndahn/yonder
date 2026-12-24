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


def test_designer_music_segment_duration_label(designer, tmp_path):
    from yonder.gui.designer import MSNode, MTNode

    segment = designer.add_node(MSNode)
    track = designer.add_node(MTNode)
    label = segment._wtag("duration")
    assert dpg.get_value(label) == "0.0s total"

    track._on_wem_path_changed(None, write_wem(tmp_path), None)
    link(designer, segment, "Track 0", track, "Playback")
    assert dpg.get_value(label) == "1.0s total"

    # Tracks report later changes to their segment
    track._on_wem_path_changed(None, None, None)
    assert dpg.get_value(label) == "0.0s total"


# === Editing the graph ===


def link(dlg, source, output: str, target, input: str) -> None:
    """Drag a link between two terminals, as the node editor reports it."""
    dlg._on_link_nodes(
        dlg._t("canvas"),
        (source.get_output_terminal(output), target.get_input_terminal(input)),
        None,
    )


def test_designer_link_and_unlink(designer):
    from yonder.gui.designer import RSCNode, SoundNode

    rsc = designer.add_node(RSCNode)
    sound = designer.add_node(SoundNode)
    assert rsc.get_terminals(False) == ["Item 0"]

    link(designer, rsc, "Item 0", sound, "Playback")
    assert designer._g.has_edge(rsc.nid, sound.nid)
    # A free slot for the next child
    assert rsc.get_terminals(False) == ["Item 0", "Item 1"]

    link_item = designer._g.edges[rsc.nid, sound.nid]["link"]
    designer._on_unlink_nodes(designer._t("canvas"), link_item, None)
    assert not designer._g.has_edge(rsc.nid, sound.nid)
    assert rsc.get_terminals(False) == ["Item 0"]

    # Terminals take one link only, the newer one wins
    other = designer.add_node(SoundNode)
    link(designer, rsc, "Item 0", sound, "Playback")
    link(designer, rsc, "Item 0", other, "Playback")
    assert not designer._g.has_edge(rsc.nid, sound.nid)
    assert designer._g.has_edge(rsc.nid, other.nid)

    designer.remove_node(other)
    assert other.nid not in designer._g
    assert not dpg.does_item_exist(other.node_tag)


def test_designer_event_and_action_share_target(designer, tmp_path):
    from yonder.enums import ActionVerb
    from yonder.gui.designer import (
        ActionNode,
        default_nodes,
        EventNode,
        RSCNode,
        SoundNode,
    )
    from yonder.types import Action, Event
    from dpg_helpers import trigger

    default_nodes(designer, designer._bnk)
    configure_nodes(designer, tmp_path)
    event = next(n for n in designer_nodes(designer) if isinstance(n, EventNode))
    rsc = next(n for n in designer_nodes(designer) if isinstance(n, RSCNode))

    action = designer.add_node(ActionNode)
    link(designer, event, "Extra0", action, "Event")
    trigger(action._wtag("action_verb"), ActionVerb.Pause.name)
    link(designer, action, "Target", rsc, "Event")

    # Both point to the container, other terminals still take one link only
    assert designer._g.has_edge(event.nid, rsc.nid)
    assert designer._g.has_edge(action.nid, rsc.nid)

    sound = designer.add_node(SoundNode)
    sound._on_wem_path_changed(None, write_wem(tmp_path), None)
    link(designer, rsc, "Item 0", sound, "Playback")
    click(designer.tag, "Create")
    assert not message(designer), message(designer)

    created = {n.id: n for n in designer.created}
    pause: Action = created[action.nid]
    play_evt = next(
        n for n in designer.created if isinstance(n, Event) and pause.id in n.actions
    )
    play: Action = created[play_evt.actions[0]]
    assert pause.external_id == play.external_id == rsc.nid


def test_designer_invalid_links(designer):
    from yonder.gui.designer import EventNode, RSCNode, SoundNode

    rsc = designer.add_node(RSCNode)
    child = designer.add_node(RSCNode)
    sound = designer.add_node(SoundNode)
    event = designer.add_node(EventNode)

    link(designer, rsc, "Item 0", rsc, "Playback")
    assert "itself" in message(designer)

    link(designer, rsc, "Item 0", child, "Playback")
    link(designer, child, "Item 0", rsc, "Playback")
    assert "cycle" in message(designer)

    # Extra outputs are for actions only
    link(designer, event, "Extra0", sound, "Event")
    assert message(designer)
    assert designer._g.number_of_edges() == 1

    # Terminals that don't exist (yet)
    link(designer, rsc, "Item 5", sound, "Playback")
    assert message(designer)
    assert designer._g.number_of_edges() == 1


def test_designer_duplicate_names(designer, tmp_path):
    from yonder.gui.designer import default_nodes

    default_nodes(designer, designer._bnk)
    default_nodes(designer, designer._bnk)
    configure_nodes(designer, tmp_path)

    click(designer.tag, "Create")
    assert "more than once" in message(designer)
    assert not designer.created


def test_designer_clear(designer):
    from yonder.gui.designer import default_nodes

    default_nodes(designer, designer._bnk)
    nodes = designer_nodes(designer)
    designer.clear()
    assert not designer._g
    assert not any(dpg.does_item_exist(n.node_tag) for n in nodes)

    click(designer.tag, "Create")
    assert message(designer)


def test_designer_custom_amx_and_bus(designer, tmp_path):
    from yonder.gui.designer import AMXNode, BusNode, RSCNode, SoundNode
    from yonder.types import ActorMixer, AuxiliaryBus, RandomSequenceContainer
    from dpg_helpers import trigger

    amx = designer.add_node(AMXNode)
    trigger(amx._wtag("custom"), True)
    trigger(amx._wtag("name"), "yonder_amx")
    assert "Bus" in amx.get_terminals(False)

    bus = designer.add_node(BusNode)
    trigger(bus._wtag("name"), "yonder_aux")
    rsc = designer.add_node(RSCNode)
    sound = designer.add_node(SoundNode)
    sound._on_wem_path_changed(None, write_wem(tmp_path), None)

    link(designer, amx, "Child 0", rsc, "Playback")
    link(designer, amx, "Bus", bus, "Input 0")
    link(designer, rsc, "Item 0", sound, "Playback")
    assert designer._g.number_of_edges() == 3

    click(designer.tag, "Create")
    assert not message(designer)
    by_type = {type(n): n for n in designer.created}
    new_amx = by_type[ActorMixer]
    new_bus = by_type[AuxiliaryBus]
    assert new_amx.get_name() == "yonder_amx"
    assert new_amx.node_base_params.override_bus_id == new_bus.id
    assert by_type[RandomSequenceContainer].id in new_amx.children


def write_wem(tmp_path):
    from helpers import write_test_wem

    return write_test_wem(tmp_path / "custom.wem", duration=1.0)


def test_designer_action_node(designer):
    from yonder.enums import ActionVerb
    from yonder.gui.designer import ActionNode
    from dpg_helpers import trigger

    action = designer.add_node(ActionNode)
    assert action.get_terminals(False) == ["Target"]

    trigger(action._wtag("action_verb"), ActionVerb.SetState.name)
    assert action.action_verb == ActionVerb.SetState
    assert action.get_terminals(False) == []
    assert action.used_params == ["state_group", "state_value"]

    trigger(action._wtag("action_verb"), ActionVerb.Resume.name)
    assert action.get_terminals(False) == ["Target"]
    assert action.used_params == ["master_resume"]


def action_verbs() -> list:
    from yonder.gui.designer.action_node import _VERB_PARAMS

    return list(_VERB_PARAMS)


@pytest.mark.parametrize("verb", action_verbs(), ids=lambda v: v.name)
def test_designer_action_verbs(designer, tmp_path, verb):
    from yonder.enums import ActionVerb
    from yonder.gui.designer import ActionNode, EventNode, RSCNode, SoundNode
    from yonder.types import Action
    from dpg_helpers import trigger

    from yonder.gui.designer import default_nodes

    default_nodes(designer, designer._bnk)
    configure_nodes(designer, tmp_path)
    event = next(n for n in designer_nodes(designer) if isinstance(n, EventNode))
    rsc = next(n for n in designer_nodes(designer) if isinstance(n, RSCNode))
    sound = designer.add_node(SoundNode)
    sound._on_wem_path_changed(None, write_wem(tmp_path), None)
    link(designer, rsc, "Item 0", sound, "Playback")

    action = designer.add_node(ActionNode)
    link(designer, event, "Extra0", action, "Event")
    trigger(action._wtag("action_verb"), verb.name)

    if "Target" in action.get_terminals(False):
        link(designer, action, "Target", sound, "Event")
    if verb == ActionVerb.PlayEvent:
        action.params["event"] = 12345
    elif verb == ActionVerb.SetSwitch:
        action.params.update(switch_group=1, switch_value=2)
    elif verb == ActionVerb.SetState:
        action.params.update(state_group=1, state_value=2)
    elif verb == ActionVerb.SetGameParameter:
        action.params["rtpc"] = 3

    # Wwise uses only some of the scopes
    trigger(action._wtag("action_scope"), action.action_scope.name)

    click(designer.tag, "Create")
    assert not message(designer), message(designer)
    (new_action,) = [
        n for n in designer.created if isinstance(n, Action) and n.id == action.nid
    ]
    assert new_action.action_type_enum.verb() == verb
    play_event = next(n for n in designer.created if n.type_name == "Event")
    assert new_action.id in play_event.actions


# === Loading existing hierarchies ===


def by_type(dlg, cls) -> list:
    return [n for n in designer_nodes(dlg) if isinstance(n, cls)]


def rename_event(dlg, name: str) -> None:
    from yonder.gui.designer import EventNode
    from dpg_helpers import trigger

    (event,) = by_type(dlg, EventNode)
    trigger(event._wtag("name"), name)


def created(dlg, type_name: str) -> list:
    return [n for n in dlg.created if n.type_name == type_name]


def test_designer_load_sound_event(designer):
    from yonder.enums import PropID
    from yonder.gui.designer import AMXNode, EventNode, RSCNode, SoundNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk["Play_s123456789"])

    (event,) = by_type(designer, EventNode)
    assert event.name == "s123456789"
    (rsc,) = by_type(designer, RSCNode)
    sounds = by_type(designer, SoundNode)
    assert len(sounds) == 2
    assert all(s.wem_path and s.duration == pytest.approx(2.0) for s in sounds)
    assert sounds[0].properties == {PropID.Volume: -3.0}

    # Attached to the same mixer as the original
    (amx,) = by_type(designer, AMXNode)
    assert amx.node_id() == bnk[1001].parent
    assert designer._g.has_edge(amx.nid, rsc.nid)

    # The original's name is still taken
    click(designer.tag, "Create")
    assert "already contains" in message(designer)

    rename_event(designer, "s987654321")
    click(designer.tag, "Create")
    assert not message(designer), message(designer)

    (new_rsc,) = created(designer, "RandomSequenceContainer")
    assert new_rsc.id not in (1001,)
    assert new_rsc.parent == amx.node_id()
    assert new_rsc.id in bnk[amx.node_id()].children
    assert sorted(new_rsc.children) == sorted(n.id for n in created(designer, "Sound"))
    for snd in created(designer, "Sound"):
        assert snd.get_property(PropID.Volume) == -3.0
        # The copies play the same audio
        assert snd.source_id in (1002 + 100000, 1003 + 100000)
    assert "Play_s987654321" in bnk

    bnk.solve()
    assert bnk.verify() <= 1


def test_designer_load_music_event(designer):
    from yonder.enums import MarkerId
    from yonder.gui.designer import AMXNode, MRSCNode, MSCNode, MSNode, MTNode

    bnk = designer._bnk
    bnk[2012].set_marker("yonder_cue", 500.0)
    designer.load_hierarchy(bnk["Play_m123456789"])

    for cls in (MSCNode, MRSCNode, MSNode, MTNode):
        assert len(by_type(designer, cls)) == 1, cls
    # Music hierarchies have no actor mixer
    assert not by_type(designer, AMXNode)

    rename_event(designer, "m987654321")
    click(designer.tag, "Create")
    assert not message(designer), message(designer)

    (msc,) = created(designer, "MusicSwitchContainer")
    (mrsc,) = created(designer, "MusicRandomSequenceContainer")
    (seg,) = created(designer, "MusicSegment")
    (track,) = created(designer, "MusicTrack")
    assert list(msc.get_flat_tree(string_keys=False).values()) == [mrsc.id]
    assert [p.segment_id for p in mrsc.playlist_items if p.segment_id] == [seg.id]
    assert list(seg.children) == [track.id]
    assert seg.get_marker_pos(MarkerId.LoopEnd) == 1000.0
    assert "yonder_cue" in [m.string for m in seg.markers]
    assert seg.duration == pytest.approx(2000.0, abs=1.0)
    assert track.sources[0].media_information.source_id == 2013 + 100000

    bnk.solve()
    assert bnk.verify() <= 1


def test_designer_load_switch_and_layer_containers(designer):
    from yonder.hash import calc_hash
    from yonder.gui.designer import LCNode, SCNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk[1010])
    designer.load_hierarchy(bnk[1020])

    (sc,) = by_type(designer, SCNode)
    assert sc.switch_group == bnk[1010].group_id
    switches = {calc_hash(v) for v in sc.switches.values() if v}
    assert switches == {calc_hash("yonder_switch_a"), calc_hash("yonder_switch_b")}
    (lc,) = by_type(designer, LCNode)
    assert [lc.layer_assignments[f"Item {i}"] for i in (0, 1)] == ["Layer 0"] * 2

    click(designer.tag, "Create")
    assert not message(designer), message(designer)

    (new_sc,) = created(designer, "SwitchContainer")
    for switch in ("yonder_switch_a", "yonder_switch_b"):
        (child,) = new_sc.get_nodes_for_switch(switch)
        assert child in [n.id for n in created(designer, "Sound")]
    (new_lc,) = created(designer, "LayerContainer")
    assert len(new_lc.children) == 2
    assert len(new_lc.layers) == 1


def test_designer_load_child_of_container(designer):
    from yonder.gui.designer import ReferenceNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk[1002])

    # The copy goes where the original is
    (ref,) = by_type(designer, ReferenceNode)
    assert ref.node_id() == 1001

    click(designer.tag, "Create")
    assert not message(designer), message(designer)
    (snd,) = created(designer, "Sound")
    assert snd.parent == 1001
    assert snd.id in bnk[1001].children


def test_designer_load_event_actions(designer):
    from yonder.enums import ActionVerb, PropID, ValueMeaning
    from yonder.hash import calc_hash
    from yonder.gui.designer import ActionNode, ReferenceNode, RSCNode
    from yonder.types import Action, Event

    bnk = designer._bnk
    rsc, bus = bnk[1001], bnk[2000]
    actions = [
        Action.new_play(1050, rsc),
        Action.new_pause(1051, rsc),
        Action.new_set_prop(1052, bus, PropID.Volume, -6.0, value_min=-1.0),
        Action.new_set_state(1053, "yonder_state_group", "yonder_state_a"),
    ]
    bnk.add_nodes(*actions, Event.new("Play_x", [a.id for a in actions]))
    designer.load_hierarchy(bnk["Play_x"])

    pause, set_volume, set_state = by_type(designer, ActionNode)
    (rsc_copy,) = by_type(designer, RSCNode)
    (bus_ref,) = by_type(designer, ReferenceNode)
    # Actions target the copy if there is one, otherwise the original
    assert designer._g.has_edge(pause.nid, rsc_copy.nid)
    assert designer._g.has_edge(set_volume.nid, bus_ref.nid)
    assert bus_ref.node_id() == bus.id
    assert set_volume.params["value"] == -6.0
    assert set_volume.params["value_min"] == -1.0
    assert set_volume.params["meaning"] == ValueMeaning.Offset
    assert set_state.action_verb == ActionVerb.SetState
    assert set_state.params["state_value"] == calc_hash("yonder_state_a")

    rename_event(designer, "y")
    click(designer.tag, "Create")
    assert not message(designer), message(designer)

    new = {n.id: n for n in designer.created}
    assert new[pause.nid].external_id == rsc_copy.nid
    assert new[set_volume.nid].external_id == bus.id
    assert new[set_state.nid].params == actions[3].params


def test_designer_load_child_used_twice(designer, caplog):
    from yonder.gui.designer import SCNode

    bnk = designer._bnk
    sc = bnk[1010]
    # Play the same sound for both switches
    sc.attach(1011, "yonder_switch_b")
    designer.load_hierarchy(sc)

    (node,) = by_type(designer, SCNode)
    assert len([v for v in node.switches.values() if v]) == 2
    assert "used more than once" in caplog.text


def test_designer_can_load():
    from yonder.gui.dialogs.graph_designer import graph_designer_dialog
    from yonder.types import Action, ActorMixer, Event, Sound

    assert graph_designer_dialog.can_load(Sound(1))
    assert graph_designer_dialog.can_load(Event(1))
    assert not graph_designer_dialog.can_load(Action.new_play(1, 2))
    assert not graph_designer_dialog.can_load(ActorMixer(1))
