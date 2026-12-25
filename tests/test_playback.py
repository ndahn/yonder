"""Playback of node structures through pyo, without an audio device.

Every sound is a sine of its own pitch, so a recording tells which of them are
playing. Most tests run on the paused server (see the `audio` fixture).
"""

from __future__ import annotations
from pathlib import Path

import numpy as np
import pytest

from yonder import util
from yonder.audio import PlayContext
from yonder.audio.hirc_player import HIRCPlayer
from yonder.audio.wavesignal import write_wav
from yonder.enums import (
    ClipAutomationType,
    GroupType,
    PlaybackMode,
    PropID,
    RandomSequenceMode,
)
from yonder.hash import calc_hash
from yonder.types import (
    Action,
    Event,
    HIRCNode,
    LayerContainer,
    MusicRandomSequenceContainer,
    MusicSegment,
    MusicSwitchContainer,
    MusicTrack,
    RandomSequenceContainer,
    Sound,
    Soundbank,
    SwitchContainer,
)
from yonder.types.base_types import RTPCGraphPoint, TrackSrcInfo

from helpers import build_demo_bank, rms, tone_level, write_test_wav


# Test wavs are sines at half amplitude
AMP = 0.5


class Recording:
    """What a node put out, read in seconds."""

    def __init__(self, audio, data):
        self.sr = audio.samplerate
        self.data = data

    def _span(self, start: float, end: float, channel: int = 0):
        return self.data[int(start * self.sr) : int(end * self.sr), channel]

    def level(self, start: float, end: float, freq: float, channel: int = 0) -> float:
        return tone_level(self._span(start, end, channel), self.sr, freq)

    def loudness(self, start: float, end: float) -> float:
        return rms(self._span(start, end))


@pytest.fixture
def bank(empty_bank: Soundbank, tmp_path: Path, monkeypatch) -> Soundbank:
    # Sounds are converted to wavs in the temp dir, which is checked first
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "cache")
    return empty_bank


def _write_source(bank: Soundbank, source_id: int, freq: float, duration: float):
    write_test_wav(util.get_temp_dir() / f"{source_id}.wav", duration, freq)


def make_sound(
    bank: Soundbank, nid: int, freq: float, duration: float = 1.0, **props
) -> Sound:
    snd = Sound.new(nid, props={PropID[k]: v for k, v in props.items()})
    snd.bank_source_data.source_id = nid + 100000
    _write_source(bank, nid + 100000, freq, duration)
    bank.add_nodes(snd)
    return snd


def make_segment(
    bank: Soundbank, nid: int, freq: float, duration: float = 1.0, **props
) -> MusicSegment:
    track = MusicTrack.new(nid + 1)
    track.add_source(nid + 100000, 1024, duration * 1000)
    _write_source(bank, nid + 100000, freq, duration)

    seg = MusicSegment.new(nid, props={PropID[k]: v for k, v in props.items()})
    seg.duration = duration * 1000
    seg.attach(track)
    bank.add_nodes(seg, track)
    return seg


def record(audio, node: HIRCNode, ctx: PlayContext, seconds: float) -> Recording:
    return Recording(audio, audio.record(node.pyo(ctx).output, seconds))


def release(audio, node: HIRCNode, ctx: PlayContext) -> None:
    node.release_pyo(ctx)
    # Lets the delayed release run
    audio.run(0.3)
    assert not node.is_pyo_initialized()


# === Sounds ==============================================================


def test_sound_plays_once(audio, bank):
    snd = make_sound(bank, 1000, 440)
    ctx = PlayContext(bank)

    snd.play(ctx)
    assert snd.is_playing()
    rec = record(audio, snd, ctx, 1.3)

    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(1.05, 1.3) == 0
    # Rewound for the next play
    assert not snd.is_playing()
    assert snd.pyo_state().output.pos == 0.0
    release(audio, snd, ctx)


