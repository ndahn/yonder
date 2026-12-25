from __future__ import annotations
from pathlib import Path

import pytest

from yonder.enums import (
    ActionType,
    AttenuationProperty,
    ClipAutomationType,
    CurveInterpolation,
    CurveScaling,
    GroupType,
    PlaybackMode,
    PropID,
    RandomMode,
    RandomSequenceMode,
    SourceType,
    SyncType,
)
from yonder.types import (
    Soundbank,
    Action,
    Attenuation,
    Event,
    LayerContainer,
    MusicRandomSequenceContainer,
    MusicSegment,
    MusicSwitchContainer,
    MusicTrack,
    PlaylistTreeItem,
    RandomSequenceContainer,
    Sound,
    State,
    SwitchContainer,
    STIDSection,
)
from yonder.types.base_types import (
    Children,
    ConeParams,
    ConversionTable,
    MusicFade,
    MusicTransitionRule,
    MusicTransNodeParams,
    RTPCGraphPoint,
    TrackSrcInfo,
)
from yonder.types.serialization import verify_values
from yonder.audio.audiomath import eval_curve
from yonder.hash import calc_hash


def _linear(*coords: tuple[float, float]) -> list[RTPCGraphPoint]:
    return [RTPCGraphPoint(x, y, CurveInterpolation.Linear) for x, y in coords]


# === Children ==========================================================


def test_children_stay_sorted_and_unique():
    children = Children()
    for c in (3, 1, 2, 1):
        children.add(c)

    assert children.items == [1, 2, 3]
    assert 2 in children
    assert len(children) == 3


def test_children_remove():
    children = Children(items=[1, 2])
    children.remove(1)
    children.remove(5)  # missing_ok by default
    assert children.items == [2]

    with pytest.raises(ValueError):
        children.remove(5, missing_ok=False)


def test_children_reject_nodes():
    with pytest.raises(ValueError):
        Children().add(Sound.new(1))


# === Events and actions ================================================


def test_event_attach_detach():
    event = Event.new(1)
    action = Action.new_play(2, 3)

    event.attach(action)
    event.attach(5)
    event.attach(action)
    assert event.actions == [2, 5]

    event.detach(action)
    assert event.actions == [5]


def test_event_rejects_non_actions():
    with pytest.raises(ValueError):
        Event.new(1).attach(Sound.new(2))


def test_event_wwise_name_and_soundtype():
    event = Event.new("Play_c123456789")
    assert event.get_wwise_name() == "c123456789"
    assert event.get_soundtype().value == "c"


def test_action_attach_rules():
    play = Action.new_play(1, 0)
    play.attach(Sound.new(2))
    assert play.external_id == 2

    with pytest.raises(ValueError):
        play.attach(Event.new(3))

    with pytest.raises(ValueError):
        play.attach(Action.new_play(4, 0))

    play_event = Action.new_play_event(5, 0)
    play_event.attach(Event.new(3))
    assert play_event.external_id == 3


def test_action_detach():
    play = Action.new_play(1, 2)
    play.detach(3)
    assert play.external_id == 2
    play.detach(2)
    assert play.external_id == 0


# === Containers ========================================================


def test_rsc_new_and_attach():
    rsc = RandomSequenceContainer.new(1, [10, 11])
    snd = Sound.new(12)
    rsc.attach(snd)

    assert snd.parent == rsc.id
    assert rsc.children.items == [10, 11, 12]
    assert [p.play_id for p in rsc.playlist] == [10, 11, 12]


def test_rsc_new_single_node():
    rsc = RandomSequenceContainer.new(1, 10)
    assert rsc.children.items == [10]


def test_rsc_detach_removes_playlist_items():
    rsc = RandomSequenceContainer.new(1, [10, 11])
    rsc.detach(10)

    assert rsc.children.items == [11]
    assert [p.play_id for p in rsc.playlist] == [11]


def test_rsc_pick_next_child():
    rsc = RandomSequenceContainer.new(1, [10, 11])
    idx, item = rsc.pick_next_child()
    assert rsc.playlist[idx] is item


def test_rsc_sequence_picks_in_order():
    rsc = RandomSequenceContainer.new(
        1, [10, 11, 12], playback_mode=PlaybackMode.Sequence
    )
    picks = [rsc.pick_next_child()[0] for _ in range(5)]
    assert picks == [0, 1, 2, 0, 1]


