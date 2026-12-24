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

    created, released = [], []

    def on_applied(new: list, freed: list) -> None:
        created.extend(new)
        released.extend(freed)

    # Like the app, which deletes the dialog by its alias
    dlg = graph_designer_dialog(
        demo, on_applied, add_default_nodes=False, tag="graph_designer"
    )
    dlg.created = created
    dlg.released = released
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
    click(designer.tag, "Apply")
    assert message(designer), "unconfigured nodes must be refused"
    assert not designer.created

    configure_nodes(designer, tmp_path)
    click(designer.tag, "Apply")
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
    click(designer.tag, "Apply")

    # Like any other new node, not a dpg item counter that is the same every session
    for node in designer.created:
        assert node.id >= 2**24, node


def test_designer_music_segment_duration(designer, tmp_path):
    from yonder.gui.designer import get_templates
    from yonder.types import MusicSegment

    get_templates()["Music"](designer, designer._bnk)
    configure_nodes(designer, tmp_path)
    click(designer.tag, "Apply")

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

    link_item = designer._g.edges[rsc.nid, sound.nid, 0]["link"]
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
    click(designer.tag, "Apply")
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

    click(designer.tag, "Apply")
    assert "more than once" in message(designer)
    assert not designer.created


def test_designer_clear(designer):
    from yonder.gui.designer import default_nodes

    default_nodes(designer, designer._bnk)
    nodes = designer_nodes(designer)
    designer.clear()
    assert not designer._g
    assert not any(dpg.does_item_exist(n.node_tag) for n in nodes)

    click(designer.tag, "Apply")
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

    click(designer.tag, "Apply")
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

    click(designer.tag, "Apply")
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
    from dpg_helpers import trigger

    bnk = designer._bnk
    designer.load_hierarchy(bnk["Play_s123456789"])

    (event,) = by_type(designer, EventNode)
    assert event.name == "s123456789"
    # Renaming would change the ID
    assert not dpg.get_item_configuration(event._wtag("name"))["enabled"]
    (rsc,) = by_type(designer, RSCNode)
    assert rsc.nid == 1001
    sounds = by_type(designer, SoundNode)
    assert [s.nid for s in sounds] == [1002, 1003]
    assert all(s.wem_path and s.duration == pytest.approx(2.0) for s in sounds)
    assert sounds[0].properties == {PropID.Volume: -3.0}

    # Attached to the same mixer as the original
    (amx,) = by_type(designer, AMXNode)
    assert amx.node_id() == bnk[1001].parent
    assert designer._g.has_edge(amx.nid, rsc.nid)

    trigger(rsc._wtag("loop_count"), 3)
    sounds[0].properties = {PropID.Pitch: 100.0}
    designer.remove_node(sounds[1])
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)

    # Edited in place
    assert not designer.created
    assert bnk[1001].loop_count == 3
    assert list(bnk[1001].children) == [1002]
    assert [p.play_id for p in bnk[1001].playlist] == [1002]
    assert bnk[1002].get_property(PropID.Volume) is None
    assert bnk[1002].get_property(PropID.Pitch) == 100.0
    assert bnk[1002].source_id == 1002 + 100000

    # Removed from the hierarchy, but still in the bank
    assert designer.released == [bnk[1003]]
    assert bnk[1003].parent == 0

    bnk.solve()
    assert bnk.verify() <= 2


def test_designer_load_and_extend(designer, tmp_path):
    from yonder.gui.designer import RSCNode, SoundNode
    from helpers import write_test_wem

    bnk = designer._bnk
    designer.load_hierarchy(bnk[1001])
    (rsc,) = by_type(designer, RSCNode)

    sound = designer.add_node(SoundNode)
    sound._on_wem_path_changed(None, write_test_wem(tmp_path / "x.wem"), None)
    link(designer, rsc, "Item 2", sound, "Playback")
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)

    (new,) = designer.created
    assert new.parent == 1001
    assert list(bnk[1001].children) == [1002, 1003, new.id]
    assert not designer.released


