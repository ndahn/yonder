from typing import Any, Callable, ClassVar
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.util import logger
from yonder.enums import RandomSequenceMode
from yonder.types import (
    HIRCNode,
    MusicRandomSequenceContainer,
    MusicSegment,
    PlaylistTreeItem,
)
from yonder.gui.localization import μ
from yonder.gui.designer.graph_designer_node import (
    GraphDesignerNode,
    can_reference,
    update_children,
)
from yonder.gui.widgets import add_music_playlist_editor


class MRSCNode(GraphDesignerNode):
    """A MusicRandomSequenceContainer, for playing a complex playlist of music pieces."""

    node_type: ClassVar[type[HIRCNode]] = MusicRandomSequenceContainer
    label: ClassVar[str] = "MusicRandomSequenceContainer"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Event")
    outputs: ClassVar[tuple[str, ...]] = ("Item 0",)

    def __init__(self, bnk: Soundbank, nid: str | int = 0, *, num_items: int = 1):
        super().__init__(bnk, nid)

        default_tree = PlaylistTreeItem.new()
        for _ in range(num_items):
            default_tree.children.append(
                PlaylistTreeItem.new(RandomSequenceMode.Inherit, parent=default_tree)
            )

        self.playlist: PlaylistTreeItem = default_tree
        self._playlist_editor: add_music_playlist_editor = None

    @classmethod
    def from_node(
        cls, bnk: Soundbank, node: MusicRandomSequenceContainer
    ) -> "MRSCNode":
        ret = super().from_node(bnk, node)
        if node.playlist_items:
            items = deepcopy(node.playlist_items)
            ret.playlist = PlaylistTreeItem.from_playlist(items)

        return ret

    def load_links(
        self, bnk: Soundbank, node: MusicRandomSequenceContainer, link: Callable
    ) -> None:
        for leaf in self.playlist.leaves():
            if leaf.item.segment_id:
                label = self._playlist_editor.get_playlist_item_label(leaf.item)
                if not link(label, leaf.item.segment_id):
                    self._kept.append(leaf.item.segment_id)

    def build(self, parent: str | int, pos: tuple[float, float] = None) -> None:
        super().build(parent, pos)
        self._on_playlist_changed(self.node_tag, self.playlist, None)

    def build_body(self) -> None:
        with dpg.tree_node(label=µ("Playlist"), span_text_width=True):
            self._playlist_editor = add_music_playlist_editor(
                self.playlist, self._on_playlist_changed, compact=True
            )

    def link_valid(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is self:
            # A playlist only ever refers to segments
            return (
                output.startswith("Item")
                and target.node_type is MusicSegment
                and input == "Playback"
            )

        # Either a parent container plays us, or an action targets us
        return can_reference(source.node_type, target.node_type)

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if self.playlist.item.ers_type_enum == RandomSequenceMode.Inherit:
            return µ("Playlist root cannot have mode 'Inherit'")

        if not self.source_id and not (
            input_map.get("Playback") or input_map.get("Event")
        ):
            # The root of a music hierarchy has no parent, so it has to be
            # driven by an event instead
            return µ("Not connected to a parent or an event")

        if self._children_missing(output_map):
            logger.warning(µ("No segments connected"))

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> MusicRandomSequenceContainer:
        return MusicRandomSequenceContainer.new(
            self.node_id(),
            playlist=self._resolve_playlist(output_map),
            props=self.properties,
            parent=input_map.get("Playback", 0),
        )

    def update_node(
        self,
        bnk: Soundbank,
        node: MusicRandomSequenceContainer,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)
        children = list(node.children)
        before = {p.segment_id for p in node.playlist_items}

        # The playlist was loaded with all of its items' settings
        node.set_playlist(self._resolve_playlist(output_map))
        after = {p.segment_id for p in node.playlist_items}
        node.children.items = update_children(children, before, after)
        return ret

    def _resolve_playlist(self, output_map: dict[str, int]) -> PlaylistTreeItem:
        """The playlist with its leaves pointing to the segments linked to them."""
        playlist = self.playlist.copy()
        for leaf in playlist.leaves():
            label = self._playlist_editor.get_playlist_item_label(leaf.item)
            kept = leaf.item.segment_id if leaf.item.segment_id in self._kept else 0
            leaf.item.segment_id = output_map.get(label, kept)

        return playlist

    # === DPG callbacks =================================================

    def _on_playlist_changed(
        self, sender: str, playlist: PlaylistTreeItem, user_data: Any
    ) -> None:
        self.playlist = playlist

        # One terminal per playlist leaf; dropped leaves take their link with them
        leafs = [
            self._playlist_editor.get_playlist_item_label(leaf.item)
            for leaf in playlist.leaves()
        ]
        self.sync_terminals(leafs, False)