def test_rsc_random_avoids_repeats():
    rsc = RandomSequenceContainer.new(1, [10, 11, 12], avoid_repeat_count=2)
    picks = [rsc.pick_next_child()[0] for _ in range(30)]
    # Each pick differs from the two before it
    for i in range(2, len(picks)):
        assert picks[i] not in picks[i - 2 : i]


def test_rsc_shuffle_picks_everything_once():
    rsc = RandomSequenceContainer.new(
        1, [10, 11, 12, 13], random_mode=RandomMode.Shuffle
    )
    picks = [rsc.pick_next_child()[0] for _ in range(12)]
    for i in range(0, 12, 4):
        assert sorted(picks[i : i + 4]) == [0, 1, 2, 3]


def test_rsc_continuous_flag():
    rsc = RandomSequenceContainer.new(1)
    # Vanilla containers are step containers
    assert rsc.flags == 18
    assert not rsc.continuous

    rsc.continuous = True
    assert rsc.flags == 26
    rsc.continuous = False
    assert rsc.flags == 18


def test_switch_container_new():
    snd = Sound.new(10)
    sc = SwitchContainer.new(
        1, "yonder_test_group", {"state_a": snd, "state_b": [11, 12]}, "state_a"
    )

    assert sc.group_id == calc_hash("yonder_test_group")
    assert sc.default_switch == calc_hash("state_a")
    assert sc.get_nodes_for_switch("state_a") == [10]
    assert sc.get_nodes_for_switch("state_b") == [11, 12]
    assert sc.get_nodes_for_switch("state_c") == []


def test_switch_container_new_children():
    sc = SwitchContainer.new(1, "group", {"state_a": 10, "state_b": [11, 12]})
    assert sc.children.items == [10, 11, 12]
    # One entry per child like in vanilla banks
    assert sorted(p.node_id for p in sc.switch_params) == [10, 11, 12]
    verify_values(sc, True)


def test_switch_container_new_without_states():
    sc = SwitchContainer.new(1, "group", {})
    sc.attach(10)

    assert sc.get_nodes_for_switch(0) == [10]
    assert [p.node_id for p in sc.switch_params] == [10]
    verify_values(sc, True)


def test_switch_container_set_switch_nodes():
    sc = SwitchContainer.new(1, "group", {"state_a": [10, 11]})
    snd = Sound.new(12)
    sc.set_switch_nodes("state_a", [11, snd])
    sc.set_switch_nodes("state_b", [10])

    assert sc.get_nodes_for_switch("state_a") == [11, 12]
    assert sc.get_nodes_for_switch("state_b") == [10]
    # New nodes become children
    assert snd.parent == 1
    assert sc.children.items == [10, 11, 12]
    assert sorted(p.node_id for p in sc.switch_params) == [10, 11, 12]
    verify_values(sc, True)


def test_switch_container_new_with_node_types():
    sc = SwitchContainer.new(1, "group", {"state_a": Sound.new(10)})
    verify_values(sc, True)


def test_switch_container_new_xfade():
    sc = SwitchContainer.new(
        1, "group", {"state_a": 10, "state_b": 11}, xfade=(0.5, 1.0)
    )
    assert [p.fade_out_time for p in sc.switch_params] == [500, 500]
    assert [p.fade_in_time for p in sc.switch_params] == [1000, 1000]


def test_switch_container_new_int_xfade():
    sc = SwitchContainer.new(1, "group", {"state_a": 10}, xfade=1)
    assert sc.switch_params[0].fade_in_time == 1000


def test_switch_container_new_default_xfade():
    # Vanilla banks don't use fades
    sc = SwitchContainer.new(1, "group", {"state_a": 10})
    assert sc.switch_params[0].fade_in_time == sc.switch_params[0].fade_out_time == 0


def test_switch_container_attach_detach():
    sc = SwitchContainer.new(1, "group", {"state_a": 10}, "state_a")
    snd = Sound.new(11)

    sc.attach(snd, "state_b")
    sc.attach(12)  # default switch
    assert snd.parent == sc.id
    assert sc.get_nodes_for_switch("state_b") == [11]
    assert sc.get_nodes_for_switch("state_a") == [10, 12]
    assert 11 in sc.children

    assert sorted(p.node_id for p in sc.switch_params) == [10, 11, 12]

    sc.detach(11)
    assert sc.get_nodes_for_switch("state_b") == []
    assert 11 not in sc.children
    assert all(p.node_id != 11 for p in sc.switch_params)