def test_designer_load_music_event(designer):
    from yonder.enums import MarkerId, PropID
    from yonder.gui.designer import AMXNode, MRSCNode, MSCNode, MSNode, MTNode

    bnk = designer._bnk
    bnk[2012].set_marker("yonder_cue", 500.0)
    tree = bnk[2010].get_flat_tree(string_keys=False)
    designer.load_hierarchy(bnk["Play_m123456789"])

    for cls in (MSCNode, MRSCNode, MSNode, MTNode):
        assert len(by_type(designer, cls)) == 1, cls
    # Music hierarchies have no actor mixer
    assert not by_type(designer, AMXNode)

    (mrsc,) = by_type(designer, MRSCNode)
    mrsc.properties = {PropID.Volume: -6.0}
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert not designer.created and not designer.released

    assert bnk[2010].get_flat_tree(string_keys=False) == tree
    assert [p.segment_id for p in bnk[2011].playlist_items if p.segment_id] == [2012]
    assert bnk[2011].get_property(PropID.Volume) == -6.0
    seg = bnk[2012]
    assert list(seg.children) == [2013]
    assert seg.get_marker_pos(MarkerId.LoopEnd) == 1000.0
    assert "yonder_cue" in [m.string for m in seg.markers]
    assert seg.duration == pytest.approx(2000.0, abs=1.0)
    assert bnk[2013].sources[0].media_information.source_id == 2013 + 100000

    bnk.solve()
    assert bnk.verify() <= 1


def test_designer_load_switch_and_layer_containers(designer):
    from yonder.hash import calc_hash
    from yonder.gui.designer import LCNode, SCNode

    bnk = designer._bnk
    bnk[1010].switch_params[0].fade_in_time = 250
    designer.load_hierarchy(bnk[1010])
    designer.load_hierarchy(bnk[1020])

    (sc,) = by_type(designer, SCNode)
    assert sc.switch_group == bnk[1010].group_id
    switches = {calc_hash(v) for v in sc.switches.values() if v}
    assert switches == {calc_hash("yonder_switch_a"), calc_hash("yonder_switch_b")}
    (lc,) = by_type(designer, LCNode)
    assert [lc.layer_assignments[f"Item {i}"] for i in (0, 1)] == ["Layer 0"] * 2
    layer = bnk[1020].layers[0].layer_id

    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert not designer.created

    for switch, child in (("yonder_switch_a", 1011), ("yonder_switch_b", 1012)):
        assert bnk[1010].get_nodes_for_switch(switch) == [child]
    # What the designer doesn't show is kept
    assert bnk[1010].switch_params[0].fade_in_time == 250
    assert sorted(bnk[1020].children) == [1021, 1022]
    assert [lay.layer_id for lay in bnk[1020].layers] == [layer]


def test_designer_load_child_of_container(designer):
    from yonder.gui.designer import ReferenceNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk[1002])

    # Attached where the original is
    (ref,) = by_type(designer, ReferenceNode)
    assert ref.node_id() == 1001

    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert bnk[1002].parent == 1001
    assert 1002 in bnk[1001].children


def test_designer_unlink_from_outside_parent(designer):
    from yonder.gui.designer import SoundNode

    # Unlinking a node from a parent outside of the canvas detaches it
    bnk = designer._bnk
    designer.load_hierarchy(bnk[1002])
    (sound,) = by_type(designer, SoundNode)
    designer.unlink_terminal(sound, "Playback", True)
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert bnk[1002].parent == 0
    assert 1002 not in bnk[1001].children
    assert designer.released == [bnk[1002]]