def test_sound_properties(audio, bank):
    snd = make_sound(bank, 1000, 440, Volume=-6.0, Pitch=1200.0)
    ctx = PlayContext(bank)

    snd.play(ctx)
    rec = record(audio, snd, ctx, 0.6)

    # Half the amplitude, an octave higher and done after half the time
    assert rec.level(0.05, 0.45, 880) == pytest.approx(AMP / 2, rel=0.05)
    assert rec.loudness(0.52, 0.6) == 0
    release(audio, snd, ctx)


def test_sound_loops(audio, bank):
    # A loop count of 0 is infinite
    snd = make_sound(bank, 1000, 440, Loop=0)
    ctx = PlayContext(bank)

    snd.play(ctx)
    rec = record(audio, snd, ctx, 2.5)

    assert snd.is_playing()
    assert rec.level(2.1, 2.4, 440) == pytest.approx(AMP, rel=0.05)
    snd.stop(ctx)
    assert not snd.is_playing()
    release(audio, snd, ctx)


def test_sound_trims(audio, bank):
    # Trims are in ms, a quarter second off each end
    snd = make_sound(bank, 1000, 440, TrimInTime=250.0, TrimOutTime=250.0)
    ctx = PlayContext(bank)

    snd.play(ctx)
    assert snd.pyo_state().output.duration == pytest.approx(0.5)
    rec = record(audio, snd, ctx, 0.7)
    assert rec.level(0.05, 0.45, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.55, 0.7) == 0
    release(audio, snd, ctx)


def test_context_volume_adds_up(audio, bank):
    snd = make_sound(bank, 1000, 440, Volume=-3.0)
    ctx = PlayContext(bank, properties={PropID.Volume: -3.0})

    snd.play(ctx)
    rec = record(audio, snd, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP / 2, rel=0.05)
    release(audio, snd, ctx)


# === Containers ==========================================================


def test_random_container_plays_one_child(audio, bank):
    rsc = RandomSequenceContainer.new(1000)
    for nid, freq in ((1001, 440), (1002, 880)):
        rsc.attach(make_sound(bank, nid, freq, Loop=0))
    bank.add_nodes(rsc)
    ctx = PlayContext(bank)

    rsc.play(ctx, force_playlist_idx=1)
    rec = record(audio, rsc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 440) < 0.01

    # The next play crossfades over to the new pick
    rsc.stop(ctx)
    rsc.play(ctx, force_playlist_idx=0)
    rec = record(audio, rsc, ctx, 0.5)
    assert rec.level(0.2, 0.5, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.2, 0.5, 880) < 0.01
    release(audio, rsc, ctx)


def test_random_container_picks_random_child(audio, bank):
    rsc = RandomSequenceContainer.new(1000)
    for nid, freq in ((1001, 440), (1002, 880)):
        rsc.attach(make_sound(bank, nid, freq, Loop=0))
    bank.add_nodes(rsc)
    ctx = PlayContext(bank)

    rsc.play(ctx)
    rec = record(audio, rsc, ctx, 0.5)
    levels = sorted([rec.level(0.1, 0.5, 440), rec.level(0.1, 0.5, 880)])
    assert levels[0] < 0.01
    assert levels[1] == pytest.approx(AMP, rel=0.05)
    release(audio, rsc, ctx)


def test_switch_container_follows_switch(audio, bank):
    snd_a = make_sound(bank, 1001, 440, Loop=0)
    snd_b = make_sound(bank, 1002, 880, Loop=0)
    sc = SwitchContainer.new(
        1000, "test_switch", {"test_a": snd_a, "test_b": snd_b}, "test_a"
    )
    bank.add_nodes(sc)
    ctx = PlayContext(bank)

    # Nothing set, so the default plays
    sc.play(ctx)
    rec = record(audio, sc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)

    ctx.states[calc_hash("test_switch")] = calc_hash("test_b")
    sc.update_playback(ctx)
    rec = record(audio, sc, ctx, 0.5)
    assert rec.level(0.2, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.2, 0.5, 440) < 0.01

    # The previous sound is released once the crossfade is done
    assert not snd_a.is_pyo_initialized()
    release(audio, sc, ctx)