def test_layer_container_layers():
    lc = LayerContainer.new(1, [[10, 11], [12]])

    assert lc.children.items == [10, 11, 12]
    assert [layer.layer_id for layer in lc.layers] == [1, 2]
    assert lc.get_layers_for(12) == [lc.get_layer(2)]

    with pytest.raises(ValueError):
        lc.add_layer(1, [13])

    with pytest.raises(ValueError):
        lc.get_layers_for(99)


def test_layer_container_assign_layer():
    lc = LayerContainer.new(1, [[10]])
    lc.attach(11)

    lc.assign_layer(11, 1, curve=_linear((0, 0), (100, 1)))
    assoc = lc.get_layer(1).associated_children[-1]
    assert assoc.associated_child_id == 11
    assert len(assoc.graph_points) == 2

    lc.assign_layer(11, 2, exclusive=True)
    assert lc.get_layers_for(11) == [lc.get_layer(2)]


def test_layer_container_detach():
    lc = LayerContainer.new(1, [[10, 11]])
    lc.detach(10)

    assert lc.children.items == [11]
    assert [a.associated_child_id for a in lc.get_layer(1).associated_children] == [11]


def test_layer_container_rejects_layer_zero():
    lc = LayerContainer.new(1)
    lc.add_layer(0, [10])
    with pytest.raises(ValueError):
        lc.validate()


# === Sounds and music ==================================================


def test_sound_set_source():
    snd = Sound.new(1, props={PropID.Volume: -6.0}, parent=2)
    snd.set_source(12345, 1000, SourceType.Streaming)

    assert snd.source_id == 12345
    assert snd.source_type == SourceType.Streaming
    assert snd.bank_source_data.media_information.in_memory_media_size == 1000
    assert snd.parent == 2
    verify_values(snd, True)


def test_sound_rejects_non_numeric_wem(tmp_path: Path):
    with pytest.raises(ValueError):
        Sound.new(1).set_source_from_wem(tmp_path / "abc.wem")


@pytest.fixture
def fake_wem_metadata(monkeypatch):
    """Skip reading real wem files, they need valid headers."""
    import yonder.types.music_track as mt

    monkeypatch.setattr(
        mt, "get_wem_metadata", lambda wem: {"filesize": 1000, "duration": 10.0}
    )


def test_music_track_add_source():
    mt = MusicTrack.new(1)
    mt.add_source(12345, 1000, 10000.0, begin_trim=500.0, end_trim=1000.0)

    assert mt.source_ids == [12345]
    assert mt.get_trims() == (500.0, -1000.0)
    assert mt.playlist[0].play_at == -500.0
    verify_values(mt, True)


def test_music_track_set_trims():
    mt = MusicTrack.new(1)
    mt.add_source(12345, 1000, 10000.0)
    mt.set_trims(100.0, -200.0)
    assert mt.get_trims() == (100.0, -200.0)

    with pytest.raises(ValueError):
        mt.set_trims(-1.0, 0.0)

    with pytest.raises(ValueError):
        mt.set_trims(0.0, 1.0)


def test_music_track_clip_automation():
    mt = MusicTrack.new(1)
    mt.add_source(12345, 1000, 10000.0, begin_trim=500.0, end_trim=1000.0)
    points = [RTPCGraphPoint(0.0, 0.0), RTPCGraphPoint(1.0, 1.0)]

    # Automations refer to playlist entries, several can share one
    fade = mt.add_clip_automation(ClipAutomationType.FadeIn, points)
    vol = mt.add_clip_automation(ClipAutomationType.Volume, points)
    assert fade.clip_index == vol.clip_index == 0
    verify_values(mt, True)


def test_music_track_duration():
    mt = MusicTrack.new(1)
    mt.add_source(12345, 1000, 10000.0, begin_trim=500.0, end_trim=1000.0)
    # The trimmed clip starts at 0
    assert mt.duration == 8500.0

    # Clips without a source only post an event
    mt.playlist.append(TrackSrcInfo(source_id=0, play_at=20000.0))
    assert mt.duration == 8500.0


