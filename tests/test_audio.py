"""Signal level tests of the pyo players, run on a paused server (see the `audio`
fixture) so that every recording comes out the same."""

from __future__ import annotations
from pathlib import Path

import numpy as np
import pyo
import pytest

from yonder.audio import audiomath
from yonder.audio.analysis import BarEqualizer, SpectrumAnalyzer
from yonder.audio.equalizer import Equalizer
from yonder.audio.loop_points import find_loops
from yonder.audio.multi_track_stream import MultiTrackStream
from yonder.audio.simple_player import SimplePlayer
from yonder.audio.wavesignal import minmax_envelope, read_wav, to_channels, write_wav
from yonder.enums import ClipAutomationType
from yonder.types.base_types import ClipAutomation, RTPCGraphPoint, TrackSrcInfo

from helpers import rms, tone_level, write_test_wav


# Test wavs are sines at half amplitude
AMP = 0.5


@pytest.fixture
def tones(tmp_path: Path) -> dict[int, Path]:
    """Two 1 s wavs that are told apart by their pitch, by source id."""
    return {
        1: write_test_wav(tmp_path / "a.wav", freq=440.0),
        2: write_test_wav(tmp_path / "b.wav", freq=880.0),
    }


def level(audio, data: np.ndarray, start: float, end: float, freq: float) -> float:
    """Amplitude of a tone in the left channel between two points in seconds."""
    sr = audio.samplerate
    return tone_level(data[int(start * sr) : int(end * sr), 0], sr, freq)


def loudness(audio, data: np.ndarray, start: float, end: float) -> float:
    sr = audio.samplerate
    return rms(data[int(start * sr) : int(end * sr), 0])


# === MultiTrackStream ====================================================


def test_stream_plays_clips_in_order(audio, tones):
    stream = MultiTrackStream.from_source_ids([1, 2], tones.get)
    ends = []
    end_func = pyo.TrigFunc(stream["trig"], lambda: ends.append(stream.pos))
    assert stream.duration == pytest.approx(2.0)

    stream.play()
    data = audio.record(stream, 2.5)

    assert level(audio, data, 0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 0.1, 0.9, 880) < 0.01
    assert level(audio, data, 1.1, 1.9, 880) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 1.1, 1.9, 440) < 0.01
    assert loudness(audio, data, 2.05, 2.5) == 0

    # The end trigger fires once, right at the end
    assert len(ends) == 1
    assert ends[0] == pytest.approx(2.0, abs=0.01)
    assert not stream.isPlaying()
    del end_func


def test_stream_trims_and_offsets_clips(audio, tones):
    # The second clip starts later and has its first half cut
    playlist = [
        TrackSrcInfo(source_id=1, play_at=0.0, source_duration=1.0),
        TrackSrcInfo(
            source_id=2, play_at=1.5, begin_trim_offset=0.5, source_duration=1.0
        ),
    ]
    stream = MultiTrackStream(playlist, tones.get)
    assert stream.duration == pytest.approx(2.0)

    stream.play()
    data = audio.record(stream, 2.2)

    assert loudness(audio, data, 1.1, 1.4) < 0.01
    assert level(audio, data, 1.6, 1.9, 880) == pytest.approx(AMP, rel=0.05)
    assert loudness(audio, data, 2.05, 2.2) == 0


def test_stream_seek_and_resume(audio, tones):
    stream = MultiTrackStream.from_source_ids([1, 2], tones.get)

    stream.seek(1.25)
    assert stream.pos == pytest.approx(1.25)

    stream.play()
    data = audio.record(stream, 0.5)
    assert level(audio, data, 0.05, 0.45, 880) == pytest.approx(AMP, rel=0.05)
    assert stream.pos == pytest.approx(1.75, abs=0.02)

    # Stopping keeps the position for the next play
    stream.stop()
    pos = stream.pos
    audio.run(0.5)
    assert stream.pos == pos

    stream.play()
    audio.run(0.1)
    assert stream.pos == pytest.approx(pos + 0.1, abs=0.02)

    # A playing stream reports a seek right away
    stream.seek(0.5)
    assert stream.pos == pytest.approx(0.5)
    audio.run(0.1)
    assert stream.pos == pytest.approx(0.6, abs=0.02)

    # Seeking past the end stays inside the track
    stream.seek(10.0)
    assert stream.pos < stream.duration


