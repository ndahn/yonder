from __future__ import annotations

import pytest

from yonder.enums import GroupType, PropID
from yonder.hash import calc_hash
from yonder.types import (
    ActorMixer,
    Bus,
    DialogueEvent,
    MusicSwitchContainer,
    Sound,
    Soundbank,
    State,
)
from yonder.types.base_types import RTPC, DecisionTreeNode, RTPCGraphPoint
from yonder.enums import CurveInterpolation
from yonder.types.serialization import verify_values


# === Properties ========================================================


def test_property_get_set_remove():
    snd = Sound.new(1)
    assert snd.get_property(PropID.Volume) is None
    assert snd.get_property(PropID.Volume, 0.0) == 0.0

    snd.set_property(PropID.Volume, -6.0)
    snd.set_property(PropID.Volume, -3.0)
    assert snd.get_property(PropID.Volume) == -3.0
    assert len(snd.properties) == 1

    assert snd.remove_property(PropID.Volume)
    assert not snd.remove_property(PropID.Volume)

    snd.set_property(PropID.Pitch, 100.0)
    snd.clear_properties()
    assert snd.properties == []


def test_property_ranges():
    snd = Sound.new(1)
    assert snd.can_randomize_properties()
    assert snd.get_property_range(PropID.Pitch) == (0, 0)

    snd.set_property_range(PropID.Pitch, -100.0, 100.0)
    assert snd.get_property_range(PropID.Pitch) == (-100.0, 100.0)

    snd.set_property_range(PropID.Pitch, None, 50.0)
    assert snd.get_property_range(PropID.Pitch) == (0.0, 50.0)

    snd.set_property_range(PropID.Pitch)
    assert snd.property_ranges == []


def test_property_randomization():
    snd = Sound.new(1, props={PropID.Pitch: 0.0})
    snd.set_property_range(PropID.Pitch, -100.0, 100.0)

    for _ in range(50):
        assert (
            -100.0 <= snd.get_property(PropID.Pitch, apply_randomization=True) <= 100.0
        )


def test_bus_cannot_randomize():
    bus = Bus.new(1)
    assert not bus.can_randomize_properties()
    assert bus.get_property_range(PropID.Volume) == (0, 0)

    with pytest.raises(RuntimeError):
        bus.set_property_range(PropID.Volume, -1.0, 1.0)


# === RTPCs =============================================================


def test_rtpc_y_value():
    snd = Sound.new(1)
    points = [
        RTPCGraphPoint(0.0, 0.0, CurveInterpolation.Linear),
        RTPCGraphPoint(100.0, -10.0, CurveInterpolation.Linear),
    ]
    snd.rtpcs.append(RTPC(id=5, param_id=0, graph_point_count=2, graph_points=points))

    assert snd.get_rtpc_y_value(0, 50.0) == pytest.approx(-5.0)
    assert snd.get_rtpc_y_value(1, 50.0, default=1.0) == 1.0
    assert snd.get_rtpc_y_values({0: 100.0}) == {0: pytest.approx(-10.0)}


# === Decision trees ====================================================


@pytest.fixture
def msc() -> MusicSwitchContainer:
    return MusicSwitchContainer.new(
        1,
        [("group_a", GroupType.State), ("group_b", GroupType.State)],
        [
            (["a1", "b1"], 10),
            (["a1", "*"], 11),
            (["a2", "b2"], 12),
            (["*", "*"], 13),
        ],
    )


def test_tree_branches(msc: MusicSwitchContainer):
    assert msc.does_branch_exist(["a1", "b1"])
    assert msc.does_branch_exist(["a1", "*"])
    assert msc.does_branch_exist(["*", "*"])
    assert not msc.does_branch_exist(["a2", "*"])
    assert not msc.does_branch_exist(["a1"])
    assert msc.children.items == [10, 11, 12, 13]