def test_switch_container_mixes_nodes_of_one_switch(audio, bank):
    snds = [make_sound(bank, 1001 + i, f, Loop=0) for i, f in enumerate((440, 880))]
    sc = SwitchContainer.new(1000, "test_switch", {"test_a": snds}, "test_a")
    bank.add_nodes(sc)
    ctx = PlayContext(bank)

    sc.play(ctx)
    rec = record(audio, sc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    release(audio, sc, ctx)


def test_layer_container_plays_all_children(audio, bank):
    lc = LayerContainer.new(1000)
    for nid, freq in ((1001, 440), (1002, 880)):
        lc.attach(make_sound(bank, nid, freq, Loop=0))
    bank.add_nodes(lc)
    ctx = PlayContext(bank)

    lc.play(ctx)
    rec = record(audio, lc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    release(audio, lc, ctx)


def test_layer_container_volume_counts_once(audio, bank):
    lc = LayerContainer.new(1000, props={PropID.Volume: -6.0206})
    lc.attach(make_sound(bank, 1001, 440, Loop=0))
    bank.add_nodes(lc)
    ctx = PlayContext(bank)

    lc.play(ctx)
    rec = record(audio, lc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP / 2, rel=0.05)

    lc.update_playback(ctx)
    rec = record(audio, lc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP / 2, rel=0.05)
    release(audio, lc, ctx)


def test_continuous_container_loops_its_playlist(audio, bank):
    rsc = RandomSequenceContainer.new(
        1000, playback_mode=PlaybackMode.Sequence, loop_count=2
    )
    rsc.continuous = True
    for nid, freq in ((1001, 440), (1002, 880)):
        rsc.attach(make_sound(bank, nid, freq, duration=0.5))
    bank.add_nodes(rsc)
    ctx = PlayContext(bank)
    ended = []

    rsc.play(ctx)
    rsc.register_end_trigger(ctx, lambda ctx: ended.append(True))
    rec = record(audio, rsc, ctx, 2.4)
    for start, freq in ((0.0, 440), (0.5, 880), (1.0, 440), (1.5, 880)):
        assert rec.level(start + 0.1, start + 0.4, freq) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(2.1, 2.4) < 1e-3
    assert ended == [True]
    release(audio, rsc, ctx)


def test_continuous_container_repeats_one_item(audio, bank):
    rsc = RandomSequenceContainer.new(1000, loop_count=3)
    rsc.continuous = True
    rsc.attach(make_sound(bank, 1001, 440, duration=0.5))
    bank.add_nodes(rsc)
    ctx = PlayContext(bank)

    rsc.play(ctx)
    rec = record(audio, rsc, ctx, 1.8)
    assert rec.level(1.1, 1.4, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(1.6, 1.8) < 1e-3
    release(audio, rsc, ctx)


def test_children_dont_inherit_loops(audio, bank):
    rsc = RandomSequenceContainer.new(1000, props={PropID.Loop: 0.0})
    rsc.attach(make_sound(bank, 1001, 440, duration=0.5))
    bank.add_nodes(rsc)
    ctx = PlayContext(bank)

    rsc.play(ctx)
    rec = record(audio, rsc, ctx, 1.0)
    assert rec.level(0.05, 0.45, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.6, 1.0) == 0
    release(audio, rsc, ctx)


def test_layer_container_crossfades_by_rtpc(audio, bank):
    snd_a = make_sound(bank, 1001, 440, Loop=0)
    snd_b = make_sound(bank, 1002, 880, Loop=0)
    rtpc = calc_hash("test_rtpc")
    lc = LayerContainer.new(1000)
    lc.add_layer(
        1,
        [snd_a, snd_b],
        rtpc_id=rtpc,
        curves={
            snd_a.id: [RTPCGraphPoint(0.0, 1.0), RTPCGraphPoint(100.0, 0.0)],
            snd_b.id: [RTPCGraphPoint(0.0, 0.0), RTPCGraphPoint(100.0, 1.0)],
        },
    )
    for snd in (snd_a, snd_b):
        lc.attach(snd)
    # A layer without curves doesn't change the volume of its children
    snd_c = make_sound(bank, 1003, 1320, Loop=0)
    lc.add_layer(2, [snd_c], rtpc_id=rtpc)
    lc.attach(snd_c)
    bank.add_nodes(lc)

    # The rtpc is not set yet and starts at 0
    ctx = PlayContext(bank)
    lc.play(ctx)
    rec = record(audio, lc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 880) < 0.01
    assert rec.level(0.1, 0.5, 1320) == pytest.approx(AMP, rel=0.05)

    ctx.rtpc_x[rtpc] = 75.0
    lc.update_playback(ctx)
    rec = record(audio, lc, ctx, 0.5)
    assert rec.level(0.2, 0.5, 440) == pytest.approx(AMP / 4, rel=0.05)
    assert rec.level(0.2, 0.5, 880) == pytest.approx(AMP * 3 / 4, rel=0.05)
    release(audio, lc, ctx)


def _make_stereo(source_id: int) -> None:
    """Replace a test wav with one that has 440 Hz on the left and 880 Hz on the right."""
    t = np.arange(48000) / 48000
    left, right = np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 880 * t)
    write_wav(
        util.get_temp_dir() / f"{source_id}.wav",
        AMP * np.stack([left, right], 1),
        48000,
    )


@pytest.mark.parametrize("container", ["rsc", "sc"])
def test_containers_keep_stereo(audio, bank, container):
    snd = make_sound(bank, 1001, 440, Loop=0)
    _make_stereo(snd.source_id)
    if container == "rsc":
        node = RandomSequenceContainer.new(1000)
        node.attach(snd)
    else:
        node = SwitchContainer.new(1000, "test_switch", {"test_a": snd}, "test_a")
    bank.add_nodes(node)
    ctx = PlayContext(bank)

    node.play(ctx)
    rec = record(audio, node, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440, channel=0) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 880, channel=1) == pytest.approx(AMP, rel=0.05)
    release(audio, node, ctx)


# === Music ===============================================================


def test_segment_stops_at_its_duration(audio, bank):
    seg = make_segment(bank, 1000, 440)
    seg.duration = 500.0
    ctx = PlayContext(bank)

    seg.play(ctx)
    rec = record(audio, seg, ctx, 1.0)
    assert rec.level(0.1, 0.45, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.55, 1.0) == 0
    assert not seg.is_playing()
    release(audio, seg, ctx)


def test_track_clip_automation(audio, bank):
    seg = make_segment(bank, 1000, 440, duration=1.0)
    track: MusicTrack = bank.get(1001)
    # Clips without a source post an event, playback skips them
    track.playlist.insert(0, TrackSrcInfo(source_id=0, play_at=300.0))
    track.add_clip_automation(
        ClipAutomationType.Volume, [RTPCGraphPoint(0.0, -6.0206)], clip_index=1
    )
    assert track.duration == pytest.approx(1000.0)
    ctx = PlayContext(bank)

    seg.play(ctx)
    rec = record(audio, seg, ctx, 1.2)
    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP / 2, rel=0.05)
    assert rec.loudness(1.05, 1.2) == 0
    release(audio, seg, ctx)


