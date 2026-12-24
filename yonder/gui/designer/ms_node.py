from typing import Any, Callable, ClassVar
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.hash import Hash
from yonder.enums import MarkerId
from yonder.util import logger
from yonder.types import HIRCNode, MusicSegment, MusicTrack
from yonder.gui.designer.graph_designer_node import GraphDesignerNode
from yonder.gui.designer.mt_node import MTNode
from yonder.gui.localization import μ
from yonder.gui.widgets import add_marker_editor


class MSNode(GraphDesignerNode):
    """A MusicSegment, playing one or more music tracks."""

    node_type: ClassVar[type[HIRCNode]] = MusicSegment
    label: ClassVar[str] = "MusicSegment"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Event")
    outputs: ClassVar[tuple[str, ...]] = ("Track 0",)

    def __init__(
        self,
        bnk: Soundbank,
        nid: str | int = 0,
        *,
        switch_group: str | int = None,
    ):
        super().__init__(bnk, nid)

        # Used for editing the markers, the real node is built in make_node()
        self._segment = MusicSegment.new(nid)
        self._output_map: dict[str, GraphDesignerNode] = {}
        self._marker_editor: add_marker_editor = None
        self._arranger = None

    @classmethod
    def from_node(cls, bnk: Soundbank, node: MusicSegment) -> "MSNode":
        ret = super().from_node(bnk, node)
        ret._segment.markers = deepcopy(node.markers)
        return ret

    def load_links(self, bnk: Soundbank, node: MusicSegment, link: Callable) -> None:
        self._load_children(node.children, "Track {}", link)

    @property
    def duration(self) -> float:
        """Length of the longest connected track in seconds, tracks play in parallel."""
        return max(
            (
                n.duration
                for n in self._output_map.values()
                if n.node_type is MusicTrack
            ),
            default=0.0,
        )

    def update_duration(self) -> None:
        """Show the current duration, e.g. after a track's audio changed."""
        if dpg.does_item_exist(self._wtag("duration")):
            dpg.set_value(self._wtag("duration"), self._duration_text())

    def _duration_text(self) -> str:
        return µ("{seconds:.1f}s total").format(seconds=self.duration)

    def build_body(self) -> None:
        dpg.add_text(self._duration_text(), tag=self._wtag("duration"))
        dpg.add_button(
            label=µ("Arrange Tracks", "button"),
            callback=self._open_arranger,
            tag=self._wtag("arrange"),
        )

        with dpg.tree_node(label=µ("Markers"), span_text_width=True):
            self._marker_editor = add_marker_editor(self._segment, None, compact=True)

    def destroy(self) -> None:
        self._close_arranger()
        super().destroy()

    def on_connections_changed(
        self,
        inputs: dict[str, GraphDesignerNode],
        outputs: dict[str, GraphDesignerNode],
    ) -> None:
        # Always keep exactly one free item slot at the bottom
        items = [o for o in self.get_terminals(False) if o.startswith("Track")]
        last_used = max(
            (i for i, label in enumerate(items) if label in outputs), default=-1
        )
        wanted = last_used + 2

        for label in items[wanted:]:
            self.remove_terminal(label, False)

        for i in range(len(items), wanted):
            self.add_terminal(f"Track {i}", False)

        self._output_map = outputs
        self.update_duration()

    def link_valid(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is self:
            return (
                output.startswith("Track")
                and target.node_type is MusicTrack
                and input == "Playback"
            )

        return super().link_valid(source, output, target, input)

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if self._playback_missing(input_map):
            return µ("Playback not connected")

        if self._children_missing(output_map):
            return µ("No tracks connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> MusicSegment:
        parent = input_map.get("Playback", 0)
        tracks = [track for key, track in output_map.items() if key.startswith("Track")]

        segment = MusicSegment.new(
            self.node_id(), tracks, props=self.properties, parent=parent
        )
        # Copied as they are, so they keep their names
        segment.markers = deepcopy(self._segment.markers)
        # The tracks don't exist yet, so this can't be taken from them
        segment.duration = self.duration * 1000
        return segment

    def update_node(
        self,
        bnk: Soundbank,
        node: MusicSegment,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)
        tracks = self._linked(output_map, "Track")
        for child in set(node.children) - set(tracks) - set(self._kept):
            node.detach(child)

        for track in tracks:
            node.children.add(track)

        # The duration is kept, it usually follows the exit marker rather than
        # the tracks
        node.markers = deepcopy(self._segment.markers)
        return ret

    # === Track arranger ================================================

    def _open_arranger(self) -> None:
        """Place the clips of the linked tracks and the markers on a timeline."""
        from yonder.gui.widgets.track_arranger import AudioTrack, add_track_arranger

        tracks = [self._output_map.get(t) for t in self.get_terminals(False)]
        clips = [
            source
            for track in tracks
            if isinstance(track, MTNode)
            for source in track.sources
            if source.path
        ]
        if not clips:
            logger.warning(µ("No tracks with audio connected", "log"))
            return

        markers = {m.id: m.position for m in self._segment.markers}
        loop_start = markers.pop(int(MarkerId.LoopStart), None)
        loop_end = markers.pop(int(MarkerId.LoopEnd), None)
        loop = None
        if loop_start is not None or loop_end is not None:
            loop = (loop_start or 0.0, loop_end or 0.0)

        def on_trims_changed(
            sender: str, info: tuple[int, tuple[float, float]], user_data: Any
        ) -> None:
            idx, (begin_trim, end_trim) = info
            clips[idx].begin_trim = begin_trim
            clips[idx].end_trim = end_trim
            self.update_duration()

        def on_track_moved(
            sender: str, info: tuple[int, float], user_data: Any
        ) -> None:
            idx, pos = info
            clips[idx].play_at = pos
            self.update_duration()

        def on_loop_changed(
            sender: str, loop: tuple[float, float], user_data: Any
        ) -> None:
            self._segment.set_marker(MarkerId.LoopStart, loop[0])
            self._segment.set_marker(MarkerId.LoopEnd, loop[1])
            self._marker_editor.regenerate()

        def on_user_markers_changed(
            sender: str, markers: dict[Hash, float], user_data: Any
        ) -> None:
            # Removed and renamed markers are gone from the dict
            for marker in list(self._segment.markers):
                if marker.id not in markers and marker.id not in MarkerId:
                    self._segment.remove_marker(marker.id)

            for mid, pos in markers.items():
                self._segment.set_marker(mid, pos)

            self._marker_editor.regenerate()

        self._close_arranger()
        with dpg.window(
            label=µ("Arrange Tracks"),
            width=900,
            height=500,
            no_saved_settings=True,
            on_close=self._close_arranger,
            tag=self._wtag("arranger_window"),
        ):
            self._arranger = add_track_arranger(
                [
                    AudioTrack(
                        clip.path,
                        clip.path.stem,
                        offset=clip.play_at,
                        begin_trim=clip.begin_trim,
                        end_trim=clip.end_trim,
                    )
                    for clip in clips
                ],
                loop_points=loop,
                on_loop_changed=on_loop_changed,
                on_trims_changed=on_trims_changed,
                user_markers=markers,
                on_user_markers_changed=on_user_markers_changed,
                on_track_moved=on_track_moved,
            )

    def _close_arranger(self) -> None:
        if self._arranger:
            self._arranger.destroy()
            self._arranger = None

        if dpg.does_item_exist(self._wtag("arranger_window")):
            dpg.delete_item(self._wtag("arranger_window"))

    # === DPG callbacks =================================================