def test_music_track_new_with_trims(fake_wem_metadata, tmp_path: Path):
    mt = MusicTrack.new(1, tmp_path / "12345.wem", begin_trim=500.0, end_trim=1000.0)

    assert mt.playlist[0].event_id == 0
    assert mt.get_trims() == (500.0, -1000.0)


def test_music_track_new_with_wem(fake_wem_metadata, tmp_path: Path):
    mt = MusicTrack.new(1, tmp_path / "12345.wem")

    assert mt.source_ids == [12345]
    assert mt.playlist[0].source_duration == 10000.0
    verify_values(mt, True)


def test_music_segment_markers():
    seg = MusicSegment.new(1, tracks=10)
    assert seg.children.items == [10]

    seg.set_marker("yonder_test_marker", 1000.0)
    seg.set_marker(5, 2000.0)
    assert seg.get_marker_pos("yonder_test_marker") == 1000.0
    assert seg.markers[0].string == "yonder_test_marker"

    seg.set_marker(5, 3000.0)
    assert seg.get_marker_pos(5) == 3000.0

    with pytest.raises(ValueError):
        seg.set_marker(5, 0.0, update=False)

    seg.remove_marker(5)
    assert seg.get_marker_pos(5, -1.0) == -1.0

    with pytest.raises(ValueError):
        seg.remove_marker(5, missing_ok=False)


def test_music_segment_set_markers():
    seg = MusicSegment.new(1)
    seg.set_markers({1: 0.0, 2: 1000.0})
    assert [(m.id, m.position) for m in seg.markers] == [(1, 0.0), (2, 1000.0)]

    # Moving named markers keeps their names
    cue = seg.set_marker("yonder_cue", 500.0)
    seg.set_markers({1: 0.0, cue.id: 700.0})
    assert seg.markers[1].string == "yonder_cue"
    assert seg.markers[1].string_length == len("yonder_cue") + 1
    assert seg.get_marker_pos("yonder_cue") == 700.0


def test_music_segment_new_with_markers():
    seg = MusicSegment.new(1, tracks=[12, 11], markers={1: 0.0, 2: 1000.0})
    assert seg.get_marker_pos(2) == 1000.0
    assert seg.children.items == [11, 12]


def test_music_segment_attach():
    seg = MusicSegment.new(1)
    mt = MusicTrack.new(2)
    seg.attach(mt)
    assert mt.parent == seg.id
    assert seg.children.items == [2]

    seg.detach(mt)
    assert seg.children.items == []


def _playlist_tree() -> PlaylistTreeItem:
    root = PlaylistTreeItem.new(RandomSequenceMode.ContinuousSequence)
    group = PlaylistTreeItem.new(RandomSequenceMode.Inherit, root)
    root.children.append(group)

    for seg_id in (10, 11):
        leaf = PlaylistTreeItem.new(RandomSequenceMode.Inherit, group)
        leaf.item.segment_id = seg_id
        group.children.append(leaf)

    leaf = PlaylistTreeItem.new(RandomSequenceMode.StepRandom, root)
    leaf.item.segment_id = 12
    root.children.append(leaf)
    return root


def test_mrsc_playlist_tree_roundtrip():
    tree = _playlist_tree()
    mrsc = MusicRandomSequenceContainer.new(1, tree)

    assert [p.child_count for p in mrsc.playlist_items] == [2, 2, 0, 0, 0]
    assert sorted(mrsc.children.items) == [10, 11, 12]

    other = mrsc.get_playlist_tree()
    assert [n.item.segment_id for n in other.leaves()] == [10, 11, 12]
    assert other.to_wwise_playlist() == mrsc.playlist_items
    verify_values(mrsc, True)


def test_mrsc_playlist_tree_inherits_ers_type():
    tree = _playlist_tree()
    leaves = list(tree.leaves())

    assert leaves[0].ers_type == RandomSequenceMode.ContinuousSequence
    assert leaves[2].ers_type == RandomSequenceMode.StepRandom


def test_mrsc_add_playlist_item():
    mrsc = MusicRandomSequenceContainer.new(1)
    root = mrsc.add_playlist_item(100, 0)
    leaf = mrsc.add_playlist_item(101, 10, loop_base=3, parent=root)

    assert root.ers_type_enum == RandomSequenceMode.ContinuousSequence
    assert root.use_weight == 1
    # 0 repeats forever
    assert root.loop_base == 0
    assert leaf.loop_base == 3
    assert [n.item.segment_id for n in mrsc.get_playlist_tree().leaves()] == [10]

    with pytest.raises(ValueError):
        MusicRandomSequenceContainer.new(2).add_playlist_item(100, 10, parent=5)


