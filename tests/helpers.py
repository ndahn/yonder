from __future__ import annotations
import json
from pathlib import Path
from typing import Any


from yonder.types import HIRCNode, Soundbank, UnknownObject
from yonder.util import get_function_spec, resource_data


def empty_bank_data() -> dict:
    """The bundled empty soundbank (2 attenuations, 2 actor mixers) as raw json data."""
    return json.loads(resource_data("empty_soundbank.json"))


def strip_sizes(data):
    """Remove all "size" keys, which yonder deliberately resets and rewwise recalculates."""
    if isinstance(data, dict):
        return {k: strip_sizes(v) for k, v in data.items() if k != "size"}
    if isinstance(data, list):
        return [strip_sizes(x) for x in data]
    return data


def json_roundtrip(data):
    """Pass data through the json module, the same way it would be saved to disk."""
    return json.loads(json.dumps(data))


def concrete_node_types() -> list[type[HIRCNode]]:
    ret = []
    todo = list(HIRCNode.__subclasses__())

    while todo:
        cls = todo.pop(0)
        todo.extend(cls.__subclasses__())

        if cls.__name__.startswith("_") or cls is UnknownObject:
            continue

        ret.append(cls)

    return sorted(ret, key=lambda c: c.__name__)


# Arguments without defaults which a user would have to fill in for "Isolated Node"
ISOLATED_NODE_ARGS: dict[str, dict[str, Any]] = {
    "SwitchContainer": {
        "switch_group": "yonder_test_switch_group",
        "switch_states": {"yonder_test_state": 12345},
    },
    "MusicSwitchContainer": {"arguments": []},
}


def make_isolated_node(cls: type[HIRCNode], nid: int = 12345) -> HIRCNode:
    spec = get_function_spec(cls.new, None)
    args = {name: arg.default for name, arg in spec.items()}
    args.update(ISOLATED_NODE_ARGS.get(cls.__name__, {}))
    args["nid"] = nid
    return cls.new(**args)


def build_demo_bank(bnk: Soundbank) -> dict[str, HIRCNode]:
    """Fill an empty soundbank with a small structure that has every node type.

    Returns the new nodes by a short name.
    """
    from yonder.enums import GroupType, MarkerId, PropID, SourceType
    from yonder.hash import calc_hash
    from yonder.types import (
        Action,
        ActorMixer,
        AudioDevice,
        AuxiliaryBus,
        Bus,
        DialogueEvent,
        EffectCustom,
        EffectShareSet,
        Event,
        LayerContainer,
        LFOModulator,
        MusicRandomSequenceContainer,
        MusicSegment,
        MusicSwitchContainer,
        MusicTrack,
        RandomSequenceContainer,
        Sound,
        SwitchContainer,
        TimeModulator,
    )

    amx = next(bnk.query(node_type=ActorMixer))
    n: dict[str, HIRCNode] = {"amx": amx}

    def sound(name: str, nid: int, parent: HIRCNode) -> Sound:
        snd = Sound.new(nid, props={PropID.Volume: -3.0})
        snd.bank_source_data.source_id = nid + 100000
        parent.attach(snd)
        n[name] = snd
        return snd

    n["rsc"] = RandomSequenceContainer.new(1001)
    amx.attach(n["rsc"])
    sound("rsc_snd1", 1002, n["rsc"])
    sound("rsc_snd2", 1003, n["rsc"])

    n["sc"] = SwitchContainer.new(1010, "yonder_switch", {})
    amx.attach(n["sc"])
    sound("sc_snd1", 1011, n["sc"])
    sound("sc_snd2", 1012, n["sc"])
    n["sc"].detach(n["sc_snd1"])
    n["sc"].attach(n["sc_snd1"], "yonder_switch_a")
    n["sc"].detach(n["sc_snd2"])
    n["sc"].attach(n["sc_snd2"], "yonder_switch_b")

    n["lc"] = LayerContainer.new(1020)
    amx.attach(n["lc"])
    sound("lc_snd1", 1021, n["lc"])
    sound("lc_snd2", 1022, n["lc"])
    n["lc"].add_layer(1, [n["lc_snd1"], n["lc_snd2"]], rtpc_id=calc_hash("yonder_rtpc"))

    n["play"] = Action.new_play(1030, n["rsc"])
    n["stop"] = Action.new_stop(1031, n["rsc"])
    n["play_evt"] = Event.new("Play_s123456789", [n["play"].id])
    n["stop_evt"] = Event.new("Stop_s123456789", [n["stop"].id])

    n["bus"] = Bus.new(2000)
    n["aux"] = AuxiliaryBus.new(2001)
    n["msc"] = MusicSwitchContainer.new(2010, [("yonder_music_state", GroupType.State)])
    n["mrsc"] = MusicRandomSequenceContainer.new(2011, parent=n["msc"])
    n["seg"] = MusicSegment.new(
        2012,
        markers={MarkerId.LoopStart: 0.0, MarkerId.LoopEnd: 1000.0},
        parent=n["mrsc"],
    )
    n["seg"].duration = 2000.0
    n["track"] = MusicTrack.new(2013)
    n["track"].add_source(2013 + 100000, 1024, 2000.0, source_type=SourceType.Streaming)
    n["seg"].attach(n["track"])
    root = n["mrsc"].add_playlist_item(1, 0)
    n["mrsc"].add_playlist_item(2, n["seg"], parent=root)
    n["msc"].add_branch(["yonder_music_a"], n["mrsc"])
    n["music_play"] = Action.new_play(2020, n["msc"])
    n["music_evt"] = Event.new("Play_m123456789", [n["music_play"].id])

    n["state"] = amx.set_state_ctrl(
        bnk, "yonder_state_group", "yonder_state_a", {PropID.Volume: (-6.0, True)}
    )

    n["effect_custom"] = EffectCustom.new(3000)
    n["effect_shareset"] = EffectShareSet.new(3001)
    n["lfo"] = LFOModulator.new(3002)
    n["time_mod"] = TimeModulator.new(3003)
    n["device"] = AudioDevice.new(3004)
    n["dialogue"] = DialogueEvent.new(3005, None)

    bnk.add_nodes(*(v for k, v in n.items() if k not in ("amx", "state")))
    bnk.solve()
    return n