def test_stream_gain_controls(audio, tones):
    stream = MultiTrackStream.from_source_ids(1, tones.get, volume_db=-6.0)
    assert stream.volume == pytest.approx(-6.0)

    stream.play()
    data = audio.record(stream, 0.5)
    # -6 dB is half the amplitude
    assert level(audio, data, 0.1, 0.5, 440) == pytest.approx(AMP / 2, rel=0.05)

    # The UI gain applies on top of the property volume
    stream.master_gain = 0.5
    data = audio.record(stream, 0.4)
    assert level(audio, data, 0.2, 0.4, 440) == pytest.approx(AMP / 4, rel=0.05)

    stream.master_gain = 0.0
    data = audio.record(stream, 0.4)
    assert loudness(audio, data, 0.2, 0.4) < 1e-4
    stream.stop()


def test_stream_filters(audio, tones):
    stream = MultiTrackStream.from_source_ids(1, tones.get, hpf_cents=50.0)
    # 50% filtering puts the cutoff of the high pass at 1249 Hz
    assert stream.hpf == pytest.approx(50.0)

    stream.play()
    data = audio.record(stream, 0.5)
    filtered = level(audio, data, 0.2, 0.5, 440)
    assert filtered < AMP / 5

    stream.hpf = 0.0
    stream.lpf = 50.0
    assert stream.lpf == pytest.approx(50.0)
    data = audio.record(stream, 0.4)
    assert level(audio, data, 0.2, 0.4, 440) > filtered * 2
    stream.stop()


def test_stream_pitch(audio, tones):
    # An octave up plays twice as fast
    stream = MultiTrackStream.from_source_ids([1, 2], tones.get, pitch_cents=1200)
    assert stream.pitch == pytest.approx(1200)

    stream.play()
    data = audio.record(stream, 1.2)

    assert level(audio, data, 0.05, 0.45, 880) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 0.55, 0.95, 1760) == pytest.approx(AMP, rel=0.05)
    assert loudness(audio, data, 1.05, 1.2) == 0


def test_stream_loops_forever(audio, tones):
    # Loop from the middle of the first clip to the middle of the second
    stream = MultiTrackStream.from_source_ids(
        [1, 2], tones.get, loop_count=0, loop_start=0.5, loop_end=1.5
    )
    stream.play()
    data = audio.record(stream, 3.0)

    assert stream.isPlaying()
    assert 0.5 <= stream.pos <= 1.5

    # 0-1.5 plays through, then the loop jumps back to 0.5 into the first clip
    assert level(audio, data, 1.1, 1.4, 880) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 1.6, 1.9, 440) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 2.1, 2.4, 880) == pytest.approx(AMP, rel=0.05)
    stream.stop()


def test_stream_loop_count(audio, tones):
    stream = MultiTrackStream.from_source_ids(
        [1, 2], tones.get, loop_count=2, loop_start=0.5, loop_end=1.5
    )
    ends = []
    end_func = pyo.TrigFunc(stream["trig"], lambda: ends.append(True))

    stream.play()
    data = audio.record(stream, 4.5)

    # The loop region plays two more times, then the track runs out
    assert ends == [True]
    assert loudness(audio, data, 3.8, 3.95) > 0.1
    assert loudness(audio, data, 4.1, 4.5) == 0
    del end_func


def test_stream_loop_points_are_clamped(tones):
    stream = MultiTrackStream.from_source_ids([1, 2], tones.get)

    # 0 is the end of the track
    stream.set_loop_points(0.5, 0.0)
    assert (stream.loop_start, stream.loop_end) == (0.5, 2.0)

    stream.set_loop_points(3.0, 5.0)
    assert (stream.loop_start, stream.loop_end) == (2.0, 2.0)

    with pytest.raises(ValueError):
        stream.set_loop_points(-1.0, 1.0)