def test_mrsc_attach():
    mrsc = MusicRandomSequenceContainer.new(1)
    root = mrsc.add_playlist_item(100, 0)
    mrsc.add_playlist_item(101, 10, parent=root)
    segment = MusicSegment(11)

    mrsc.attach(segment)
    assert segment.parent == 1
    assert 11 in mrsc.children
    # Below the root like the others
    assert [n.item.segment_id for n in mrsc.get_playlist_tree().leaves()] == [10, 11]
    assert len({p.playlist_item_id for p in mrsc.playlist_items}) == 3


# === Music transitions =================================================


def test_get_transition_rule_specificity():
    params = MusicTransNodeParams()
    generic = params.transition_rules[0]
    from_a = params.add_transition_rule(1, -1)
    to_b = params.add_transition_rule(-1, 2)
    a_to_b = params.add_transition_rule(1, 2)

    assert params.get_transition_rule(1, 2) is a_to_b
    assert params.get_transition_rule(1, 3) is from_a
    assert params.get_transition_rule(3, 2) is to_b
    assert params.get_transition_rule(3, 3) is generic


def test_add_transition_rule():
    rule = MusicTransNodeParams().add_transition_rule(
        [1, 2],
        3,
        sync_type=SyncType.NextBar,
        source_transition_time=500,
        dest_play_pre_entry=True,
        transition_segment=4,
    )

    assert rule.source_ids == [1, 2]
    assert rule.destination_ids == [3]
    assert rule.source_transition_rule.sync_type == SyncType.NextBar
    assert rule.destination_transition_rule.play_pre_entry == 1
    assert rule.transition_object.segment_id == 4
    verify_values(rule, True)


def test_apply_src_fade():
    rule = MusicTransitionRule()
    rule.apply_src_fade(MusicFade(123, CurveInterpolation.Sine, 45))

    src = rule.source_transition_rule
    assert (src.transition_time, src.fade_curve, src.fade_offet) == (
        123,
        CurveInterpolation.Sine,
        45,
    )


def test_apply_dst_fade():
    rule = MusicTransitionRule()
    rule.apply_dst_fade(MusicFade(123, CurveInterpolation.Sine, 45))

    dst = rule.destination_transition_rule
    assert (dst.transition_time, dst.fade_curve, dst.fade_offet) == (
        123,
        CurveInterpolation.Sine,
        45,
    )
    assert rule.source_transition_rule.transition_time != 123


def test_music_switch_container():
    msc = MusicSwitchContainer.new(
        1,
        [
            ("yonder_test_group_a", GroupType.State),
            ("yonder_test_group_b", GroupType.Switch),
        ],
        [(["state_a", "*"], 10), (["state_b", "state_c"], 11)],
    )

    assert msc.tree_depth == 2
    assert msc.children.items == [10, 11]
    assert msc.select_child(["state_a", "anything"]).node_id == 10
    assert msc.select_child(["state_b", "state_c"]).node_id == 11
    msc.validate()
    verify_values(msc, True)


def test_music_switch_container_detach():
    msc = MusicSwitchContainer.new(1, [("group", GroupType.State)], [(["a"], 10)])
    msc.detach(10)

    assert msc.children.items == []
    assert msc.select_child(["a"]).node_id == 0


def test_music_switch_container_validate_depth():
    msc = MusicSwitchContainer.new(1, [("a", GroupType.State), ("b", GroupType.State)])
    msc.add_branch(["x", "y"], 10)
    msc.tree.children[0].children.clear()

    with pytest.raises(ValueError):
        msc.validate()


# === States ============================================================


def test_state_params():
    state = State.new(1, {PropID.LPF: -10.0, "HPF": 5.0})

    assert state.get_param(PropID.LPF) == -10.0
    assert state.get_param(PropID.Volume) is None
    assert state.get_param(PropID.Volume, 0.0) == 0.0
    assert state.has_param_for(PropID.HPF)
    assert state.get_params() == {PropID.LPF: -10.0, PropID.HPF: 5.0}
    verify_values(state, True)

    state.set_param(PropID.LPF, -20.0)
    assert state.get_param(PropID.LPF) == -20.0
    assert state.remove_param(PropID.LPF) == -20.0
    assert state.remove_param(PropID.LPF) is None
    assert not state.has_param_for(PropID.LPF)

    state.clear_params()
    assert state.parameters == state.values == []


