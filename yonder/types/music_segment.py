from __future__ import annotations
from typing import ClassVar, Callable
from dataclasses import dataclass, field
import pyo

from yonder.hash import calc_hash, Hash
from yonder.enums import PropID, MarkerId
from yonder.util import logger
from yonder.audio import PlayContext, PlaybackState
from yonder.audio.audio_server import retire
from .hirc_node import HIRCNode
from .base_types import (
    MusicNodeParams,
    PropBundle,
    PropRangedModifier,
    Children,
    MusicMarkerWwise,
    RTPC,
    StateChunk,
)
from .music_track import MusicTrack
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(repr=False, eq=False)
class MusicSegment(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    """Segments are playback elements of determined length that contain one or more music tracks. A segment's tracks will play in parallel, while each track's clips will (usually) play in sequence."""

    body_type: ClassVar[int] = 10
    music_node_params: MusicNodeParams = field(default_factory=MusicNodeParams)
    duration: float = 0.0
    marker_count: int = 0
    markers: list[MusicMarkerWwise] = field(default_factory=list)

    @classmethod
    def new(
        cls,
        nid: Hash,
        tracks: int | list[int] = None,
        markers: dict[Hash, float] = None,
        props: dict[PropID, float] = None,
        parent: int | HIRCNode = 0,
    ) -> MusicSegment:
        obj = cls(nid)

        if tracks:
            if isinstance(tracks, (int, HIRCNode)):
                tracks = [tracks]

            for track in tracks:
                obj.attach(track)

        if markers:
            for mid, pos in markers.items():
                obj.set_marker(mid, pos)

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self):
        return "https://ndahn.github.io/yonder/wwise/music/#segments-tracks"

    @property
    def parent(self) -> int:
        return self.music_node_params.node_base_params.direct_parent_id

    @parent.setter
    def parent(self, new_parent: int | HIRCNode) -> None:
        if isinstance(new_parent, HIRCNode):
            new_parent = new_parent.id
        self.music_node_params.node_base_params.direct_parent_id = new_parent

    @property
    def children(self) -> Children:
        return self.music_node_params.children

    @property
    def properties(self) -> list[PropBundle]:
        return self.music_node_params.node_base_params.node_initial_params.prop_initial_values

    @property
    def property_ranges(self) -> list[PropRangedModifier]:
        return self.music_node_params.node_base_params.node_initial_params.prop_ranged_modifiers.entries

    @property
    def rtpcs(self) -> list[RTPC]:
        return self.music_node_params.node_base_params.initial_rtpc.rtpcs

    @property
    def states(self) -> StateChunk:
        return self.music_node_params.node_base_params.state_chunk

    def attach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            if not isinstance(other, MusicTrack):
                logger.warning(
                    "Attaching a non-MusicTrack to a MusicSegment is highly unusual and may result in an invalid soundbank!"
                )

            if other.parent not in (0, self.id):
                logger.warning(
                    f"{other} is already parented to {other.parent} and will be detached"
                )
            other.parent = self.id
            other = other.id

        self.children.add(other)

    def detach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            other = other.id

        if other in self.children:
            self.children.remove(other)

    def set_marker(
        self, mid: Hash | MarkerId, pos: float, update: bool = True
    ) -> MusicMarkerWwise:
        if isinstance(mid, str):
            label = mid
            mid = calc_hash(mid)
        else:
            label = ""

        mid = int(mid)

        for marker in self.markers:
            if marker.id == mid:
                if update:
                    marker.position = pos
                else:
                    raise ValueError(f"Marker {mid} ({label}) already exists")

                return marker
        else:
            marker = MusicMarkerWwise(
                mid,
                pos,
                string_length=len(label) + 1 if label else 0,
                string=label,
            )
            self.markers.append(marker)

        return marker

    def set_markers(self, markers: dict[Hash, float]) -> None:
        """Replace all markers. Markers that existed before keep their names."""
        names = {m.id: m.string for m in self.markers if m.string}
        self.markers.clear()

        for mid, pos in markers.items():
            marker = self.set_marker(mid, pos)
            if not marker.string and marker.id in names:
                marker.string = names[marker.id]
                marker.string_length = len(marker.string) + 1

    def get_marker_pos(self, mid: Hash | MarkerId, default: float = 0.0) -> float:
        if isinstance(mid, str):
            mid = calc_hash(mid)

        mid = int(mid)

        for marker in self.markers:
            if marker.id == mid:
                return marker.position

        return default

    def remove_marker(self, mid: Hash, missing_ok: bool = True) -> None:
        if isinstance(mid, str):
            mid = calc_hash(mid)

        for idx, marker in enumerate(self.markers):
            if marker.id == mid:
                self.markers.pop(idx)
                return

        if not missing_ok:
            raise ValueError(f"Marker {mid} not found")

    def _get_play_duration(self, ctx: PlayContext) -> float:
        if self.duration > 0:
            return self.duration

        # New segments have no duration yet, use their tracks instead
        tracks = [ctx.bank.get(cid) for cid in self.children.items]
        return max((t.duration for t in tracks if hasattr(t, "duration")), default=0.0)

    def _get_clock_freq(self, ctx: PlayContext) -> float:
        # The clock runs once per segment. Without a duration it never completes,
        # so the segment plays until stopped
        duration = self._get_play_duration(ctx)
        return 1000 / duration if duration > 0 else 0.0

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.PyoObject:
        ctx = my_pyo.ctx
        out = []

        for child_id in self.children.items:
            child = ctx.bank.get(child_id)
            if child:
                out.append(child.pyo(ctx).output)

        my_pyo.cache["clock"] = pyo.Phasor(self._get_clock_freq(ctx)).stop()
        if out:
            return sum(out)

        return pyo.Sig(0)

    def play(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        ctx = my_pyo.ctx

        for _, ref in self.get_references():
            node = ctx.bank.get(ref)
            if node:
                node.play(ctx)

        # segments have a fixed duration independent from their tracks' duration
        clock: pyo.Phasor = my_pyo.cache["clock"]
        clock.freq = self._get_clock_freq(ctx)
        # Without a reset the clock would continue from where it stopped, the
        # phase is only an offset
        clock.reset()
        clock.phase = my_pyo.cache.get("pause_time", 0.0)

        # Registered once and kept. A trigger created from within the end
        # callback would see the clock's last buffer and fire right away
        if not my_pyo.cache.get("end_trigger"):
            my_pyo.cache["end_trigger"] = self.register_end_trigger(
                ctx, self._on_segment_end, max_triggers=0, fire_on_loop=True
            )

        clock.play()
        my_pyo.play()

    def _on_segment_end(self, ctx: PlayContext) -> None:
        # TODO this will probably cause a gap, but we'll have to change the
        # source/control design to fix this
        my_pyo = self.pyo_state()
        if not my_pyo.playing:
            return

        loop = ctx.properties.get(PropID.Loop) is not None
        if not loop:
            # Our own stop would also stop the clock, hiding the end from any
            # other trigger in this buffer. It keeps running until the next play
            super().stop(ctx)
            my_pyo.cache["pause_time"] = 0.0

        # A looping segment's clock wraps around by itself, only the tracks
        # have to start over
        for child_id in self.children.items:
            child = ctx.bank.get(child_id)
            if child and hasattr(child, "seek"):
                child.seek(ctx, 0)
                if loop:
                    child.play(ctx)

    def stop(self, ctx: PlayContext) -> None:
        if not self.is_pyo_initialized():
            return

        super().stop(ctx)

        my_pyo = self.pyo_state()
        clock: pyo.Phasor = my_pyo.cache["clock"]
        my_pyo.cache["pause_time"] = clock.get()
        clock.stop()

    def register_end_trigger(
        self,
        ctx: PlayContext,
        callback: Callable[[PlayContext], None],
        before: float = 0,
        max_triggers: int = 1,
        fire_on_loop: bool = False,
    ) -> bool:
        my_pyo = self.pyo_state()
        if not my_pyo:
            return False

        ctx = my_pyo.ctx
        cb_objects: list[pyo.PyoObject] = []
        num_trig = 0

        def on_trigger() -> None:
            nonlocal num_trig

            # Our context may have changed since the trigger was registered
            state = self.pyo_state()
            if not state:
                return

            # A looping segment restarts instead of ending, only our loop
            # handler still needs the trigger
            ctx = state.ctx
            if not fire_on_loop and ctx.properties.get(PropID.Loop) is not None:
                return

            callback(ctx)
            num_trig += 1

            # Cleanup the trigger objects if we've been triggered enough times
            if max_triggers > 0 and num_trig >= max_triggers:
                state = self.pyo_state()
                storage = state.cache.get("triggers", {}) if state else {}

                # Dropping the objects while the server processes them would
                # skip other objects for a buffer, e.g. the next end trigger
                retire(storage.pop(storage_key, []))

        # Trigger when this segment is only x seconds away from its end
        clock: pyo.Phasor = my_pyo.cache["clock"]
        duration = self._get_play_duration(ctx) / 1000
        if duration > 0:
            # The clock wraps around before reaching 1, and thresholds right at
            # the end may never be crossed. Callbacks only run at the end of a
            # buffer anyway, so the last buffer is the end
            last_buffer = clock.getBufferSize() / clock.getSamplingRate()
            th = min(duration - abs(before), duration - last_buffer) / duration
        else:
            th = 1.0

        trigger_signal = pyo.Thresh(clock, threshold=th)
        cb_objects.append(trigger_signal)
        cb_objects.append(pyo.TrigFunc(trigger_signal, on_trigger))

        storage: dict = my_pyo.cache.setdefault("triggers", {})
        storage_key = max(storage.keys(), default=-1) + 1
        storage[storage_key] = cb_objects

        return True