def test_designer_load_event_actions(designer):
    from yonder.enums import ActionVerb, PropID, ValueMeaning
    from yonder.hash import calc_hash
    from yonder.gui.designer import ActionNode, ReferenceNode, RSCNode
    from yonder.types import Action, Event
    from yonder.types.action import ActionParamsExceptEntry
    from dpg_helpers import trigger

    bnk = designer._bnk
    rsc, bus = bnk[1001], bnk[2000]
    actions = [
        Action.new_play(1050, rsc),
        Action.new_pause(1051, rsc),
        Action.new_set_prop(1052, bus, PropID.Volume, -6.0, value_min=-1.0),
        Action.new_set_state(1053, "yonder_state_group", "yonder_state_a"),
    ]
    actions[2].params.except_.exceptions.append(ActionParamsExceptEntry(1002))
    bnk.add_nodes(*actions, Event.new("Play_x", [a.id for a in actions]))
    designer.load_hierarchy(bnk["Play_x"])

    pause, set_volume, set_state = by_type(designer, ActionNode)
    (rsc_node,) = by_type(designer, RSCNode)
    (bus_ref,) = by_type(designer, ReferenceNode)
    # Actions target the loaded node if there is one, otherwise the original
    assert designer._g.has_edge(pause.nid, rsc_node.nid)
    assert designer._g.has_edge(set_volume.nid, bus_ref.nid)
    assert bus_ref.node_id() == bus.id
    assert set_volume.params["value"] == -6.0
    assert set_volume.params["value_min"] == -1.0
    assert set_volume.params["meaning"] == ValueMeaning.Offset
    assert set_state.action_verb == ActionVerb.SetState
    assert set_state.params["state_value"] == calc_hash("yonder_state_a")

    trigger(set_volume._wtag("value"), -3.0)
    designer.remove_node(set_state)
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert not designer.created

    assert bnk["Play_x"].actions == [1050, 1051, 1052]
    assert bnk[1051].external_id == 1001
    value = bnk[1052].params.set_ak_prop.randomizer_modifier
    assert (value.base, value.min) == (-3.0, -1.0)
    # Only what the node shows is changed
    assert bnk[1052].params.except_.exceptions[0].object_id == 1002
    assert designer.released == [bnk[1053]]


def test_designer_load_action_verb_changed(designer):
    from yonder.enums import ActionVerb
    from yonder.gui.designer import ActionNode
    from yonder.types import Action, Event
    from dpg_helpers import trigger

    bnk = designer._bnk
    bnk.add_nodes(
        Action.new_play(1050, 1001),
        Action.new_pause(1051, 1001),
        Event.new("Play_x", [1050, 1051]),
    )
    designer.load_hierarchy(bnk["Play_x"])

    (pause,) = by_type(designer, ActionNode)
    trigger(pause._wtag("action_verb"), "Stop")
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    assert bnk[1051].action_type_enum.verb() == ActionVerb.Stop
    assert bnk[1051].external_id == 1001


def test_designer_load_event_retarget(designer):
    from yonder.gui.designer import EventNode, SCNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk["Play_s123456789"])
    designer.load_hierarchy(bnk[1010])

    (event,) = by_type(designer, EventNode)
    (sc,) = by_type(designer, SCNode)
    link(designer, event, "Play/Stop", sc, "Event")
    click(designer.tag, "Apply")
    assert not message(designer), message(designer)

    assert bnk[1030].external_id == 1010
    # The stop event follows
    assert bnk[1031].external_id == 1010
    assert bnk["Play_s123456789"].actions == [1030]


def test_designer_load_child_used_twice(designer, logged_errors):
    from yonder.gui.designer import SCNode, SoundNode

    bnk = designer._bnk
    sc = bnk[1010]
    # Play the same sound for both switches
    sc.attach(1011, "yonder_switch_b")
    designer.load_hierarchy(sc)

    (node,) = by_type(designer, SCNode)
    (sound,) = [s for s in by_type(designer, SoundNode) if s.nid == 1011]
    assert len([v for v in node.switches.values() if v]) == 3
    assert designer._g.number_of_edges(node.nid, sound.nid) == 2

    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    for switch in ("yonder_switch_a", "yonder_switch_b"):
        assert 1011 in sc.get_nodes_for_switch(switch)


