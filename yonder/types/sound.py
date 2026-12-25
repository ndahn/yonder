from __future__ import annotations
from dataclasses import dataclass, field
from typing import ClassVar, Callable
from pathlib import Path
import pyo

from yonder.hash import Hash
from yonder.enums import SourceType, PropID
from yonder.wem import get_wem_metadata
from yonder.audio import PlayContext, PlaybackState
from yonder.audio.multi_track_stream import MultiTrackStream
from yonder.audio.audio_server import retire
from .hirc_node import HIRCNode
from .base_types import (
    NodeBaseParams,
    BankSourceData,
    PropBundle,
    PropRangedModifier,
    MediaInformation,
    RTPC,
    StateChunk,
)
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(repr=False, eq=False)
class Sound(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    body_type: ClassVar[int] = 2
    bank_source_data: BankSourceData = field(default_factory=BankSourceData)
    node_base_params: NodeBaseParams = field(default_factory=NodeBaseParams)

    @classmethod
    def new(
        cls,
        nid: Hash,
        wem: Path = None,
        source_type: SourceType = SourceType.Embedded,
        props: dict[PropID, float] = None,
        parent: int | HIRCNode = 0,
    ) -> Sound:
        obj = cls(nid)

        if wem:
            obj.set_source_from_wem(wem, source_type)

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self) -> str:
        return "https://ndahn.github.io/yonder/wwise/sounds/#sounds"

    @property
    def parent(self) -> int:
        return self.node_base_params.direct_parent_id

    @parent.setter
    def parent(self, new_parent: int | HIRCNode) -> None:
        if isinstance(new_parent, HIRCNode):
            new_parent = new_parent.id
        self.node_base_params.direct_parent_id = new_parent

    @property
    def properties(self) -> list[PropBundle]:
        return self.node_base_params.node_initial_params.prop_initial_values

    @property
    def property_ranges(self) -> list[PropRangedModifier]:
        return self.node_base_params.node_initial_params.prop_ranged_modifiers.entries

    @property
    def rtpcs(self) -> list[RTPC]:
        return self.node_base_params.initial_rtpc.rtpcs

    @property
    def states(self) -> StateChunk:
        return self.node_base_params.state_chunk

    @property
    def source_id(self) -> int:
        return self.bank_source_data.media_information.source_id

    @property
    def source_type(self) -> SourceType:
        return self.bank_source_data.source_type

    def set_source_from_wem(
        self,
        wem: Path,
        source_type: SourceType = SourceType.Embedded,
    ) -> BankSourceData:
        try:
            wem_id = int(wem.stem)
        except ValueError:
            raise ValueError(f"Invalid sound filename {wem.stem}, must be numbers only")

        meta = get_wem_metadata(wem)
        size = meta["filesize"]

        self.set_source(
            wem_id,
            size,
            source_type=source_type,
        )

    def set_source(
        self,
        source_id: int,
        media_size: int,
        source_type: SourceType = SourceType.Embedded,
    ) -> BankSourceData:
        self.bank_source_data = BankSourceData(
            source_type=source_type,
            media_information=MediaInformation(int(source_id), media_size),
        )

    def _build_pyo(self, my_pyo: PlaybackState) -> MultiTrackStream:
        ctx = my_pyo.ctx
        props = ctx.properties

        return MultiTrackStream.from_source_ids(
            self.source_id,
            ctx.get_wav_for_source,
            loop_count=props.get(PropID.Loop, -1),
            volume_db=ctx.get_effective_volume(),
            hpf_cents=ctx.get_effective_hpf(),
            lpf_cents=ctx.get_effective_lpf(),
            pitch_cents=props.get(PropID.Pitch, 0.0),
            # Trims are in ms, the end trim is presumably positive
            begin_trim=props.get(PropID.TrimInTime, 0.0) / 1000,
            end_trim=props.get(PropID.TrimOutTime, 0.0) / 1000,
            loop_start=props.get(PropID.LoopStart, 0.0) / 1000,
            loop_end=props.get(PropID.LoopEnd, 0.0) / 1000,
            xfade=props.get(PropID.LoopCrossfadeDuration, 50.0) / 1000,
        )

    def play(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        self.update_playback(ctx)
        self.register_end_trigger(ctx, self._on_sound_end, 0, 1)
        my_pyo.play()

    def _on_sound_end(self, ctx: PlayContext) -> None:
        self.stop(ctx)
        self.seek(ctx, 0)

    def seek(self, ctx: PlayContext, pos: float) -> None:
        self.pyo_state().output.seek(pos)

    def update_playback(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        ctx = my_pyo.ctx
        stream: MultiTrackStream = my_pyo.output
        props = ctx.properties

        stream.loop_count = props.get(PropID.Loop, -1)
        loop_start = props.get(PropID.LoopStart, 0) / 1000
        loop_end = props.get(PropID.LoopEnd, 0) / 1000
        stream.set_loop_points(loop_start, loop_end)

        stream.xfade = props.get(PropID.LoopCrossfadeDuration, 0) / 1000
        stream.volume = ctx.get_effective_volume()
        stream.hpf = ctx.get_effective_hpf()
        stream.lpf = ctx.get_effective_lpf()

        pitch = props.get(PropID.Pitch)
        if pitch is not None:
            stream.pitch = pitch

        self._update_children(ctx)

    def register_end_trigger(
        self,
        ctx: PlayContext,
        callback: Callable[[PlayContext], None],
        before: float = 0,
        max_triggers: int = 1,
    ) -> bool:
        my_pyo = self.pyo_state()
        if not my_pyo:
            return False

        stream: MultiTrackStream = my_pyo.output
        cb_objects: list[pyo.PyoObject] = []
        num_trig = 0

        def on_trigger() -> None:
            nonlocal num_trig

            # Our context may have changed since the trigger was registered
            state = self.pyo_state()
            if not state:
                return

            # A trigger registered from within another end callback still sees
            # that end, even though the stream has started over by then
            if before == 0 and stream.isPlaying():
                return

            callback(state.ctx)
            num_trig += 1

            # Cleanup the trigger objects if we've been triggered enough times
            if max_triggers > 0 and num_trig >= max_triggers:
                state = self.pyo_state()
                storage = state.cache.get("triggers", {}) if state else {}

                # Dropping the objects while the server processes them would
                # skip other objects for a buffer, e.g. the next end trigger
                retire(storage.pop(storage_key, []))

        if before == 0:
            trigger_signal = stream["trig"]
        else:
            # Trigger when the stream is only x seconds away from its end
            trigger_signal = stream.pos_trigger(stream.duration - abs(before))
            cb_objects.append(trigger_signal)

        cb_objects.append(pyo.TrigFunc(trigger_signal, on_trigger))

        storage: dict = my_pyo.cache.setdefault("triggers", {})
        storage_key = max(storage.keys(), default=-1) + 1
        storage[storage_key] = cb_objects

        return True

    def release_pyo(
        self, ctx: PlayContext, delay: float = 0.1, wait: bool = False
    ) -> bool:
        my_pyo = self.pyo_state()
        if my_pyo:
            for cb_objects in my_pyo.cache.get("triggers", {}).values():
                for obj in cb_objects:
                    obj.stop()

        return super().release_pyo(ctx, delay, wait)