def test_state_unknown_params():
    state = State(1, parameters=[0, 99], values=[1.0, 2.0])
    assert state.get_params() == {PropID.Volume: 1.0, 99: 2.0}


def test_state_validate():
    state = State.new(1)
    state.parameters.append(1)
    with pytest.raises(ValueError):
        state.validate()


# === Attenuation =======================================================


def test_attenuation_cone_factor():
    att = Attenuation(1, is_cone_enabled=1, cone_params=ConeParams(90.0, 180.0))

    assert att.get_cone_attenuation_factor(0.0) == 0.0
    assert att.get_cone_attenuation_factor(45.0) == 0.0
    assert att.get_cone_attenuation_factor(67.5) == pytest.approx(0.5)
    assert att.get_cone_attenuation_factor(-67.5) == pytest.approx(0.5)
    assert att.get_cone_attenuation_factor(180.0) == 1.0
    assert att.get_cone_attenuation_factor(360.0) == 0.0


def test_attenuation_curves():
    curve = ConversionTable(CurveScaling.None_, 2, _linear((0, 0), (100, -50)))
    att = Attenuation.new(1, curves_to_use=[0, -1, -1, -1, -1, -1, -1], curves=[curve])

    assert att.get_curve(AttenuationProperty.Volume) is curve
    assert att.get_curve(AttenuationProperty.LPF) is None
    assert att.get_attenuated_value(AttenuationProperty.Volume, 50.0) == pytest.approx(
        -25.0
    )
    assert att.get_attenuated_value(AttenuationProperty.LPF, 50.0) == 0.0


def test_attenuation_validate():
    with pytest.raises(ValueError):
        Attenuation.new(1, curves_to_use=[0])

    att = Attenuation.new(1)
    att.curves_to_use = [0]
    with pytest.raises(ValueError):
        att.validate()


def test_eval_curve_two_points():
    points = _linear((0, 0), (10, 10))
    assert eval_curve(points, -5) == 0
    assert eval_curve(points, 5) == pytest.approx(5)
    assert eval_curve(points, 15) == 10


def test_eval_curve_multiple_points():
    points = _linear((0, 0), (10, 10), (20, 0), (30, -10))
    assert eval_curve(points, 5) == pytest.approx(5)
    assert eval_curve(points, 10) == pytest.approx(10)
    assert eval_curve(points, 15) == pytest.approx(5)
    assert eval_curve(points, 25) == pytest.approx(-5)


def test_eval_curve_step():
    # Two points at the same position form a vertical step
    points = _linear((0, 0), (10, 0), (10, 5), (20, 5))
    assert eval_curve(points, 5) == pytest.approx(0)
    assert eval_curve(points, 15) == pytest.approx(5)


def test_eval_curve_respects_interpolation():
    points = [
        RTPCGraphPoint(0, 0, CurveInterpolation.Linear),
        RTPCGraphPoint(10, 10, CurveInterpolation.Constant),
        RTPCGraphPoint(20, 0, CurveInterpolation.Linear),
    ]
    # The second segment uses the constant curve of its starting point
    assert eval_curve(points, 15) == pytest.approx(10)


# === Sections ==========================================================


def test_stid_section():
    stid = STIDSection()
    stid.add_bank("yonder_test_bank")
    stid.add_bank("yonder_test_bank")
    assert len(stid.entries) == 1
    assert stid.entries[0].bnk_id == calc_hash("yonder_test_bank")

    stid.remove_bnk("yonder_test_bank")
    assert stid.entries == []


def test_event_has_action_type(empty_bank: Soundbank):
    play = Action.new_play(1, 2)
    evt = Event.new("Play_yonder_test_event", [play.id])
    empty_bank.add_nodes(play, evt)

    assert evt.has_action_type(empty_bank, ActionType.Play)
    assert evt.has_action_type(empty_bank, "StopE", ActionType.Play)
    assert not evt.has_action_type(empty_bank, ActionType.StopE)