def test_tree_new_with_fallback_branch():
    msc = MusicSwitchContainer.new(
        1, [("group_a", GroupType.State)], [(["a1"], 10), (["*"], 11)]
    )
    assert msc.select_child(["a1"]).node_id == 10
    assert msc.select_child(["a2"]).node_id == 11
    assert msc.get_flat_tree(string_keys=False) == {(calc_hash("a1"),): 10, (0,): 11}


def test_tree_new_without_branches():
    msc = MusicSwitchContainer.new(1, [("group_a", GroupType.State)])
    assert msc.tree.children == []
    assert msc.get_flat_tree() == {}


def test_tree_select_child_by_hash(msc: MusicSwitchContainer):
    assert msc.select_child([f"#{calc_hash('a1')}", "b1"]).node_id == 10


def test_tree_add_existing_branch(msc: MusicSwitchContainer):
    with pytest.raises(ValueError):
        msc.add_branch(["a1", "b1"], 13)

    with pytest.raises(ValueError):
        msc.add_branch(["a1"], 13)


def test_tree_select_child(msc: MusicSwitchContainer):
    assert msc.select_child(["a1", "b1"]).node_id == 10
    assert msc.select_child(["a1", "b2"]).node_id == 11
    assert msc.select_child(["a2", "b2"]).node_id == 12
    assert msc.select_child(["a3", "b1"]).node_id == 13

    with pytest.raises(ValueError):
        msc.select_child(["a1"])


def test_tree_select_child_without_wildcard(msc: MusicSwitchContainer):
    # a2 has no wildcard child
    with pytest.raises(ValueError):
        msc.select_child(["a2", "b1"])


def test_tree_flat(msc: MusicSwitchContainer):
    a1, b1, a2, b2 = (calc_hash(x) for x in ("a1", "b1", "a2", "b2"))
    assert msc.get_flat_tree(string_keys=False) == {
        (0, 0): 13,
        (a1, b1): 10,
        (a1, 0): 11,
        (a2, b2): 12,
    }

    flat = msc.get_flat_tree()
    assert flat[("*", "*")] == 13
    assert len(flat) == 4


def test_tree_size_and_depth(msc: MusicSwitchContainer):
    # root, (*, a1, a2), (* under *), (b1, * under a1), (b2 under a2)
    assert msc.get_tree_size() == 8
    assert len(msc.get_tree_nodes_at_depth(2)) == 4


def test_tree_size_is_saved(msc: MusicSwitchContainer):
    # Stale after editing the tree, rewwise may write it as it is
    msc.tree_size = 0
    data = msc.to_dict()
    assert data["body"]["MusicSwitchContainer"]["tree_size"] == 8 * 12

    msc.add_branch(["a2", "b3"], 14)
    assert msc.to_dict()["body"]["MusicSwitchContainer"]["tree_size"] == 9 * 12


def test_dialogue_event_tree_size_is_saved():
    evt = DialogueEvent.new(1, None)
    evt.insert_argument(0, "group_a")
    evt.add_branch(["a1"], 10)
    assert evt.to_dict()["body"]["DialogueEvent"]["tree_size"] == 2 * 12


def test_tree_used_state_values(msc: MusicSwitchContainer):
    used = msc.get_used_state_values()
    assert sorted(used[calc_hash("group_a")]) == sorted(
        [0, calc_hash("a1"), calc_hash("a2")]
    )


def test_tree_insert_argument_keeps_branches(msc: MusicSwitchContainer):
    msc.insert_argument(0, "group_c")

    assert msc.tree_depth == 3
    assert msc.get_argument_pos("group_c") == 0
    assert msc.select_child(["anything", "a1", "b1"]).node_id == 10

    msc.insert_argument(-1, "group_d", GroupType.Switch)
    assert msc.get_argument_pos("group_d") == 3
    assert msc.group_types[-1] == GroupType.Switch
    assert msc.select_child(["x", "a1", "b1", "y"]).node_id == 10
    msc.validate()


