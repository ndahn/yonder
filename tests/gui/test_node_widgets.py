"""The attribute widgets of the node panel."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import HIRCNode, Soundbank

from dpg_helpers import click, find_items, trigger


class NodePanel:
    """Widgets for a single node, recording the panel's callbacks."""

    def __init__(self, bnk: Soundbank, node: HIRCNode):
        from yonder.gui.panels.node_widgets import create_node_widgets

        self.bnk = bnk
        self.node = node
        self.changed: list[HIRCNode] = []
        self.selected: list[HIRCNode | int] = []
        self.structure_changed = 0
        self.pinned: list[list[HIRCNode]] = []

        def on_structure_changed() -> None:
            self.structure_changed += 1

        with dpg.window() as self.window:
            self.tag = create_node_widgets(
                bnk,
                node,
                lambda s, n, u: self.changed.append(n),
                lambda s, n, u: self.selected.append(n),
                on_structure_changed,
                self.pinned.append,
            )


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


def node_of_type(bnk: Soundbank, type_name: str) -> HIRCNode:
    return next(n for n in bnk if n.type_name == type_name)


# === Switch container ===


def test_switch_container_add_node(demo: Soundbank, dpg_ctx):
    from yonder.types import Sound

    sc = node_of_type(demo, "SwitchContainer")
    switch = sc.switch_groups[0]
    snd = Sound.new(demo.new_id())
    demo.add_nodes(snd)

    panel = NodePanel(demo, sc)
    switch_tag = f"{panel.tag}/node_{sc.id}/switch_{switch.switch_id}"
    click(switch_tag, "+ Add Node")
    # The new row has no node yet
    assert 0 not in sc.children
    assert 0 not in sc.get_nodes_for_switch(switch.switch_id)

    pick_node(switch_tag, snd.id)
    assert snd.id in sc.get_nodes_for_switch(switch.switch_id)
    assert snd.id in sc.children
    assert snd.parent == sc.id
    assert any(p.node_id == snd.id for p in sc.switch_params)
    assert panel.changed
    demo.solve()
    assert demo.verify() <= 1


def test_switch_container_remove_node(demo: Soundbank, dpg_ctx):
    from dpg_helpers import click_remove

    sc = node_of_type(demo, "SwitchContainer")
    switch = next(g for g in sc.switch_groups if g.nodes)
    (nid,) = switch.nodes

    panel = NodePanel(demo, sc)
    switch_tag = f"{panel.tag}/node_{sc.id}/switch_{switch.switch_id}"
    (table,) = [t for t in find_items(switch_tag, type="mvTable")]
    click_remove(table, 0)

    assert sc.get_nodes_for_switch(switch.switch_id) == []
    # Still a child, it is just not assigned to any switch
    assert nid in sc.children
    demo.solve()
    assert demo.verify() <= 1


# === Hierarchy ===


def row_widgets(anchor: str, type: str) -> list[int | str]:
    """Widgets in the same row as the given text item."""
    return find_items(dpg.get_item_parent(anchor), type=type)