def test_stream_pos_trigger(audio, tones):
    stream = MultiTrackStream.from_source_ids([1, 2], tones.get)
    hits = []
    func = pyo.TrigFunc(stream.pos_trigger(1.5), lambda: hits.append(stream.pos))

    stream.play()
    audio.run(2.2)

    assert len(hits) == 1
    assert hits[0] == pytest.approx(1.5, abs=0.01)
    del func


def _fade_in(seconds: float, clip_index: int = 0) -> ClipAutomation:
    points = [RTPCGraphPoint(0.0, 0.0), RTPCGraphPoint(seconds, 1.0)]
    return ClipAutomation(clip_index, ClipAutomationType.FadeIn, len(points), points)


def test_stream_clip_automation_follows_timeline(audio, tones):
    stream = MultiTrackStream.from_source_ids(
        [1, 2], tones.get, clip_automations=[_fade_in(0.5)]
    )
    stream.play()
    data = audio.record(stream, 1.0)
    # Linear from 0 at the start to 1 after half a second. The curve is read a
    # buffer behind the clock
    assert level(audio, data, 0.0, 0.1, 440) == pytest.approx(AMP * 0.1, rel=0.2)
    assert level(audio, data, 0.6, 0.9, 440) == pytest.approx(AMP, rel=0.05)

    # The curve belongs to the timeline, not to when playback started
    stream.seek(0.6)
    data = audio.record(stream, 0.2)
    assert level(audio, data, 0.05, 0.2, 440) == pytest.approx(AMP, rel=0.05)

    stream.seek(0.0)
    data = audio.record(stream, 0.2)
    assert level(audio, data, 0.05, 0.15, 440) < AMP / 3
    stream.stop()