def test_tree_insert_existing_argument(msc: MusicSwitchContainer):
    with pytest.raises(ValueError):
        msc.insert_argument(0, "group_a")


def test_tree_remove_argument(msc: MusicSwitchContainer):
    msc.remove_argument("group_b", "*")

    assert msc.tree_depth == 1
    assert not msc.has_argument("group_b")
    assert msc.select_child(["a1"]).node_id == 11
    # a2 had no wildcard branch to keep
    assert not msc.does_branch_exist(["a2"])
    assert msc.select_child(["a2"]).node_id == 13
    msc.validate()

    with pytest.raises(ValueError):
        msc.remove_argument("group_b")


def test_tree_get_parent(msc: MusicSwitchContainer):
    a1 = next(c for c in msc.tree.children if c.key == calc_hash("a1"))
    assert msc.get_parent(a1.children[0]) is a1
    assert msc.get_parent(a1) is msc.tree

    detached = DecisionTreeNode(12345)
    with pytest.raises(KeyError):
        msc.get_parent(detached)
    assert msc.get_parent(detached, None) is None


def test_tree_remove_branch_by_hash(msc: MusicSwitchContainer):
    msc.remove_branch([calc_hash("a1"), calc_hash("b1")])
    assert not msc.does_branch_exist(["a1", "b1"])
    assert msc.does_branch_exist(["a1", "*"])


def test_tree_remove_branch_by_name(msc: MusicSwitchContainer):
    branch = msc.remove_branch(["a1", "b1"])
    assert branch.node_id == 10
    assert not msc.does_branch_exist(["a1", "b1"])
    assert msc.does_branch_exist(["a1", "*"])


def test_dialogue_event_tree_size():
    evt = DialogueEvent.new(1, None)
    assert evt.get_tree_size() == 1

    evt.insert_argument(0, "group_a")
    evt.add_branch(["a1"], 10)
    evt.add_branch(["a2"], 11)
    assert evt.get_tree_size() == 3


def test_dialogue_event_add_branch():
    evt = DialogueEvent.new(1, None)
    evt.insert_argument(0, "group_a")
    evt.add_branch(["a1"], 10)
    assert evt.select_child(["a1"]).node_id == 10
    verify_values(evt, True)


# === States ============================================================


@pytest.fixture
def amx(empty_bank: Soundbank) -> ActorMixer:
    return next(empty_bank.query(node_type=ActorMixer))


def test_get_state_creates_state(empty_bank: Soundbank, amx: ActorMixer):
    state = amx.get_state(empty_bank, "group", "value")

    assert isinstance(state, State)
    assert state in empty_bank
    chunk = amx.states.get_state_group("group")
    assert chunk.get_state_value("value").state_instance_id == state.id

    # Asking again returns the same state
    assert amx.get_state(empty_bank, "group", "value") is state


def test_get_state_unique_avoids_shared_states(empty_bank: Soundbank):
    amx_a, amx_b = list(empty_bank.query(node_type=ActorMixer))[:2]
    state = amx_a.get_state(empty_bank, "group", "value")

    # Share the state between both nodes
    amx_b.get_state(empty_bank, "group", "value")
    amx_b.states.get_state_group("group").states[0].state_instance_id = state.id
    empty_bank.regenerate_tree()

    assert amx_b.get_state(empty_bank, "group", "value", unique=False) is state
    assert amx_b.get_state(empty_bank, "group", "value", unique=True) is not state


def test_set_state_ctrl_adds_property_info(empty_bank: Soundbank, amx: ActorMixer):
    amx.set_state_ctrl(empty_bank, "group", "value", {PropID.LPF: (-10.0, False)})

    info = amx.states.get_property_info(PropID.LPF)
    assert info is not None
    assert info.in_db == 0
    assert amx.get_free_properties().count(PropID.LPF) == 0