def write_test_wav(
    path: Path, duration: float = 1.0, freq: float = 440.0, samplerate: int = 48000
) -> Path:
    """Write a stereo 16 bit sine wave."""
    import wave
    import numpy as np

    t = np.arange(int(duration * samplerate)) / samplerate
    mono = (0.5 * 32767 * np.sin(2 * np.pi * freq * t)).astype("<i2")
    frames = np.repeat(mono[:, np.newaxis], 2, axis=1)

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(samplerate)
        f.writeframes(frames.tobytes())

    return path


def pad_wav(path: Path, head: int, tail: int) -> Path:
    """Add `head` and `tail` ms of digital silence to a wav file."""
    import wave

    with wave.open(str(path), "rb") as f:
        params = f.getparams()
        frames = f.readframes(params.nframes)

    frame_size = params.nchannels * params.sampwidth
    silence = bytes(frame_size * params.framerate // 1000)
    with wave.open(str(path), "wb") as f:
        f.setparams(params)
        f.writeframes(silence * head + frames + silence * tail)

    return path


class FakePlayer:
    """Stands in for a SimplePlayer in widgets that follow playback. Positions are
    in seconds, like the real one."""

    def __init__(self, pos: float = 0.0, playing: bool = True):
        self.pos = pos
        self.playing = playing
        self.loop = False

    def seek(self, pos: float, relative: bool = False) -> None:
        self.pos = pos

    def play(self) -> None:
        self.playing = True

    def pause(self) -> None:
        self.playing = False

    def close(self) -> None:
        self.playing = False


def write_fake_vgmstream(folder: Path) -> Path:
    """A stand-in for vgmstream-cli that "converts" wems which are actually wavs by
    copying them. Takes the same arguments as yonder passes to vgmstream."""
    import os
    import sys

    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "fake_vgmstream.py"
    script.write_text(
        "import shutil, sys\n"
        "args = sys.argv[1:]\n"
        "out = args[args.index('-o') + 1]\n"
        "shutil.copy(args[-1], out)\n"
    )

    if os.name == "nt":
        exe = folder / "vgmstream-cli.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe = folder / "vgmstream-cli"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(0o755)

    return exe


def write_test_wem(
    path: Path, duration: float = 1.0, freq: float = 440.0, samplerate: int = 48000
) -> Path:
    """Write a sine wave as a PCM wem. These are regular wav files using the
    WAVE_FORMAT_EXTENSIBLE header, which yonder can read and audio libraries play."""
    import struct

    wav = write_test_wav(path.with_suffix(".tmp.wav"), duration, freq, samplerate)
    with wave_open(wav) as f:
        frames = f.readframes(f.getnframes())
    wav.unlink()

    channels, bits = 2, 16
    block_align = channels * bits // 8
    pcm_guid = bytes([1, 0, 0, 0, 0, 0, 0x10, 0, 0x80, 0, 0, 0xAA, 0, 0x38, 0x9B, 0x71])
    fmt = (
        struct.pack(
            "<HHIIHHHHI",
            0xFFFE,
            channels,
            samplerate,
            samplerate * block_align,
            block_align,
            bits,
            22,
            bits,
            0x3,
        )
        + pcm_guid
    )

    data = b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(frames)) + b"WAVE"
    data += b"fmt " + struct.pack("<I", len(fmt)) + fmt
    data += b"data" + struct.pack("<I", len(frames)) + frames

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def wave_open(path: Path):
    import wave

    return wave.open(str(path), "rb")


def rms(signal) -> float:
    import numpy as np

    return float(np.sqrt(np.mean(np.square(signal)))) if len(signal) else 0.0


def tone_level(signal, samplerate: float, freq: float) -> float:
    """Amplitude of the sine at `freq` within a mono signal.

    Correlates the signal with that one frequency, so unlike fft bins there is
    no loss when the tone falls between two of them. A Hann window keeps other
    tones from leaking in. Its gain of sum(window) / 2 is undone, so a full
    scale sine reads 1.
    """
    import numpy as np

    window = np.hanning(len(signal))
    phase = np.exp(-2j * np.pi * freq * np.arange(len(signal)) / samplerate)
    return float(abs(np.sum(signal * window * phase)) * 2 / window.sum())