def test_stream_clip_automation_targets_one_clip(audio, tones):
    points = [RTPCGraphPoint(0.0, -6.0206)]
    volume = ClipAutomation(1, ClipAutomationType.Volume, 1, points)
    fade_out = ClipAutomation(
        1,
        ClipAutomationType.FadeOut,
        2,
        [RTPCGraphPoint(0.5, 1.0), RTPCGraphPoint(1.0, 0.0)],
    )
    stream = MultiTrackStream.from_source_ids(
        [1, 2], tones.get, clip_automations=[volume, fade_out]
    )
    stream.play()
    data = audio.record(stream, 2.0)

    # Both gains apply to the second clip only
    assert level(audio, data, 0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert level(audio, data, 1.1, 1.4, 880) == pytest.approx(AMP / 2, rel=0.05)
    assert level(audio, data, 1.85, 1.95, 880) < AMP / 10


def test_stream_clip_automation_with_pitch(audio, tones):
    # Twice the speed runs through the curve twice as fast
    stream = MultiTrackStream.from_source_ids(
        1, tones.get, pitch_cents=1200, clip_automations=[_fade_in(0.5)]
    )
    stream.play()
    data = audio.record(stream, 0.45)
    assert level(audio, data, 0.3, 0.45, 880) == pytest.approx(AMP, rel=0.05)


def test_stream_filter_automation(audio, tones):
    # The most restrictive of property and automation wins
    points = [RTPCGraphPoint(0.0, 50.0)]
    hpf = ClipAutomation(0, ClipAutomationType.HPF, 1, points)
    stream = MultiTrackStream.from_source_ids(1, tones.get, clip_automations=[hpf])
    stream.play()
    data = audio.record(stream, 0.5)
    filtered = level(audio, data, 0.2, 0.5, 440)
    assert filtered < AMP / 5

    # A stronger property filter still applies
    stream.hpf = 70.0
    data = audio.record(stream, 0.4)
    assert level(audio, data, 0.2, 0.4, 440) < filtered / 2
    stream.stop()


# === SimplePlayer ========================================================


def test_simple_player_file(audio, tones):
    finished = []
    player = SimplePlayer(fade_time=0.01, on_finished=lambda: finished.append(True))
    player.set_file(tones[1])
    assert player.has_source
    assert player.duration == pytest.approx(1.0)
    assert player.channels == 2

    # Nothing plays before play() is called
    data = audio.record(player._master, 0.2)
    assert loudness(audio, data, 0.0, 0.2) == 0

    player.play()
    data = audio.record(player._master, 1.2)
    assert level(audio, data, 0.1, 0.9, 440) == pytest.approx(AMP, rel=0.05)
    assert loudness(audio, data, 1.05, 1.2) < 1e-3

    assert finished == [True]
    assert not player.playing
    assert player.pos == 0.0
    player.close()
    audio.run(0.2)


def test_simple_player_signal(audio):
    sr = 48000
    t = np.arange(sr) / sr
    signal = (0.25 * np.sin(2 * np.pi * 660 * t)).astype(np.float32)

    player = SimplePlayer(fade_time=0.01)
    player.set_signal(signal, sr)
    assert player.channels == 1
    assert player.duration == pytest.approx(1.0)

    player.seek(0.5, relative=True)
    assert player.pos == pytest.approx(0.5)

    player.play()
    data = audio.record(player._master, 0.3)
    # Mono is panned to the center of both channels
    assert level(audio, data, 0.1, 0.3, 660) > 0.1
    assert data[:, 1] == pytest.approx(data[:, 0], abs=1e-4)
    assert player.pos == pytest.approx(0.8, abs=0.02)

    player.pause()
    pos = player.pos
    audio.run(0.2)
    assert player.pos == pos

    player.stop()
    assert player.pos == 0.0
    player.close()
    audio.run(0.2)


def test_simple_player_loop_and_volume(audio, tones):
    player = SimplePlayer(fade_time=0.01)
    player.set_file(tones[1])
    player.loop = True
    player.volume = -6.0
    player.play()

    data = audio.record(player._master, 2.5)
    assert player.playing
    assert level(audio, data, 1.1, 1.9, 440) == pytest.approx(AMP / 2, rel=0.05)

    player.clear()
    assert not player.has_source
    data = audio.record(player._master, 0.2)
    assert loudness(audio, data, 0.1, 0.2) < 1e-4
    player.close()
    audio.run(0.2)


# === Equalizer and analysis ==============================================


def test_equalizer_boosts_bands(audio):
    sine = pyo.Sine(512, mul=0.25)
    eq = Equalizer(sine)
    data = audio.record(eq, 0.3)
    flat = level(audio, data, 0.1, 0.3, 512)
    assert flat == pytest.approx(0.25, rel=0.05)

    # Bands are addressed by exponent or frequency
    eq.set_boost(512, 6.0)
    data = audio.record(eq, 0.3)
    assert level(audio, data, 0.1, 0.3, 512) == pytest.approx(0.5, rel=0.1)

    eq.set_values()
    eq.set_boost(9, -6.0)
    data = audio.record(eq, 0.3)
    assert level(audio, data, 0.1, 0.3, 512) == pytest.approx(0.125, rel=0.1)

    with pytest.raises(ValueError):
        eq.set_values([0.0] * 3)


def test_bar_equalizer_levels(audio):
    sine = pyo.Sine(440, mul=0.5)
    bars = BarEqualizer(sine, n_bands=10)
    assert bars.freqs[0] == pytest.approx(20.0)
    assert bars.freqs[-1] == pytest.approx(20000.0)

    audio.run(0.3)
    levels = bars.get_levels()
    loudest = bars.freqs[levels.index(max(levels))]
    assert 300 < loudest < 700


def test_spectrum_analyzer_peak(audio):
    sine = pyo.Sine(1000, mul=0.5)
    analyzer = SpectrumAnalyzer(sine, audio.samplerate)
    audio.run(0.3)

    spectrum = analyzer.get_spectrum()
    assert len(spectrum) == analyzer.n_bins
    peak = spectrum.index(max(spectrum))
    assert analyzer.freqs[peak] == pytest.approx(1000, abs=audio.samplerate / 1024)
    assert spectrum[peak] == pytest.approx(0.5, rel=0.1)


# === Signal math =========================================================


@pytest.mark.parametrize("val", [0.0, 10.0, 25.5, 50.0, 99.0, 100.0])
def test_cutoff_conversions_roundtrip(val):
    assert audiomath.hz_to_lpf(audiomath.lpf_to_hz(val)) == pytest.approx(val)
    assert audiomath.hz_to_hpf(audiomath.hpf_to_hz(val)) == pytest.approx(val)


def test_cutoff_conversions_clamp():
    # 0 is no filtering, 100 the strongest
    assert audiomath.lpf_to_hz(0) == 20000
    assert audiomath.lpf_to_hz(100) == 17
    assert audiomath.lpf_to_hz(150) == 17
    assert audiomath.hz_to_lpf(30000) == 0.0
    assert audiomath.hz_to_lpf(5) == 100.0

    with pytest.raises(ValueError):
        audiomath.hz_to_lpf(-1)


def test_gain_and_pitch_conversions():
    assert audiomath.db_to_amp(-6.0206) == pytest.approx(0.5, rel=1e-4)
    assert audiomath.amp_to_db(audiomath.db_to_amp(-12.0)) == pytest.approx(-12.0)
    # Silence has no level in dB, it is clamped instead
    assert audiomath.amp_to_db(0.0) == pytest.approx(-180.0)
    assert audiomath.cents_to_speed(1200) == pytest.approx(2.0)
    assert audiomath.speed_to_cents(0.5) == pytest.approx(-1200)


def _sine(freq: float, sr: int, duration: float = 1.0, amp: float = 0.5):
    t = np.arange(int(sr * duration)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


@pytest.mark.parametrize("target", [44100, 96000])
def test_resample_keeps_pitch_and_level(target):
    signal = np.stack([_sine(440, 48000)] * 2, axis=1)
    out = audiomath.resample(signal, 48000, target)

    assert out.shape == (target, 2)
    assert out.dtype == signal.dtype
    assert tone_level(out[:, 0], target, 440) == pytest.approx(0.5, rel=0.01)
    assert audiomath.resample(signal, 48000, 48000) is signal


def test_fade_edges():
    signal = np.ones((100, 1), dtype=np.float32)
    faded = audiomath.fade_edges(signal, 10)

    # Both ends reach silence
    assert faded[0, 0] == faded[-1, 0] == 0.0
    assert faded[-2, 0] == pytest.approx(0.1)
    assert faded[50, 0] == 1.0
    # The input stays as it is
    assert signal[0, 0] == 1.0


def test_mix_places_signals():
    a = _sine(440, 48000, 1.0)
    b = _sine(880, 24000, 1.0)
    out, sr = audiomath.mix([a, b], [0.0, 0.5], [48000, 24000], fade=0.0)

    # Mixed at the highest rate, long enough for the later signal
    assert sr == 48000
    assert out.shape == (72000, 2)
    assert tone_level(out[:24000, 0], sr, 880) < 0.01
    assert tone_level(out[24000:48000, 0], sr, 880) == pytest.approx(0.5, rel=0.02)
    assert tone_level(out[48000:, 0], sr, 440) < 0.01

    # Audio placed before 0 is cut, the timeline stays put
    out, _ = audiomath.mix([a], [-0.5], [48000], fade=0.0, mono=True)
    assert out.shape == (24000, 1)


def test_mix_normalizes_only_when_clipping():
    loud = np.full(1000, 0.8, dtype=np.float32)
    out, _ = audiomath.mix([loud, loud], [0.0, 0.0], [1000, 1000], fade=0.0)
    assert np.abs(out).max() == pytest.approx(1.0)

    quiet = loud / 4
    out, _ = audiomath.mix([quiet, quiet], [0.0, 0.0], [1000, 1000], fade=0.0)
    assert np.abs(out).max() == pytest.approx(0.4)

    with pytest.raises(ValueError):
        audiomath.mix([loud], [0.0, 1.0], [1000])


@pytest.mark.parametrize("head, tail", [(0, 0), (1000, 0), (0, 1500), (1000, 1500)])
@pytest.mark.parametrize("channels", [1, 2])
def test_find_silence(head: int, tail: int, channels: int):
    tone = _sine(440, 44100)
    signal = np.concatenate(
        [np.zeros(head * 441 // 10), tone, np.zeros(tail * 441 // 10)]
    )
    if channels > 1:
        signal = np.stack([signal, -signal], axis=1)

    assert audiomath.find_silence(signal, 44100) == (head, tail)


def test_find_silence_ignores_short_and_inner_quiet():
    tone = _sine(440, 44100)
    gap = np.zeros(44100)

    # A quiet section in the middle is no head or tail
    signal = np.concatenate([tone, gap, tone])
    assert audiomath.find_silence(signal, 44100) == (0, 0)

    # Neither are quiet sections shorter than the minimum length
    signal = np.concatenate([gap[:4410], tone, gap[:4410]])
    assert audiomath.find_silence(signal, 44100) == (0, 0)

    # Sounds below the threshold count as silence
    signal = np.concatenate([tone * 0.001, tone])
    assert audiomath.find_silence(signal, 44100) == (1000, 0)
    assert audiomath.find_silence(signal, 44100, -70.0) == (0, 0)

    # Complete silence is all head
    assert audiomath.find_silence(gap, 44100) == (1000, 0)
    assert audiomath.find_silence(gap[:100], 44100) == (0, 0)


@pytest.mark.parametrize("sampwidth", [1, 2, 3, 4])
def test_wav_roundtrip(tmp_path: Path, sampwidth: int):
    signal = np.stack([_sine(440, 8000), _sine(880, 8000)], axis=1)
    write_wav(tmp_path / "x.wav", signal, 8000, sampwidth)

    data, sr = read_wav(tmp_path / "x.wav")
    assert sr == 8000
    assert data.shape == signal.shape
    # 8 bit only has 256 levels
    assert data == pytest.approx(signal, abs=1 / 64 if sampwidth == 1 else 1e-4)

    mono, _ = read_wav(tmp_path / "x.wav", mono=True)
    assert mono.shape == (8000,)

    # Writing what was read keeps every sample
    write_wav(tmp_path / "y.wav", data, sr, sampwidth)
    assert (tmp_path / "y.wav").read_bytes() == (tmp_path / "x.wav").read_bytes()


def test_channel_folding():
    stereo = np.array([[1.0, 0.0], [0.5, 0.5]])
    assert to_channels(stereo, 1)[:, 0].tolist() == [0.5, 0.5]
    assert to_channels(stereo[:, 0], 2).shape == (2, 2)

    surround = np.zeros((4, 6))
    assert to_channels(surround, 2).shape == (4, 2)


def test_minmax_envelope_keeps_peaks():
    signal = np.zeros(1000)
    signal[123] = 1.0
    signal[877] = -1.0
    t, y = minmax_envelope(signal, np.arange(1000) / 1000, 10)

    assert len(t) == len(y) == 20
    assert y.max() == 1.0
    assert y.min() == -1.0
    assert minmax_envelope(np.empty(0), np.empty(0), 10)[0].size == 0


# === Loop points =========================================================


@pytest.fixture
def repeating_music() -> np.ndarray:
    """An intro followed by an 8 s body that plays twice, made from decaying
    notes of random pitch."""
    sr = 44100
    rng = np.random.default_rng(1)

    def notes(n: int) -> np.ndarray:
        t = np.arange(int(0.25 * sr)) / sr
        freqs = 220 * 2 ** (rng.integers(0, 24, n) / 12)
        return np.concatenate(
            [0.3 * np.sin(2 * np.pi * f * t) * np.exp(-6 * t) for f in freqs]
        )

    body = notes(32)
    return np.concatenate([notes(8), body, body]).astype(np.float32)


def test_find_loops_finds_the_repetition(repeating_music):
    pairs = find_loops(repeating_music, 44100, candidates=3)

    assert 1 <= len(pairs) <= 3
    assert pairs == sorted(pairs, key=lambda p: -p.score)
    for pair in pairs:
        assert (pair.end - pair.start) / 44100 == pytest.approx(8.0, abs=0.01)


def test_find_loops_stays_near_seeds(repeating_music):
    pairs = find_loops(repeating_music, 44100, seed_points=[4.0, 12.0], seed_radius=0.5)

    assert pairs
    for pair in pairs:
        assert abs(pair.start / 44100 - 4.0) <= 0.5
        assert abs(pair.end / 44100 - 12.0) <= 0.5