def select_buttons(root: int | str) -> list[str]:
    return [
        str(dpg.get_item_alias(b))
        for b in find_items(root, type="mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("/select_button")
    ]


def node_selector(root: int | str, index: int = -1) -> str:
    return select_buttons(root)[index].removesuffix("/select_button")


def pick_node(root: int | str, node_id: int, index: int = -1) -> None:
    """Pick a node with one of the node selectors below root."""
    from dpg_helpers import select_in_node_dialog

    select_in_node_dialog(node_selector(root, index), "Select Node", node_id)


def enter_node(root: int | str, node_id: int, index: int = -1) -> None:
    """Type a node id into one of the node selectors below root."""
    trigger(f"{node_selector(root, index)}/text_input", str(node_id))


def offered_nodes(root: int | str, index: int = -1) -> set[int]:
    """The nodes the selection dialog of a node selector below root lists."""
    from dpg_helpers import new_windows

    before = set(dpg.get_windows())
    trigger(f"{node_selector(root, index)}/select_button", set_value=False)
    (dialog,) = new_windows(before)
    # Rows are labelled "#<id>" or "[<type>] #<id>"
    rows = find_items(dialog, type="mvSelectable")
    offered = {int(dpg.get_item_label(r).split("#")[-1]) for r in rows}
    dpg.delete_item(dialog)
    return offered


def test_change_actor_mixer(demo: Soundbank, dpg_ctx):
    from yonder.gui.widgets import DpgItem
    from yonder.types import ActorMixer
    from yonder.gui.dialogs.edit_markers_dialog import edit_markers_dialog
    from dpg_helpers import new_windows

    old_amx, new_amx = demo.query(node_type=ActorMixer)
    snd = demo[1002]
    root = demo[1001]
    assert root.parent == old_amx.id

    panel = NodePanel(demo, snd)
    (button,) = [
        b
        for b in row_widgets(f"{panel.tag}/amx_is", "mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("/select_button")
    ]
    before = set(dpg.get_windows())
    trigger(button, set_value=False)
    (dialog,) = [
        w for w in new_windows(before) if dpg.get_item_label(w) == "Select ActorMixer"
    ]
    dlg = DpgItem.get_instance(dialog)
    trigger(dlg._row_tags[new_amx.id].selectable, True)
    click(dialog, "Okay")

    # The branch root is what hangs below the actor mixer
    assert root.parent == new_amx.id
    assert root.id in new_amx.children
    assert root.id not in old_amx.children
    assert panel.structure_changed
    demo.solve()
    assert demo.verify() <= 1


def test_change_parent(demo: Soundbank, dpg_ctx):
    snd = demo[1002]
    old_parent = demo[1001]
    new_parent = demo[1020]

    panel = NodePanel(demo, snd)
    pick_node(dpg.get_item_parent(f"{panel.tag}/parent_is"), new_parent.id)

    assert snd.parent == new_parent.id
    assert snd.id in new_parent.children
    assert snd.id not in old_parent.children
    assert panel.structure_changed
    demo.solve()
    assert demo.verify() <= 1


def test_change_parent_invalid(demo: Soundbank, dpg_ctx, logged_errors):
    snd = demo[1002]
    old_parent = demo[1001]
    evt = next(n for n in demo if n.type_name == "Event")

    panel = NodePanel(demo, snd)
    enter_node(dpg.get_item_parent(f"{panel.tag}/parent_is"), evt.id)

    # Nothing changed
    assert snd.parent == old_parent.id
    assert snd.id in old_parent.children
    assert logged_errors
    logged_errors.clear()


def test_parent_candidates(demo: Soundbank, dpg_ctx):
    panel = NodePanel(demo, demo[1002])
    offered = offered_nodes(dpg.get_item_parent(f"{panel.tag}/parent_is"))

    # Containers of the actor-mixer hierarchy only
    assert {1001, 1010, 1020} <= offered
    assert not offered & {1002, 1030, 2000, 2010, 2012}


# === Actions ===


def test_action_change_target(demo: Soundbank, dpg_ctx):
    play = demo[1030]
    new_target = demo[1020]

    panel = NodePanel(demo, play)
    (target_text,) = [
        t
        for t in find_items(panel.tag, type="mvText")
        if dpg.get_value(t) == "Target: "
    ]
    pick_node(dpg.get_item_parent(target_text), new_target.id)
    assert play.external_id == new_target.id
    assert panel.structure_changed


def test_action_change_target_invalid(demo: Soundbank, dpg_ctx, logged_errors):
    play = demo[1030]
    target = play.external_id

    panel = NodePanel(demo, play)
    (target_text,) = [
        t
        for t in find_items(panel.tag, type="mvText")
        if dpg.get_value(t) == "Target: "
    ]
    # Actions can't target other actions
    enter_node(dpg.get_item_parent(target_text), demo[1031].id)
    assert play.external_id == target
    assert logged_errors
    logged_errors.clear()


@pytest.mark.parametrize("action_type", ["Play", "PlayEvent"])
def test_action_target_candidates(demo: Soundbank, dpg_ctx, action_type):
    from yonder.enums import ActionType
    from yonder.types import Event

    play = demo[1030]
    play.change_type(ActionType[action_type])
    panel = NodePanel(demo, play)
    (target_text,) = [
        t
        for t in find_items(panel.tag, type="mvText")
        if dpg.get_value(t) == "Target: "
    ]
    offered = offered_nodes(dpg.get_item_parent(target_text))

    events = {e.id for e in demo.query(node_type=Event)}
    if action_type == "PlayEvent":
        assert offered == events
    else:
        assert {1001, 1002, 2000, 2010} <= offered
        assert not offered & (events | {1030, 1031})


# === Random sequence container ===


def test_rsc_playlist_is_readonly(demo: Soundbank, dpg_ctx):
    rsc = demo[1001]
    panel = NodePanel(demo, rsc)
    table = f"{panel.tag}/randomsequencecontainer/playlist/table"
    # Items can be jumped to, but not replaced here
    inputs = find_items(
        table,
        type="mvInputText",
        predicate=lambda i: str(dpg.get_item_alias(i)).endswith("/text_input"),
    )
    assert len(inputs) == len(rsc.playlist.items)
    assert not select_buttons(table)


# === Sound sources ===


def change_source_type(panel: NodePanel, source_type: str, answer: str = "Yes") -> None:
    from dpg_helpers import find_dialog

    (combo,) = find_items(
        panel.tag,
        type="mvCombo",
        predicate=lambda i: str(dpg.get_item_alias(i)).endswith("_source_type"),
    )
    trigger(combo, source_type)
    click(find_dialog("Move sound file to correct location?"), answer)


def streamed_wem(bnk: Soundbank, source_id: int):
    return bnk.bnk_dir.parent / "wem" / str(source_id)[:2] / f"{source_id}.wem"


@pytest.mark.parametrize("new_type", ["Streaming", "PrefetchStreaming"])
def test_sound_source_to_streaming(demo: Soundbank, dpg_ctx, gui_config, new_type):
    from yonder.enums import SourceType

    snd = demo[1002]
    sid = snd.bank_source_data.media_information.source_id
    embedded = demo.bnk_dir / f"{sid}.wem"
    full = embedded.read_bytes()

    panel = NodePanel(demo, snd)
    change_source_type(panel, new_type)

    assert snd.bank_source_data.source_type == SourceType[new_type]
    assert streamed_wem(demo, sid).read_bytes() == full
    if new_type == "PrefetchStreaming":
        # The bank keeps the beginning of the streamed file
        snippet = embedded.read_bytes()
        assert 0 < len(snippet) < len(full)
        assert full.startswith(snippet)
        assert snd.bank_source_data.media_information.in_memory_media_size == len(
            snippet
        )
    else:
        assert not embedded.exists()


def test_sound_source_to_embedded(demo: Soundbank, dpg_ctx, gui_config):
    from yonder.enums import SourceType

    snd = demo[1002]
    sid = snd.bank_source_data.media_information.source_id
    embedded = demo.bnk_dir / f"{sid}.wem"
    full = embedded.read_bytes()
    streamed = streamed_wem(demo, sid)
    streamed.parent.mkdir(parents=True)
    embedded.rename(streamed)
    snd.bank_source_data.source_type = SourceType.Streaming

    panel = NodePanel(demo, snd)
    change_source_type(panel, "Embedded")

    assert snd.bank_source_data.source_type == SourceType.Embedded
    assert embedded.read_bytes() == full
    assert not streamed.exists()


def test_sound_source_without_moving(demo: Soundbank, dpg_ctx, gui_config):
    from yonder.enums import SourceType

    snd = demo[1002]
    sid = snd.bank_source_data.media_information.source_id
    panel = NodePanel(demo, snd)
    change_source_type(panel, "Streaming", answer="No")

    # Only the type changes
    assert snd.bank_source_data.source_type == SourceType.Streaming
    assert (demo.bnk_dir / f"{sid}.wem").is_file()
    assert not streamed_wem(demo, sid).exists()


def test_sound_source_keeps_external_wems(
    demo: Soundbank, dpg_ctx, gui_config, tmp_path
):
    from yonder.enums import SourceType

    snd = demo[1002]
    sid = snd.bank_source_data.media_information.source_id
    embedded = demo.bnk_dir / f"{sid}.wem"

    # Streamed sound in the game folder
    game_wem = tmp_path / "game" / "sd" / "wem" / str(sid)[:2] / f"{sid}.wem"
    game_wem.parent.mkdir(parents=True)
    embedded.rename(game_wem)
    gui_config.bankdirs = [str(tmp_path / "game")]
    snd.bank_source_data.source_type = SourceType.Streaming

    panel = NodePanel(demo, snd)
    change_source_type(panel, "Embedded")

    assert embedded.read_bytes() == game_wem.read_bytes()


def browse_source(panel: NodePanel, file_dialogs, wem) -> None:
    file_dialogs.answer(wem)
    click(panel.tag, "Browse")


def test_sound_browse_source(
    demo: Soundbank, dpg_ctx, gui_config, file_dialogs, tmp_path
):
    from helpers import write_test_wem

    snd = demo[1002]
    old_sid = snd.bank_source_data.media_information.source_id
    # Another sound uses the same audio
    demo[1003].bank_source_data.media_information.source_id = old_sid

    new_wem = write_test_wem(tmp_path / "555.wem", 0.5)
    panel = NodePanel(demo, snd)
    browse_source(panel, file_dialogs, new_wem)

    assert snd.bank_source_data.media_information.source_id == 555
    assert (demo.bnk_dir / "555.wem").is_file()
    # Still used by the other sound
    assert (demo.bnk_dir / f"{old_sid}.wem").is_file()
    assert panel.changed


def test_sound_browse_then_change_type(
    demo: Soundbank, dpg_ctx, gui_config, file_dialogs, tmp_path
):
    from helpers import write_test_wem

    snd = demo[1002]
    new_wem = write_test_wem(tmp_path / "555.wem", 0.5)
    panel = NodePanel(demo, snd)
    browse_source(panel, file_dialogs, new_wem)
    change_source_type(panel, "Streaming")

    # The new sound was moved
    assert streamed_wem(demo, 555).is_file()
    assert not (demo.bnk_dir / "555.wem").exists()


# === Attenuation ===


@pytest.fixture
def attenuation(demo: Soundbank):
    return node_of_type(demo, "Attenuation")


def test_attenuation_cone(demo: Soundbank, attenuation, dpg_ctx):
    from yonder.types.serialization import verify_values

    panel = NodePanel(demo, attenuation)
    trigger(f"{panel.tag}/atttenuation/cone_enabled", True)
    assert attenuation.is_cone_enabled == 1

    values = {
        "inside_degrees": 90.0,
        "outside_degrees": 180.0,
        "outside_volume": -6.0,
        "low_pass": 10.0,
        "high_pass": 20.0,
    }
    for key, val in values.items():
        trigger(f"{panel.tag}/atttenuation/{key}", val)
        assert getattr(attenuation.cone_params, key) == val

    verify_values(attenuation, True)
    assert len(panel.changed) == 1 + len(values)


def test_attenuation_curve_param(demo: Soundbank, attenuation, dpg_ctx):
    panel = NodePanel(demo, attenuation)
    assert attenuation.curves
    trigger(f"{panel.tag}/attenuation/curve_param_1", "Curve #0")
    assert attenuation.curves_to_use[1] == 0
    trigger(f"{panel.tag}/attenuation/curve_param_1", "-")
    assert attenuation.curves_to_use[1] == -1


# === Events ===


def test_event_add_action(demo: Soundbank, dpg_ctx):
    evt = demo.get(calc_hash("Play_s123456789"))
    before = list(evt.actions)

    panel = NodePanel(demo, evt)
    click(f"{panel.tag}/event/actions/table", "+ Add Action")

    assert len(evt.actions) == len(before) + 1
    new_action = demo[evt.actions[-1]]
    assert new_action.type_name == "Action"


def test_event_remove_action(demo: Soundbank, dpg_ctx):
    from dpg_helpers import click_remove

    evt = demo.get(calc_hash("Play_s123456789"))
    panel = NodePanel(demo, evt)
    click_remove(f"{panel.tag}/event/actions/table", 0)
    assert evt.actions == []


def test_event_action_target(demo: Soundbank, dpg_ctx):
    evt = demo.get(calc_hash("Play_s123456789"))
    action = demo[evt.actions[0]]
    panel = NodePanel(demo, evt)
    pick_node(f"{panel.tag}/event/actions/table", 1020)
    assert action.external_id == 1020


# === States ===


@pytest.fixture
def state(demo: Soundbank):
    return node_of_type(demo, "State")


def values_table(panel: NodePanel) -> int | str:
    (table,) = [
        t
        for t in find_items(panel.tag, type="mvTable")
        if find_items(t, label="+ Value", type="mvButton")
    ]
    return table


def test_state_values(demo: Soundbank, state, dpg_ctx):
    from yonder.enums import PropID
    from yonder.types.serialization import verify_values

    panel = NodePanel(demo, state)
    table = values_table(panel)
    count = len(state.parameters)

    click(table, "+ Value")
    assert len(state.parameters) == len(state.values) == count + 1

    combos = find_items(table, type="mvCombo")
    trigger(combos[-1], PropID.Pitch.name)
    assert state.parameters[-1] == PropID.Pitch

    # Properties must be unique
    trigger(combos[0], PropID.Pitch.name)
    assert state.parameters[0] != PropID.Pitch

    floats = find_items(table, type="mvInputFloat")
    trigger(floats[-1], 50.0)
    assert state.values[-1] == 50.0
    verify_values(state, True)


def test_state_remove_value(demo: Soundbank, state, dpg_ctx):
    from dpg_helpers import click_remove

    panel = NodePanel(demo, state)
    count = len(state.parameters)
    click_remove(values_table(panel), 0)
    assert len(state.parameters) == len(state.values) == count - 1


def test_state_references_are_links(demo: Soundbank, state, dpg_ctx):
    panel = NodePanel(demo, state)
    (refs,) = [
        t
        for t in find_items(panel.tag, type="mvTable")
        if dpg.get_item_label(dpg.get_item_parent(t)) == "References"
        or not find_items(t, type="mvCombo")
    ][:1]
    assert find_items(refs, type="mvInputText")
    # Selecting a different referee is not supported
    assert not select_buttons(refs)


# === Music switch container ===


def test_msc_change_leaf(demo: Soundbank, dpg_ctx):
    from yonder.types import MusicRandomSequenceContainer

    msc = demo[2010]
    new_leaf = MusicRandomSequenceContainer.new(demo.new_id())
    demo.add_nodes(new_leaf)

    panel = NodePanel(demo, msc)
    pick_node(f"{panel.tag}/musicswitchcontainer/decision_tree", new_leaf.id)

    assert new_leaf.id in msc.get_flat_tree(string_keys=False).values()
    assert new_leaf.id in msc.children
    assert new_leaf.parent == msc.id

    # The previous leaf is no longer used, so it's no longer a child
    old_leaf = demo[2011]
    assert old_leaf.id not in msc.children
    assert old_leaf.parent == 0
    assert old_leaf.id in panel.pinned[-1]
    demo.solve()
    assert demo.verify() <= 1


def test_msc_leaf_candidates(demo: Soundbank, dpg_ctx):
    panel = NodePanel(demo, demo[2010])
    offered = offered_nodes(f"{panel.tag}/musicswitchcontainer/decision_tree")
    assert offered == {2010, 2011, 2012}


def test_msc_add_branch_candidates(demo: Soundbank, dpg_ctx):
    from yonder.gui.widgets import DpgItem
    from dpg_helpers import new_windows

    panel = NodePanel(demo, demo[2010])
    editor = DpgItem.get_instance(f"{panel.tag}/musicswitchcontainer/decision_tree")
    before = set(dpg.get_windows())
    editor._on_add_branch_dialog()
    (dialog,) = new_windows(before)
    assert offered_nodes(dialog) == {2010, 2011, 2012}


def test_msc_remove_branch_releases_leaf(demo: Soundbank, dpg_ctx):
    from yonder.gui.widgets import DpgItem

    msc, mrsc = demo[2010], demo[2011]
    panel = NodePanel(demo, msc)
    editor = DpgItem.get_instance(f"{panel.tag}/musicswitchcontainer/decision_tree")
    ((path, branch),) = list(editor.branches())
    editor._on_delete_branch(None, None, (branch, len(path) - 1))

    assert mrsc.id not in msc.children
    assert mrsc.parent == 0
    assert mrsc.id in panel.pinned[-1]


def test_msc_change_leaf_detaches(demo: Soundbank, dpg_ctx):
    msc = demo[2010]
    mrsc = demo[2011]
    seg = demo[2012]

    panel = NodePanel(demo, msc)
    pick_node(f"{panel.tag}/musicswitchcontainer/decision_tree", seg.id)

    assert seg.parent == msc.id
    assert seg.id in msc.children
    assert seg.id not in mrsc.children


# === Layer container ===


def test_layer_container_layers(demo: Soundbank, dpg_ctx):
    from dpg_helpers import click_remove

    lc = demo[1020]
    count = len(lc.layers)
    panel = NodePanel(demo, lc)
    (table,) = [
        t
        for t in find_items(panel.tag, type="mvTable")
        if find_items(t, label="+ Layer", type="mvButton")
    ]

    click(table, "+ Layer")
    assert len(lc.layers) == count + 1
    click_remove(table, count)
    assert len(lc.layers) == count


# === Properties ===


def props_table(panel: NodePanel) -> int | str:
    (table,) = find_items(f"{panel.tag}/properties", type="mvTable")
    return table


def footer_combo(table) -> int | str:
    return find_items(table, type="mvCombo")[-1]


def test_properties_edit(demo: Soundbank, dpg_ctx):
    from yonder.enums import PropID

    snd = demo[1002]
    panel = NodePanel(demo, snd)
    table = props_table(panel)

    trigger(footer_combo(table), PropID.Pitch.name)
    assert snd.get_property(PropID.Pitch) == 0.0

    table = props_table(panel)
    values = find_items(table, type="mvDragDouble")
    trigger(values[-1], 100.0)
    assert snd.get_property(PropID.Pitch) == 100.0

    # Change the type of the volume row
    trigger(find_items(table, type="mvCombo")[0], PropID.LPF.name)
    assert snd.get_property(PropID.Volume, None) is None
    assert snd.get_property(PropID.LPF) == 0.0

    (remove,) = [
        b
        for b in find_items(table, type="mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("remove_0")
    ]
    trigger(remove, set_value=False)
    assert snd.get_property(PropID.LPF, None) is None
    assert snd.get_property(PropID.Pitch) == 100.0


def test_properties_random_range(demo: Soundbank, dpg_ctx):
    from yonder.enums import PropID
    from dpg_helpers import new_windows

    snd = demo[1002]
    panel = NodePanel(demo, snd)
    assert snd.can_randomize_properties()
    table = props_table(panel)

    before = set(dpg.get_windows())
    (range_button,) = [
        b
        for b in find_items(table, type="mvImageButton")
        if str(dpg.get_item_alias(b)).endswith("range_0")
    ]
    trigger(range_button, set_value=False)
    (dialog,) = new_windows(before)
    enable, rmin, rmax = (
        find_items(dialog, type="mvCheckbox")[0],
        *find_items(dialog, type="mvDragFloat"),
    )
    dpg.set_value(rmin, -2.0)
    dpg.set_value(rmax, 2.0)
    trigger(enable, True)

    assert snd.get_property_range(PropID.Volume) == (-2.0, 2.0)
    trigger(enable, False)
    assert not snd.property_ranges


def test_properties_range_dialogs_per_node(demo: Soundbank, dpg_ctx):
    from dpg_helpers import new_windows

    dialogs = []
    for nid in (1002, 1003):
        panel = NodePanel(demo, demo[nid])
        (range_button,) = [
            b
            for b in find_items(props_table(panel), type="mvImageButton")
            if str(dpg.get_item_alias(b)).endswith("range_0")
        ]
        before = set(dpg.get_windows())
        trigger(range_button, set_value=False)
        dialogs.append(new_windows(before))
        # Like the app, which replaces the panel when selecting another node
        dpg.delete_item(panel.window)

    # Both nodes have a volume, but each gets its own dialog
    assert all(len(d) == 1 for d in dialogs)


# === RTPCs ===


def rtpc_table(panel: NodePanel):
    from yonder.gui.widgets import DpgItem

    (window,) = find_items(f"{panel.tag}/rtpc", type="mvChildWindow")[:1]
    return DpgItem.get_instance(window)


def test_rtpc_add_and_edit(demo: Soundbank, dpg_ctx):
    from yonder.enums import CurveScaling, RtpcAccum, RtpcType
    from yonder.types.serialization import verify_values

    snd = demo[1002]
    panel = NodePanel(demo, snd)
    table = rtpc_table(panel)

    click(f"{panel.tag}/rtpc", "+ Add RTPC")
    click(f"{panel.tag}/rtpc", "+ Add RTPC")
    assert len(snd.rtpcs) == 2

    rtpc = snd.rtpcs[0]
    trigger(table._item_tag(0, "rtpc_type"), RtpcType.Modulator.name)
    assert rtpc.rtpc_type == RtpcType.Modulator
    trigger(table._item_tag(0, "rtpc_accum"), RtpcAccum.Additive.name)
    assert rtpc.rtpc_accum == RtpcAccum.Additive
    trigger(table._item_tag(0, "curve_scaling"), CurveScaling.DB.name)
    assert rtpc.curve_scaling == CurveScaling.DB

    verify_values(snd, True)


def test_rtpc_remove(demo: Soundbank, dpg_ctx):
    snd = demo[1002]
    panel = NodePanel(demo, snd)
    click(f"{panel.tag}/rtpc", "+ Add RTPC")
    click(f"{panel.tag}/rtpc", "+ Add RTPC")
    second = snd.rtpcs[1]

    table = rtpc_table(panel)
    (remove,) = [
        b
        for b in find_items(table.tag, type="mvImageButton")
        if dpg.get_item_user_data(b) == 0
    ]
    trigger(remove, set_value=False)
    assert snd.rtpcs == [second]


def test_rtpc_unknown_parameter(demo: Soundbank, dpg_ctx):
    from yonder.types.base_types import RTPC

    snd = demo[1002]
    # E.g. from a newer game version
    snd.rtpcs.append(RTPC(id=demo.new_id(), param_id=1000))
    NodePanel(demo, snd)


# === State chunks ===


@pytest.fixture
def stateful(demo: Soundbank) -> HIRCNode:
    """The actor mixer controlling a property through states."""
    return next(n for n in demo if hasattr(n, "states") and n.states.state_group_chunks)


def states_widget(panel: NodePanel):
    from yonder.gui.widgets import DpgItem
    from yonder.gui.widgets.states_table import add_states_table

    for item in find_items(f"{panel.tag}/states", type="mvChildWindow"):
        inst = DpgItem.get_instance(item)
        if isinstance(inst, add_states_table):
            return inst

    raise AssertionError("No states table")


def test_states_add_property(demo: Soundbank, stateful, dpg_ctx):
    from yonder.enums import PropID

    panel = NodePanel(demo, stateful)
    widget = states_widget(panel)
    count = len(stateful.states.state_property_info)

    click(widget._t("properties_table") + "/table", "+ Property")
    assert len(stateful.states.state_property_info) == count + 1

    # Change which property is controlled
    combo = find_items(widget._t("properties_table") + "/table", type="mvCombo")[-2]
    free = dpg.get_item_configuration(combo)["items"]
    trigger(combo, free[0])
    assert stateful.states.state_property_info[-1].property == PropID[free[0]]

    checkbox = find_items(widget._t("properties_table") + "/table", type="mvCheckbox")[
        -1
    ]
    trigger(checkbox, True)
    assert stateful.states.state_property_info[-1].in_db == 1


def test_states_add_group_and_value(demo: Soundbank, stateful, dpg_ctx):
    panel = NodePanel(demo, stateful)
    widget = states_widget(panel)
    groups = len(stateful.states.state_group_chunks)

    click(widget._t("states_table") + "/table", "+ State Group")
    assert len(stateful.states.state_group_chunks) == groups + 1

    group = stateful.states.state_group_chunks[-1]
    buttons = find_items(
        widget._t("states_table") + "/table", label="+ State Value", type="mvButton"
    )
    trigger(buttons[-1], set_value=False)
    assert len(group.states) == 1


def test_states_refresh_drops_popups(demo: Soundbank, stateful, dpg_ctx):
    panel = NodePanel(demo, stateful)
    widget = states_widget(panel)

    def popups() -> list:
        aliases = [dpg.get_item_alias(w) for w in dpg.get_windows()]
        return [a for a in aliases if a.startswith(widget._t("")) and "popup" in a]

    num_popups = len(popups())
    assert num_popups

    widget.refresh()
    widget.refresh()
    # Only the popups of the current rows remain
    assert len(popups()) == num_popups


def test_states_remove_property(demo: Soundbank, stateful, dpg_ctx):
    from yonder.enums import PropID
    from dpg_helpers import click_remove, find_dialog
    from yonder.types.base_types import AkState

    # A state value without a state node yet
    stateful.states.state_group_chunks[0].states.append(AkState())
    state = demo[stateful.states.state_group_chunks[0].states[0].state_instance_id]
    assert state.has_param_for(PropID.Volume)

    panel = NodePanel(demo, stateful)
    widget = states_widget(panel)
    click_remove(widget._t("properties_table") + "/table", 0)
    click(find_dialog("Remove the property"), "All")

    assert not stateful.states.state_property_info
    assert not state.has_param_for(PropID.Volume)


def test_states_override(demo: Soundbank, stateful, dpg_ctx):
    from yonder.enums import PropID

    state = demo[stateful.states.state_group_chunks[0].states[0].state_instance_id]
    panel = NodePanel(demo, stateful)
    widget = states_widget(panel)
    table = widget._t("states_table") + "/table"

    (checkbox,) = find_items(table, type="mvCheckbox")
    trigger(checkbox, False)
    assert not state.has_param_for(PropID.Volume)
    trigger(checkbox, True)
    (value,) = find_items(table, type="mvInputFloat")
    trigger(value, -12.0)
    assert state.get_param(PropID.Volume) == -12.0


def test_rsc_settings(demo: Soundbank, dpg_ctx):
    from yonder.enums import PlaybackMode, RandomMode
    from yonder.types.serialization import verify_values

    rsc = demo[1001]
    panel = NodePanel(demo, rsc)
    base = f"{panel.tag}/randomsequencecontainer"

    trigger(f"{base}/playback_mode", PlaybackMode.Sequence.name)
    assert rsc.mode == PlaybackMode.Sequence
    trigger(f"{base}/random_mode", RandomMode.Shuffle.name)
    assert rsc.random_mode == RandomMode.Shuffle
    trigger(f"{base}/loop_count", 3)
    assert rsc.loop_count == 3
    trigger(f"{base}/avoid_repeat_count", 1)
    assert rsc.avoid_repeat_count == 1

    weights = find_items(f"{base}/playlist/table", type="mvInputInt")
    trigger(weights[1], 25000)
    assert rsc.playlist.items[1].weight == 25000
    verify_values(rsc, True)


# === Music tracks ===


def preview_of(panel: NodePanel):
    from yonder.gui.widgets import DpgItem
    from yonder.gui.widgets.signal_preview import add_signal_preview

    for item in find_items(panel.tag):
        inst = DpgItem.get_instance(item)
        if isinstance(inst, add_signal_preview):
            return inst

    raise AssertionError("No signal preview")


def test_music_track_loop_and_trims(demo: Soundbank, dpg_ctx, gui_config):
    from yonder.enums import MarkerId

    track = demo[2013]
    seg = demo[2012]
    panel = NodePanel(demo, track)
    preview = preview_of(panel)

    preview._on_loop_input(None, 1500.0, "end")
    assert seg.get_marker_pos(MarkerId.LoopEnd) == 1500.0
    assert seg.get_marker_pos(MarkerId.LoopStart) == 0.0

    preview._on_trim_input(None, 200.0, "begin")
    assert track.get_trims(0)[0] == 200.0
    # Balanced so the track still starts with the segment
    assert track.playlist[0].play_at == -200.0
    assert panel.changed


def test_music_track_user_markers(demo: Soundbank, dpg_ctx, gui_config):
    from yonder.enums import MarkerId

    track = demo[2013]
    seg = demo[2012]
    seg.set_marker("yonder_marker", 500.0)
    panel = NodePanel(demo, track)
    preview = preview_of(panel)

    mid = calc_hash("yonder_marker")
    preview._on_user_marker_input(None, 700.0, mid)
    assert seg.get_marker_pos(mid) == 700.0
    # The loop is kept
    assert seg.get_marker_pos(MarkerId.LoopEnd) == 1000.0


# === Music segments ===


def marker_table(panel: NodePanel) -> int | str:
    (table,) = find_items(f"{panel.tag}/musicsegment/markers", type="mvTable")
    return table


def test_segment_markers(demo: Soundbank, dpg_ctx):
    from yonder.enums import MarkerId

    seg = demo[2012]
    panel = NodePanel(demo, seg)
    table = marker_table(panel)

    floats = find_items(table, type="mvInputFloat")
    trigger(floats[1], 1500.0)
    assert seg.get_marker_pos(MarkerId.LoopEnd) == 1500.0

    click(table, "+ Add Marker")
    assert len(seg.markers) == 3
    assert panel.changed


def test_segment_add_marker_after_removal(demo: Soundbank, dpg_ctx):
    from dpg_helpers import click_remove

    seg = demo[2012]
    panel = NodePanel(demo, seg)
    table = marker_table(panel)

    click(table, "+ Add Marker")
    click_remove(table, 0)
    click(table, "+ Add Marker")

    # Every row is its own marker
    assert len(seg.markers) == 3
    assert len({m.id for m in seg.markers}) == 3
    assert len(dpg.get_item_children(table, slot=1)) - 1 == 3


def test_segment_rename_markers(demo: Soundbank, dpg_ctx, logged_errors):
    from yonder.enums import MarkerId

    seg = demo[2012]
    panel = NodePanel(demo, seg)
    table = marker_table(panel)
    loop_end = next(m for m in seg.markers if m.id == MarkerId.LoopEnd)

    # Inputs are the marker names, one per row
    names = find_items(table, type="mvInputText")
    trigger(names[1], "yonder_cue")
    assert loop_end.id == calc_hash("yonder_cue")
    assert loop_end.string == "yonder_cue"
    assert loop_end.string_length == len("yonder_cue") + 1
    assert panel.changed

    # Loop markers are offered by name, but an id can't be used twice
    panel.changed.clear()
    trigger(names[1], MarkerId.LoopStart.name)
    assert loop_end.id == calc_hash("yonder_cue")
    assert not panel.changed
    assert "already exists" in logged_errors.pop().getMessage()

    trigger(names[1], MarkerId.LoopEnd.name)
    assert loop_end.id == MarkerId.LoopEnd


def test_segment_edit_loop_on_track(
    demo: Soundbank, dpg_ctx, gui_config, monkeypatch, tmp_path
):
    from yonder.enums import MarkerId
    from yonder.gui.dialogs.edit_markers_dialog import edit_markers_dialog
    from yonder.gui.widgets import DpgItem, add_marker_editor, marker_editor
    from helpers import write_test_wav
    from dpg_helpers import new_windows

    wav = tmp_path / "track.wav"
    write_test_wav(wav, 2.0)
    monkeypatch.setattr(marker_editor, "get_sound_path", lambda *args: wav)

    seg = demo[2012]
    panel = NodePanel(demo, seg)
    editor = find_instance(f"{panel.tag}/musicsegment/markers", add_marker_editor)
    assert editor.get_selected_track() is demo[2013]

    before = set(dpg.get_windows())
    click(editor.tag, "Edit on Track")
    dlg = next(
        inst
        for w in new_windows(before)
        if isinstance(inst := DpgItem.get_instance(w), edit_markers_dialog)
    )
    dlg._viz.set_loop_points((250.0, 1750.0))
    click(dlg.tag, "Apply")

    assert seg.get_marker_pos(MarkerId.LoopStart) == pytest.approx(250.0)
    assert seg.get_marker_pos(MarkerId.LoopEnd) == pytest.approx(1750.0)
    # The rows show the new positions
    floats = find_items(marker_table(panel), type="mvInputFloat")
    assert [dpg.get_value(f) for f in floats] == pytest.approx([250.0, 1750.0])
    assert panel.changed


def find_instance(root, cls):
    from yonder.gui.widgets import DpgItem

    for item in [root, *find_items(root)]:
        inst = DpgItem.get_instance(item)
        if isinstance(inst, cls):
            return inst

    raise AssertionError(f"No {cls.__name__} below {root}")


def test_attenuation_curve_edits_survive(demo: Soundbank, attenuation, dpg_ctx):
    from copy import deepcopy
    from yonder.gui.widgets.editable_table import add_curves_table
    from yonder.gui.widgets.interpolation_curve import add_interpolation_curve

    from yonder.gui.widgets.editable_table import add_widget_table

    panel = NodePanel(demo, attenuation)
    # The curves table shares its tag with the table it wraps
    table = find_instance(f"{panel.tag}/attenuation/curves_to_use", add_widget_table)
    curves = table._on_add.__self__
    assert isinstance(curves, add_curves_table)
    editor = find_instance(
        f"{panel.tag}/attenuation/curves_to_use", add_interpolation_curve
    )

    # What the curve editor reports after moving a point
    edited = deepcopy(editor._curve)
    edited.points[0].to = -42.0
    curves._on_curve_changed(None, edited, 0)
    assert attenuation.curves[0].points[0].to == -42.0

    count = len(attenuation.curves)
    click(f"{panel.tag}/attenuation/curves_to_use", "+ Add Curve")
    assert len(attenuation.curves) == count + 1
    # The earlier edit is kept
    assert attenuation.curves[0].points[0].to == -42.0


def test_track_clip_curves_pick_their_clip(demo: Soundbank, dpg_ctx):
    from copy import deepcopy
    from yonder.enums import ClipAutomationType
    from yonder.gui.widgets import DpgItem
    from yonder.gui.widgets.editable_table import add_curves_table
    from yonder.types.base_types import RTPCGraphPoint, TrackSrcInfo

    track = demo[2013]
    track.playlist.append(TrackSrcInfo(source_id=0))
    for clip_index in (1, 0):
        track.add_clip_automation(
            ClipAutomationType.FadeIn, [RTPCGraphPoint(0.0, 0.0)], clip_index
        )
    panel = NodePanel(demo, track)

    # The curves table shares its tag with the table it wraps
    tables = [DpgItem.get_instance(item) for item in find_items(panel.tag)]
    curves = next(
        t._on_add.__self__
        for t in tables
        if isinstance(
            getattr(getattr(t, "_on_add", None), "__self__", None), add_curves_table
        )
    )
    assert [c.target for c in curves.curves] == [1, 0]
    assert curves._curve_targets[1] == "#1 (event)"

    # Picking a clip survives later edits of the curve
    curves._on_curve_target_changed(None, curves._curve_targets[1], 1)
    edited = deepcopy(curves.curves[1])
    edited.target = 0
    edited.points[0].to = 0.5
    curves._on_curve_changed(None, edited, 1)
    assert [c.clip_index for c in track.clip_items] == [1, 1]
    assert track.clip_items[1].graph_points[0].to == 0.5

    # Removing a curve leaves the clips of the others alone
    curves.remove(0, fire_callbacks=True)
    assert [c.clip_index for c in track.clip_items] == [1]
