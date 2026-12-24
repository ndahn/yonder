from typing import Callable, ClassVar
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.types import HIRCNode, MusicSegment, MusicTrack
from yonder.gui.designer.graph_designer_node import GraphDesignerNode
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
        self._output_map: dict[str, MSNode] = {}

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

        # TODO button to open track arranger

        with dpg.tree_node(label=µ("Markers"), span_text_width=True):
            add_marker_editor(self._segment, None, compact=True)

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
        if "Playback" not in input_map:
            return µ("Playback not connected")

        if not any(output_map.values()):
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

    # === DPG callbacks =================================================