def test_track_without_sources_is_silent(audio, bank):
    seg = make_segment(bank, 1000, 440, duration=0.5)
    # Vanilla has tracks that only post events
    events = MusicTrack.new(2000)
    events.playlist.append(TrackSrcInfo(source_id=0, play_at=100.0))
    seg.attach(events)
    bank.add_nodes(events)
    ctx = PlayContext(bank)

    seg.play(ctx)
    rec = record(audio, seg, ctx, 0.7)
    assert rec.level(0.05, 0.45, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.55, 0.7) == 0
    release(audio, seg, ctx)

    finished = []
    player = HIRCPlayer(events, PlayContext(bank), lambda: finished.append(True))
    player.play()
    audio.run(0.1)
    assert finished == [True]
    audio.pause(False)
    player.close()


def test_segment_pause_and_replay(audio, bank):
    seg = make_segment(bank, 1000, 440)
    ctx = PlayContext(bank)

    seg.play(ctx)
    audio.run(0.4)
    seg.stop(ctx)
    audio.run(0.5)

    # Resumes where it was stopped
    seg.play(ctx)
    rec = record(audio, seg, ctx, 0.8)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.65, 0.8) == 0
    assert not seg.is_playing()

    # And from the start once it has ended
    seg.play(ctx)
    rec = record(audio, seg, ctx, 1.2)
    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(1.05, 1.2) == 0
    release(audio, seg, ctx)