def test_designer_link_same_node_twice(designer):
    from yonder.gui.designer import RSCNode, SoundNode

    rsc = designer.add_node(RSCNode)
    other = designer.add_node(RSCNode)
    sound = designer.add_node(SoundNode)
    link(designer, rsc, "Item 0", sound, "Playback")
    link(designer, rsc, "Item 1", sound, "Playback")
    assert designer._g.number_of_edges(rsc.nid, sound.nid) == 2

    # A different parent replaces both
    link(designer, other, "Item 0", sound, "Playback")
    assert not designer._g.has_edge(rsc.nid, sound.nid)


def test_designer_load_marks_shared_nodes(designer):
    from yonder.gui.designer import RSCNode, SoundNode
    from yonder.types import Action, Event

    bnk = designer._bnk
    bnk.add_nodes(Action.new_play(1050, 1001), Event.new("Play_other", [1050]))
    bnk.regenerate_tree()
    designer.load_hierarchy(bnk["Play_s123456789"])

    (rsc,) = by_type(designer, RSCNode)
    shared = rsc._wtag("shared")
    assert dpg.does_item_exist(shared)
    # Stop_s123456789 and Play_other
    assert "2" in dpg.get_value(shared)
    # Only the topmost node is marked
    for sound in by_type(designer, SoundNode):
        assert not dpg.does_item_exist(sound._wtag("shared"))


def test_designer_load_twice(designer):
    from yonder.gui.designer import RSCNode, SoundNode

    bnk = designer._bnk
    designer.load_hierarchy(bnk[1002])
    designer.load_hierarchy(bnk[1001])

    assert len(by_type(designer, RSCNode)) == 1
    assert [s.nid for s in by_type(designer, SoundNode)] == [1002, 1003]


def test_designer_released_after_clear(designer):
    bnk = designer._bnk
    designer.load_hierarchy(bnk[1001])
    designer.clear()
    assert not designer._loaded


def test_designer_track_sources(designer, tmp_path):
    from yonder.gui.designer import MSNode, MTNode
    from helpers import write_test_wem
    from dpg_helpers import trigger

    bnk = designer._bnk
    designer.load_hierarchy(bnk[2012])
    (seg,) = by_type(designer, MSNode)
    (track,) = by_type(designer, MTNode)
    assert track.sources[0].index == 0

    trigger(track._wtag("add_source"), set_value=False)
    assert len(track.sources) == 2
    track._on_wem_path_changed(None, write_test_wem(tmp_path / "b.wem"), 1)
    track.sources[1].play_at = 2000.0
    assert track.duration == pytest.approx(3.0)

    click(designer.tag, "Apply")
    assert not message(designer), message(designer)

    mt = bnk[2013]
    assert len(mt.sources) == 2
    assert mt.sources[0].media_information.source_id == 2013 + 100000
    clip = next(p for p in mt.playlist if p.source_id != 2013 + 100000)
    assert clip.play_at == 2000.0


def test_designer_track_source_removed(designer, tmp_path):
    from yonder.gui.designer import MTNode
    from helpers import write_test_wem

    bnk = designer._bnk
    designer.load_hierarchy(bnk[2012])
    (track,) = by_type(designer, MTNode)
    track._on_add_source()
    track._on_wem_path_changed(None, write_test_wem(tmp_path / "b.wem"), 1)
    track._on_remove_source(None, None, 0)

    click(designer.tag, "Apply")
    assert not message(designer), message(designer)
    (source,) = bnk[2013].sources
    assert source.media_information.source_id != 2013 + 100000
    assert [p.source_id for p in bnk[2013].playlist] == [
        source.media_information.source_id
    ]


