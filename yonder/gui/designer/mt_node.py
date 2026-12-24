from typing import Any, ClassVar
from dataclasses import dataclass
from pathlib import Path
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.types import HIRCNode, MusicTrack
from yonder.types.base_types import BankSourceData, TrackSrcInfo
from yonder.enums import SourceType
from yonder.wem import get_wem_metadata
from yonder.gui import μ
from yonder.gui.helpers import get_sound_path
from yonder.gui.widgets import add_generic_widget
from yonder.gui.designer.graph_designer_node import (
    GraphDesignerNode,
    add_audio,
    get_audio_duration,
)


@dataclass
class TrackSource:
    """A clip on the timeline of a music track. Times are in ms like Wwise's.

    `play_at` is where the untrimmed source starts, `begin_trim` (>= 0) and
    `end_trim` (<= 0) cut away its head and tail.
    """

    path: Path = None
    play_at: float = 0.0
    begin_trim: float = 0.0
    end_trim: float = 0.0
    # Of the whole file, in seconds
    duration: float = 0.0
    # Where the source sits in the loaded track and the wem it had, if loaded
    index: int = None
    loaded_path: Path = None

    @property
    def end(self) -> float:
        """Where the audible part ends on the timeline, in seconds."""
        return (self.play_at + self.end_trim) / 1000 + self.duration