def test_segment_loops(audio, bank):
    seg = make_segment(bank, 1000, 440, Loop=0)
    ctx = PlayContext(bank)

    seg.play(ctx)
    rec = record(audio, seg, ctx, 2.5)
    assert seg.is_playing()
    assert rec.level(1.1, 1.9, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(2.1, 2.4, 440) == pytest.approx(AMP, rel=0.05)
    release(audio, seg, ctx)


def test_segment_follows_context_changes(audio, bank):
    seg = make_segment(bank, 1000, 440, duration=0.5, Loop=0)
    ctx = PlayContext(bank)

    seg.play(ctx)
    audio.run(0.2)
    # The end trigger was registered while the segment was still looping
    seg.remove_property(PropID.Loop)
    seg.update_playback(ctx)
    rec = record(audio, seg, ctx, 0.8)
    assert rec.level(0.0, 0.25, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.loudness(0.4, 0.8) == 0
    assert not seg.is_playing()
    release(audio, seg, ctx)


def test_segment_without_duration(audio, bank):
    seg = make_segment(bank, 1000, 440)
    seg.duration = 0.0
    ctx = PlayContext(bank)

    # The tracks decide how long it plays
    seg.play(ctx)
    rec = record(audio, seg, ctx, 1.3)
    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert not seg.is_playing()
    release(audio, seg, ctx)


def _without_fades(node: HIRCNode) -> None:
    """Music containers fade for 500 ms by default, which blurs the recordings."""
    for rule in node.music_trans_node_params.transition_rules:
        rule.source_transition_rule.transition_time = 0
        rule.destination_transition_rule.transition_time = 0


def _playlist(bank: Soundbank, segments: list[MusicSegment], loops: int):
    mrsc = MusicRandomSequenceContainer.new(2000)
    _without_fades(mrsc)
    root = mrsc.add_playlist_item(
        1, 0, loop_base=1, ers_type=RandomSequenceMode.ContinuousSequence
    )
    for seg in segments:
        mrsc.attach(seg)
    # Attaching adds the segments below the root
    for item in mrsc.playlist_items:
        if item is not root:
            item.loop_base = loops

    bank.add_nodes(mrsc)
    return mrsc


def test_music_playlist_plays_in_order(audio, bank):
    segs = [make_segment(bank, 1000 + 10 * i, f) for i, f in enumerate((440, 880))]
    mrsc = _playlist(bank, segs, 1)
    ctx = PlayContext(bank)
    ended = []

    mrsc.play(ctx)
    mrsc.register_end_trigger(ctx, lambda ctx: ended.append(True))
    rec = record(audio, mrsc, ctx, 2.5)

    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(1.2, 1.9, 880) == pytest.approx(AMP, rel=0.05)
    assert rec.level(1.2, 1.9, 440) < 0.01
    assert rec.loudness(2.2, 2.5) < 1e-3
    assert ended == [True]
    release(audio, mrsc, ctx)


def test_music_playlist_segments_keep_their_volume(audio, bank):
    segs = [
        make_segment(bank, 1000, 440, Volume=-6.0206),
        make_segment(bank, 1010, 880),
    ]
    mrsc = _playlist(bank, segs, 1)
    mrsc.set_property(PropID.Volume, -6.0206)
    ctx = PlayContext(bank)

    # The playlist's volume counts once, the first segment's not at all for
    # the second
    mrsc.play(ctx)
    rec = record(audio, mrsc, ctx, 2.0)
    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP / 4, rel=0.05)
    assert rec.level(1.2, 1.9, 880) == pytest.approx(AMP / 2, rel=0.05)
    release(audio, mrsc, ctx)


def test_music_playlist_repeats_a_segment(audio, bank):
    # A loop count of 0 repeats forever
    seg = make_segment(bank, 1000, 440)
    mrsc = _playlist(bank, [seg], 0)
    ctx = PlayContext(bank)

    mrsc.play(ctx)
    rec = record(audio, mrsc, ctx, 3.5)
    assert rec.level(1.2, 1.9, 440) == pytest.approx(AMP, rel=0.05)
    assert rec.level(2.2, 2.9, 440) == pytest.approx(AMP, rel=0.05)
    release(audio, mrsc, ctx)


def test_music_switch_follows_state(audio, bank):
    seg_a = make_segment(bank, 1000, 440, Loop=0)
    seg_b = make_segment(bank, 1010, 880, Loop=0)
    msc = MusicSwitchContainer.new(
        2000,
        [("test_state", GroupType.State)],
        [(["test_a"], seg_a.id), (["test_b"], seg_b.id)],
    )
    _without_fades(msc)
    for seg in (seg_a, seg_b):
        seg.parent = msc
        msc.children.add(seg.id)
    bank.add_nodes(msc)
    ctx = PlayContext(bank, states={calc_hash("test_state"): calc_hash("test_a")})

    msc.play(ctx)
    rec = record(audio, msc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)

    ctx.states[calc_hash("test_state")] = calc_hash("test_b")
    msc.update_playback(ctx)
    rec = record(audio, msc, ctx, 0.5)
    assert rec.level(0.2, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.2, 0.5, 440) < 0.01
    release(audio, msc, ctx)


def test_music_keeps_stereo(audio, bank):
    seg = make_segment(bank, 1000, 440, Loop=0)
    _make_stereo(1000 + 100000)
    msc = MusicSwitchContainer.new(
        2000, [("test_state", GroupType.State)], [(["test_a"], seg.id)]
    )
    _without_fades(msc)
    seg.parent = msc
    msc.children.add(seg.id)
    bank.add_nodes(msc)
    ctx = PlayContext(bank, states={calc_hash("test_state"): calc_hash("test_a")})

    msc.play(ctx)
    rec = record(audio, msc, ctx, 0.5)
    assert rec.level(0.1, 0.5, 440, channel=0) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 880, channel=1) == pytest.approx(AMP, rel=0.05)
    release(audio, msc, ctx)