def test_designer_arrange_tracks(designer, logged_errors):
    from yonder.gui.designer import MSNode
    from dpg_helpers import trigger

    bnk = designer._bnk
    designer.load_hierarchy(bnk[2012])
    (seg,) = by_type(designer, MSNode)

    trigger(seg._wtag("arrange"), set_value=False)
    assert dpg.does_item_exist(seg._wtag("arranger_window"))
    assert seg._arranger is not None

    designer.remove_node(seg)
    assert not dpg.does_item_exist(seg._wtag("arranger_window"))


def test_designer_arrange_without_tracks(designer, logged_errors):
    from yonder.gui.designer import MSNode
    from dpg_helpers import trigger

    seg = designer.add_node(MSNode)
    trigger(seg._wtag("arrange"), set_value=False)
    assert not dpg.does_item_exist(seg._wtag("arranger_window"))


def test_designer_apply_unchanged_quirks(designer):
    """Vanilla quirks the designer cannot show survive applying."""
    from yonder.enums import ActionScope, PropID, ValueMeaning
    from yonder.types import Action, Event
    from yonder.types.base_types import PlaylistItem, TrackSrcInfo

    bnk = designer._bnk
    # A playlist entry for a sound from another bank
    bnk[1001].playlist.items.append(PlaylistItem(999))
    # A clip posting an event instead of playing a source
    bnk[2013].playlist.append(TrackSrcInfo(event_id=12345, play_at=500.0))
    # A child the decision tree doesn't refer to
    bnk[2010].children.add(998)
    # A switch played by a sound from another bank
    bnk[1010].attach(997, "yonder_switch_a")
    # An action affecting everything, and one with a setting it doesn't use
    reset = Action.new_reset_prop(1051, 2000, PropID.Volume)
    reset.params.set_ak_prop.value_meaning = ValueMeaning.Offset
    bnk.add_nodes(
        Action.new_unmute(1050, 0, scope=ActionScope.All),
        reset,
        Event.new("Play_x", [1050, 1051]),
    )
    before = {n.id: n.to_dict() for n in bnk.hirc.objects}

    for root in ("Play_s123456789", "Play_m123456789", "Play_x", 1010):
        designer.load_hierarchy(bnk[root])
    designer.build_nodes()

    changed = [n for n in bnk.hirc.objects if n.to_dict() != before[n.id]]
    assert not changed


def test_update_children():
    from yonder.gui.designer.graph_designer_node import update_children

    # 3 is not referred to and stays, 4 is referred to but not a child
    assert update_children([1, 2, 3], {1, 2, 4}, {1, 4, 5}) == [1, 3, 5]


def test_designer_can_load():
    from yonder.gui.dialogs.graph_designer import graph_designer_dialog
    from yonder.types import Action, ActorMixer, Event, Sound

    assert graph_designer_dialog.can_load(Sound(1))
    assert graph_designer_dialog.can_load(Event(1))
    assert not graph_designer_dialog.can_load(Action.new_play(1, 2))
    assert not graph_designer_dialog.can_load(ActorMixer(1))


def test_designer_apply_unchanged_real_bank(real_bank_path, dpg_ctx):
    """Loading and applying a hierarchy without touching it changes nothing."""
    import networkx as nx
    from yonder.gui.dialogs.graph_designer import graph_designer_dialog
    from yonder.types import Event

    bnk = Soundbank.load(real_bank_path)
    events = [n for n in bnk.hirc.objects if isinstance(n, Event)][:30]

    # Comparing the whole bank takes ages for the main banks
    affected = set()
    for event in events:
        for nid in nx.descendants(bnk.tree, event.id) | {event.id}:
            affected |= {nid, getattr(bnk.get(nid), "parent", 0)}
    before = {nid: bnk[nid].to_dict() for nid in affected if nid in bnk}

    for event in events:
        dlg = graph_designer_dialog(
            bnk, lambda *args: None, add_default_nodes=False, tag="graph_designer"
        )
        dlg.load_hierarchy(event)
        dlg.build_nodes()
        dlg._on_close()

    changed = [bnk[nid] for nid, data in before.items() if bnk[nid].to_dict() != data]
    assert not changed, changed[:10]