class MTNode(GraphDesignerNode):
    """A MusicTrack that plays back one or more longer audio pieces."""

    node_type: ClassVar[type[HIRCNode]] = MusicTrack
    label: ClassVar[str] = "MusicTrack"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Effect0")
    outputs: ClassVar[tuple[str, ...]] = ()

    def __init__(
        self,
        bnk: Soundbank,
        nid: str | int = 0,
        *,
        wem_path: Path = None,
    ):
        super().__init__(bnk, nid)

        self.sources: list[TrackSource] = [
            TrackSource(wem_path, duration=get_audio_duration(wem_path))
        ]
        self._segment: GraphDesignerNode = None

    @classmethod
    def from_node(cls, bnk: Soundbank, node: MusicTrack) -> "MTNode":
        ret = super().from_node(bnk, node)
        ret.sources = []

        for idx, source in enumerate(node.sources):
            sid = source.media_information.source_id
            # Each source is placed by the first playlist entry playing it
            clip = next(
                (p for p in node.playlist if p.source_id == sid), TrackSrcInfo()
            )
            path = get_sound_path(bnk, sid, source.source_type)
            ret.sources.append(
                TrackSource(
                    path,
                    clip.play_at,
                    clip.begin_trim_offset,
                    clip.end_trim_offset,
                    get_audio_duration(path),
                    idx,
                    path,
                )
            )

        return ret

    @property
    def duration(self) -> float:
        """Where the last source ends, in seconds."""
        return max((s.end for s in self.sources if s.path), default=0.0)

    def build_body(self) -> None:
        dpg.add_group(tag=self._wtag("sources"))
        self._build_sources()
        dpg.add_button(
            label=µ("+ Source", "button"),
            small=True,
            callback=self._on_add_source,
            tag=self._wtag("add_source"),
        )

    def _build_sources(self) -> None:
        group = self._wtag("sources")
        dpg.delete_item(group, children_only=True)

        for idx, source in enumerate(self.sources):
            with dpg.group(horizontal=True, parent=group):
                add_generic_widget(
                    Path,
                    None,
                    self._on_wem_path_changed,
                    default=source.path,
                    filetypes={
                        µ("Audio Files (.wav, .wem)", "filetypes"): ["*.wav", "*.wem"],
                        µ("Wave (.wav)", "filetypes"): "*.wav",
                        µ("WEM (.wem)", "filetypes"): "*.wem",
                    },
                    filename_only=True,
                    width=self.body_width - 25,
                    user_data=idx,
                )
                dpg.add_button(
                    label="x",
                    small=True,
                    enabled=len(self.sources) > 1,
                    callback=self._on_remove_source,
                    user_data=idx,
                )

    def on_connections_changed(
        self,
        inputs: dict[str, GraphDesignerNode],
        outputs: dict[str, GraphDesignerNode],
    ) -> None:
        self._segment = inputs.get("Playback")

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        # Loaded sources are kept even if their wem can't be found
        if any(not s.path and s.index is None for s in self.sources):
            return µ("No wem selected")

        if self._playback_missing(input_map):
            return µ("Playback not connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> MusicTrack:
        # TODO effects
        track = MusicTrack.new(
            self.node_id(),
            props=self.properties,
            parent=input_map.get("Playback", 0),
        )
        self._add_sources(bnk, track, self.sources)
        return track

    def update_node(
        self,
        bnk: Soundbank,
        node: MusicTrack,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)

        kept = [s for s in self.sources if s.index is not None]
        playlist = list(node.playlist)
        sources = [node.sources[s.index] for s in kept]
        removed = {
            s.media_information.source_id for s in node.sources if s not in sources
        }

        # Clip automations refer to playlist entries by index. Clips without a
        # source post an event instead and stay.
        new_index = {}
        node.playlist = []
        for idx, clip in enumerate(playlist):
            if clip.source_id not in removed:
                new_index[idx] = len(node.playlist)
                node.playlist.append(clip)

        node.clip_items = [c for c in node.clip_items if c.clip_index in new_index]
        for clip in node.clip_items:
            clip.clip_index = new_index[clip.clip_index]

        node.sources = sources
        for source, entry in zip(sources, kept):
            if entry.path and entry.path != entry.loaded_path:
                self._replace_wem(bnk, node, source, entry.path)

            self._place(node, source.media_information.source_id, entry)

        self._add_sources(bnk, node, [s for s in self.sources if s.index is None])
        return ret

    # === Helpers =======================================================

    def _add_sources(
        self, bnk: Soundbank, track: MusicTrack, sources: list[TrackSource]
    ) -> None:
        for entry in sources:
            wem = add_audio(bnk, entry.path, SourceType.Streaming)
            track.add_source_from_wem(wem, source_type=SourceType.Streaming)
            self._place(track, int(wem.stem), entry)

    @staticmethod
    def _place(track: MusicTrack, source_id: int, entry: TrackSource) -> None:
        clip = next((p for p in track.playlist if p.source_id == source_id), None)
        if clip is None:
            # A source that nothing plays
            return

        clip.play_at = entry.play_at
        clip.begin_trim_offset = entry.begin_trim
        clip.end_trim_offset = entry.end_trim

    @staticmethod
    def _replace_wem(
        bnk: Soundbank, track: MusicTrack, source: BankSourceData, path: Path
    ) -> None:
        old_id = source.media_information.source_id
        wem = add_audio(bnk, path, source.source_type)
        meta = get_wem_metadata(wem)

        # Same as MusicTrack.set_source, but for every clip playing the source
        source.media_information.source_id = int(wem.stem)
        source.media_information.in_memory_media_size = meta["filesize"]
        for clip in track.playlist:
            if clip.source_id == old_id:
                clip.source_id = int(wem.stem)
                clip.source_duration = meta["duration"] * 1000

    def _notify_segment(self) -> None:
        # Segments show the length of their longest track
        if hasattr(self._segment, "update_duration"):
            self._segment.update_duration()

    # === DPG callbacks =================================================

    def _on_wem_path_changed(self, sender: str, wem_path: Path, idx: int) -> None:
        source = self.sources[idx or 0]
        source.path = wem_path
        source.duration = get_audio_duration(wem_path)
        self._notify_segment()

    def _on_add_source(self) -> None:
        self.sources.append(TrackSource())
        self._build_sources()

    def _on_remove_source(self, sender: str, app_data: Any, idx: int) -> None:
        del self.sources[idx]
        self._build_sources()
        self._notify_segment()