# === Events ==============================================================


def test_event_sets_state_and_plays(audio, bank):
    seg_a = make_segment(bank, 1000, 440, Loop=0)
    seg_b = make_segment(bank, 1010, 880, Loop=0)
    msc = MusicSwitchContainer.new(
        2000,
        [("test_state", GroupType.State)],
        [(["test_a"], seg_a.id), (["test_b"], seg_b.id)],
    )
    _without_fades(msc)
    for seg in (seg_a, seg_b):
        seg.parent = msc
        msc.children.add(seg.id)

    set_state = Action.new_set_state(3000, "test_state", "test_b")
    play = Action.new_play(3001, msc)
    evt = Event.new("Play_test", [set_state.id, play.id])
    bank.add_nodes(msc, set_state, play, evt)
    ctx = PlayContext(bank)

    evt.play(ctx)
    assert ctx.states[calc_hash("test_state")] == calc_hash("test_b")
    rec = record(audio, evt, ctx, 0.5)
    assert rec.level(0.1, 0.5, 880) == pytest.approx(AMP, rel=0.05)
    assert rec.level(0.1, 0.5, 440) < 0.01
    release(audio, evt, ctx)


def test_stop_action(audio, bank):
    snd = make_sound(bank, 1000, 440, Loop=0)
    play = Action.new_play(3000, snd)
    stop = Action.new_stop(3001, snd)
    bank.add_nodes(play, stop)
    ctx = PlayContext(bank)

    play.play(ctx)
    rec = record(audio, play, ctx, 0.3)
    assert rec.level(0.1, 0.3, 440) == pytest.approx(AMP, rel=0.05)

    stop.play(ctx)
    assert not snd.is_playing()
    rec = record(audio, play, ctx, 0.3)
    assert rec.loudness(0.1, 0.3) == 0
    release(audio, play, ctx)
    release(audio, stop, ctx)