def test_set_state_ctrl_uses_prop_ids(empty_bank: Soundbank, amx: ActorMixer):
    amx.set_state_ctrl(
        empty_bank,
        "group",
        "value",
        {PropID.Volume: (-6.0, True), PropID.LPF: (-10.0, False)},
    )
    state = amx.get_state(empty_bank, "group", "value")

    assert state.get_param(PropID.Volume) == -6.0
    assert state.get_param(PropID.LPF) == -10.0
    assert sorted(state.parameters) == [int(PropID.Volume), int(PropID.LPF)]
    # Must be written as numbers, not enum names
    assert sorted(state.to_dict()["body"]["State"]["parameters"]) == [0, 3]


def test_set_state_ctrl_registers_property_without_value(
    empty_bank: Soundbank, amx: ActorMixer
):
    state = amx.set_state_ctrl(
        empty_bank, "group", "value", {PropID.HPF: (None, False)}
    )

    assert amx.get_controlled_properties() == [PropID.HPF]
    assert not state.has_param_for(PropID.HPF)


def test_set_state_ctrl_update(empty_bank: Soundbank, amx: ActorMixer):
    amx.set_state_ctrl(empty_bank, "group", "value", {PropID.LPF: (-10.0, False)})
    state = amx.set_state_ctrl(
        empty_bank, "group", "value", {PropID.HPF: (5.0, False)}, update=True
    )
    assert state.get_params() == {PropID.LPF: -10.0, PropID.HPF: 5.0}

    state = amx.set_state_ctrl(empty_bank, "group", "value", {PropID.HPF: (5.0, False)})
    assert state.get_params() == {PropID.HPF: 5.0}


def test_get_states_affecting_property(empty_bank: Soundbank, amx: ActorMixer):
    amx.set_state_ctrl(empty_bank, "group", "v1", {PropID.LPF: (-10.0, False)})
    amx.set_state_ctrl(empty_bank, "group", "v2", {PropID.HPF: (5.0, False)})

    affecting = amx.get_states_affecting_property(empty_bank, PropID.LPF)
    assert [s.state_id for s in affecting[calc_hash("group")]] == [calc_hash("v1")]
    assert amx.get_states_affecting_property(empty_bank, PropID.Pitch) == {}


def test_remove_ctrl_property(empty_bank: Soundbank, amx: ActorMixer):
    lpf_only = amx.set_state_ctrl(
        empty_bank, "group", "v1", {PropID.LPF: (-10.0, False)}
    )
    both = amx.set_state_ctrl(
        empty_bank,
        "group",
        "v2",
        {PropID.LPF: (-10.0, False), PropID.HPF: (5.0, False)},
    )
    empty_bank.regenerate_tree()

    amx.remove_ctrl_property(empty_bank, PropID.LPF)

    assert amx.get_controlled_properties() == [PropID.HPF]
    assert both.get_params() == {PropID.HPF: 5.0}
    # States without values left are removed
    assert lpf_only not in empty_bank
    assert [s.state_id for s in amx.states.get_state_group("group").states] == [
        calc_hash("v2")
    ]


def test_remove_ctrl_state_single(empty_bank: Soundbank, amx: ActorMixer):
    state = amx.set_state_ctrl(empty_bank, "group", "v1", {PropID.LPF: (-10.0, False)})
    amx.set_state_ctrl(empty_bank, "group", "v2", {PropID.LPF: (-20.0, False)})
    empty_bank.regenerate_tree()

    amx.remove_ctrl_state(empty_bank, "group", "v1")

    chunk = amx.states.get_state_group("group")
    assert [s.state_id for s in chunk.states] == [calc_hash("v2")]
    assert state not in empty_bank


def test_remove_ctrl_state_all(empty_bank: Soundbank, amx: ActorMixer):
    for value in ("v1", "v2", "v3"):
        amx.set_state_ctrl(empty_bank, "group", value, {PropID.LPF: (-10.0, False)})
    empty_bank.regenerate_tree()

    amx.remove_ctrl_state(empty_bank, "group")
    assert amx.states.get_state_group("group").states == []