# === HIRCPlayer ==========================================================


def test_player_plays_and_finishes(audio, bank):
    snd = make_sound(bank, 1000, 440)
    finished = []
    player = HIRCPlayer(snd, PlayContext(bank), lambda: finished.append(True))

    player.play()
    assert player.playing
    rec = Recording(audio, audio.record(player.out, 1.3))

    assert rec.level(0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert finished == [True]
    assert not player.playing

    # Plays again from the start
    player.play()
    rec = Recording(audio, audio.record(player.out, 0.5))
    assert rec.level(0.1, 0.5, 440) == pytest.approx(AMP, rel=0.05)

    player.stop()
    assert not player.playing
    audio.pause(False)
    player.close()
    assert not snd.is_pyo_initialized()


def test_player_voice_controls(audio, bank):
    lc = LayerContainer.new(2000)
    snd_a = make_sound(bank, 1001, 440, Loop=0)
    snd_b = make_sound(bank, 1002, 880, Loop=0)
    for snd in (snd_a, snd_b):
        lc.attach(snd)
    bank.add_nodes(lc)
    player = HIRCPlayer(lc, PlayContext(bank))

    player.play()
    assert player.collect_voices() == [snd_b, snd_a] or player.collect_voices() == [
        snd_a,
        snd_b,
    ]

    player.set_volume(-6.0, snd_a.id)
    player.set_muted(True, snd_b.id)
    rec = Recording(audio, audio.record(player.out, 0.5))
    assert rec.level(0.2, 0.5, 440) == pytest.approx(AMP / 2, rel=0.05)
    assert rec.level(0.2, 0.5, 880) < 1e-3

    # Unmuting restores the gain from before
    player.set_muted(False, snd_b.id)
    player.set_master_volume(-6.0, time=0.01)
    rec = Recording(audio, audio.record(player.out, 0.5))
    assert rec.level(0.2, 0.5, 440) == pytest.approx(AMP / 4, rel=0.05)
    assert rec.level(0.2, 0.5, 880) == pytest.approx(AMP / 2, rel=0.05)

    # A playing stream reports its new position with the next buffer
    player.seek(0.25, relative=False, node_id=snd_a.id)
    audio.run(0.1)
    assert snd_a.pyo_state().output.pos == pytest.approx(0.35, abs=0.02)

    audio.pause(False)
    player.close()


def test_player_demo_bank_events(
    pyo_server, empty_bank: Soundbank, tmp_path, monkeypatch
):
    """Every event of the demo bank plays and closes without errors."""
    nodes = build_demo_bank(empty_bank)
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "cache")
    for source_id, _ in empty_bank.sound_sources():
        write_test_wav(tmp_path / "cache" / f"{source_id}.wav", duration=0.5)

    for key in ("play_evt", "stop_evt", "music_evt"):
        player = HIRCPlayer(nodes[key], PlayContext(empty_bank))
        player.play()
        player.stop()
        player.close()
        assert not nodes[key].is_pyo_initialized()
