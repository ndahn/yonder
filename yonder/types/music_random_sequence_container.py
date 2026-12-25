from __future__ import annotations
from typing import Callable, ClassVar, Iterator
from copy import deepcopy
from dataclasses import dataclass, field, replace
import pyo

from yonder.hash import random_hash, Hash
from yonder.enums import PropID, RandomSequenceMode
from yonder.util import logger
from yonder.audio import PlayContext, PlaybackState
from yonder.audio.mrsc_playlist_state import PlaylistState
from .hirc_node import HIRCNode
from .base_types import (
    MusicRanSeqPlaylistItem,
    MusicTransNodeParams,
    PropBundle,
    PropRangedModifier,
    Children,
    MusicTransitionRule,
    RTPC,
    StateChunk,
)
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(eq=False)
class PlaylistTreeItem:
    """A playlist item together with its place in the playlist tree.

    Wwise stores a MusicRandomSequenceContainer's playlist as a flat, pre-order
    list where every item declares how many children follow it. This class is
    the same data as an actual tree, which is far easier to edit and to walk
    during playback. Nodes are compared by identity, so they can be used as
    dictionary keys.
    """

    item: MusicRanSeqPlaylistItem
    parent: PlaylistTreeItem = None
    children: list[PlaylistTreeItem] = field(default_factory=list)

    @classmethod
    def new(
        cls,
        ers_type: RandomSequenceMode = RandomSequenceMode.ContinuousSequence,
        parent: PlaylistTreeItem = None,
        children: list[PlaylistTreeItem] = None,
    ) -> PlaylistTreeItem:
        return cls(
            MusicRanSeqPlaylistItem(0, random_hash(), ers_type=ers_type.value),
            parent=parent,
            children=children or [],
        )

    @classmethod
    def from_playlist(cls, playlist: list[MusicRanSeqPlaylistItem]) -> PlaylistTreeItem:
        """flat list -> tree (recursive descent)"""
        if not playlist:
            raise ValueError("Cannot build a playlist tree from an empty playlist")

        it = iter(playlist)

        def take(parent: PlaylistTreeItem) -> PlaylistTreeItem:
            node = cls(replace(next(it)), parent)
            # Each node is immediately followed by its entire subtree. Once this returns the
            # iterator will have advanced to the next node belonging to us.
            node.children = [take(node) for _ in range(node.item.child_count)]
            return node

        return take(None)

    def to_wwise_playlist(self) -> list[MusicRanSeqPlaylistItem]:
        """tree -> flat list (pre-order), child_count rebuilt from the tree"""

        def flatten(node: PlaylistTreeItem) -> list[MusicRanSeqPlaylistItem]:
            node.item.child_count = len(node.children)
            out = [node.item]
            for c in node.children:
                out += flatten(c)
            return out

        return flatten(self)

    def copy(self) -> PlaylistTreeItem:
        return deepcopy(self)

    def is_leaf(self) -> bool:
        return not self.children

    def walk(self) -> Iterator[PlaylistTreeItem]:
        """This node and its entire subtree, in pre-order."""
        yield self
        for child in self.children:
            yield from child.walk()

    def leaves(self) -> Iterator[PlaylistTreeItem]:
        """The nodes of this subtree that actually reference a segment."""
        return (n for n in self.walk() if n.is_leaf())

    def ancestors(self) -> Iterator[PlaylistTreeItem]:
        """This node's parents, closest first."""
        node = self.parent
        while node:
            yield node
            node = node.parent

    @property
    def ers_type(self) -> RandomSequenceMode:
        """The item's playback mode, resolving `Inherit` against its ancestors."""
        for node in (self, *self.ancestors()):
            if node.item.ers_type_enum != RandomSequenceMode.Inherit:
                return node.item.ers_type_enum

        return RandomSequenceMode.ContinuousSequence

    def __str__(self) -> str:
        def delve(n: PlaylistTreeItem, level: int) -> str:
            if n.is_leaf():
                s = " " * level * 2 + str(n.item.segment_id) + "\n"
            else:
                s = (
                    " " * level * 2
                    + f"{n.item.ers_type_enum.name} | {n.item.random_mode_enum.name}\n"
                )

                for child in n.children:
                    s += delve(child, level + 1)

            return s

        return delve(self, 0)


@dataclass(repr=False, eq=False)
class MusicRandomSequenceContainer(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    body_type: ClassVar[int] = 13
    music_trans_node_params: MusicTransNodeParams = field(
        default_factory=MusicTransNodeParams
    )
    playlist_item_count: int = 0
    playlist_items: list[MusicRanSeqPlaylistItem] = field(default_factory=list)

    @classmethod
    def new(
        cls,
        nid: Hash,
        playlist: PlaylistTreeItem = None,
        props: dict[PropID, float] = None,
        parent: int | HIRCNode = 0,
    ) -> MusicRandomSequenceContainer:
        items = playlist.to_wwise_playlist() if playlist else []

        obj = cls(nid, playlist_items=items)

        obj.music_trans_node_params.music_node_params.children.items = [
            p.segment_id for p in items if p.segment_id > 0
        ]

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self) -> str:
        return "https://ndahn.github.io/yonder/wwise/music/#music-random-sequence-container"

    @property
    def transition_rules(self) -> list[MusicTransitionRule]:
        return self.music_trans_node_params.transition_rules

    @property
    def parent(self) -> int:
        return self.music_trans_node_params.music_node_params.node_base_params.direct_parent_id

    @parent.setter
    def parent(self, new_parent: int | HIRCNode) -> None:
        if isinstance(new_parent, HIRCNode):
            new_parent = new_parent.id
        self.music_trans_node_params.music_node_params.node_base_params.direct_parent_id = new_parent

    @property
    def children(self) -> Children:
        return self.music_trans_node_params.music_node_params.children

    @property
    def properties(self) -> list[PropBundle]:
        return self.music_trans_node_params.music_node_params.node_base_params.node_initial_params.prop_initial_values

    @property
    def property_ranges(self) -> list[PropRangedModifier]:
        return self.music_trans_node_params.music_node_params.node_base_params.node_initial_params.prop_ranged_modifiers.entries

    @property
    def rtpcs(self) -> list[RTPC]:
        return self.music_trans_node_params.music_node_params.node_base_params.initial_rtpc.rtpcs

    @property
    def states(self) -> StateChunk:
        return (
            self.music_trans_node_params.music_node_params.node_base_params.state_chunk
        )

    def set_playlist(self, playlist: PlaylistTreeItem) -> None:
        items = playlist.to_wwise_playlist()
        self.playlist_items = items
        self.music_trans_node_params.music_node_params.children.items = [
            p.segment_id for p in items if p.segment_id > 0
        ]

    @property
    def root_ers_type(self) -> RandomSequenceMode:
        if not self.playlist_items:
            return RandomSequenceMode.ContinuousSequence

        return self.playlist_items[0].ers_type_enum

    def get_playlist_tree(self) -> PlaylistTreeItem:
        """The playlist as an editable tree. The items are copies, use `set_playlist` to apply changes."""
        return PlaylistTreeItem.from_playlist(self.playlist_items)

    def add_playlist_item(
        self,
        playlist_item_id: int,
        segment_id: int | HIRCNode,
        weight: int = 50000,
        use_weight: bool = False,
        shuffle: bool = False,
        avoid_repeat_count: int = 0,
        loop_base: int = 0,
        ers_type: RandomSequenceMode = RandomSequenceMode.Inherit,
        parent: int | MusicRanSeqPlaylistItem = 0,
    ) -> MusicRanSeqPlaylistItem:
        """Associates a segment with this playlist for random/sequential playback. A playlist is actually a flattened tree structure where children inherit settings from their parents. Use the parent parameter to associate child items to their parents.

        Parameters
        ----------
        playlist_item_id : int
            Unique playlist item ID.
        segment_id : int | Node
            Segment node ID.
        weight : int, default=50000
            Relative weight for random selection.
        use_weight : bool, default=False
            Whether to use weight when shuffling. Always True for the first playlist item.
        avoid_repeat : int, default=0
            Number of recent items to avoid repeating.
        loop_base : int, default=0
            How many times the item plays, 0 repeats it forever.
        ers_type : RandomSequenceMode, default=RandomSequenceMode.Inherit
            Playlist playback type.
        parent : int, default=0
            Which playlist item to associate the new item with (0 - root).
        """
        if isinstance(parent, MusicRanSeqPlaylistItem):
            parent = parent.playlist_item_id

        if isinstance(segment_id, HIRCNode):
            segment_id = segment_id.id

        parent = int(parent)
        segment_id = int(segment_id)

        if len(self.playlist_items) == 0:
            if parent > 0:
                raise ValueError("parent cannot be set for first playlist item")

            if ers_type == RandomSequenceMode.Inherit:
                ers_type = RandomSequenceMode.ContinuousSequence

            use_weight = True

        new_item = MusicRanSeqPlaylistItem(
            segment_id,
            playlist_item_id,
            ers_type=ers_type.value,
            loop_base=loop_base,
            weight=weight,
            use_weight=1 if use_weight else 0,
            avoid_repeat_count=avoid_repeat_count,
            shuffle=1 if shuffle else 0,
        )

        if parent > 0:
            # Insert after parent
            for idx, item in enumerate(self.playlist_items):
                if item.playlist_item_id == parent:
                    insert_idx = idx + 1
                    parent_item = item
                    break
            else:
                raise ValueError(f"No playlist item with key {parent}")

            insert_idx += parent_item.child_count
            self.playlist_items.insert(insert_idx, new_item)
            parent_item.child_count += 1
        else:
            self.playlist_items.append(new_item)

        if segment_id > 0:
            self.children.add(segment_id)

        return new_item

    def attach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            if other.parent not in (0, self.id):
                logger.warning(
                    f"{other} is already parented to {other.parent} and will be detached"
                )
            other.parent = self.id
            other = other.id

        # The first item is the root of the playlist tree, the segments go below
        root = self.playlist_items[0] if self.playlist_items else 0
        pid = max((p.playlist_item_id for p in self.playlist_items), default=0) + 1
        self.add_playlist_item(pid, int(other), parent=root)

        logger.warning("Don't forget to adjust the new playlist item details!")

    def detach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            other = other.id

        if other in self.children:
            self.children.remove(other)

            indices = []
            for idx, item in enumerate(self.playlist_items):
                if item.segment_id == other:
                    indices.append(idx)

            for idx in reversed(indices):
                self.playlist_items.pop(idx)

    def get_references(self, true_children_only: bool = True) -> list[tuple[str, int]]:
        ret = super().get_references()

        if true_children_only:
            # Some vanilla soundbanks have leftover transition rules that will result
            # in misleading warnings and mess up our gui's tree structure
            ret = [
                (p, i)
                for p, i in ret
                if "transition_rule" not in p or i in self.children
            ]

        return ret

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.InputFader:
        # Faders have as many channels as their first input
        fader = pyo.InputFader(pyo.Sig([0, 0]))
        my_pyo.cache["fader"] = fader
        return pyo.Sig(fader)

    def play(self, ctx: PlayContext) -> None:
        if not self.playlist_items:
            return

        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        my_pyo.play()
        self._play_next()

    def _play_next(self) -> None:
        my_pyo = self.pyo_state()
        if not my_pyo or not my_pyo.playing:
            return

        ctx = my_pyo.ctx
        fader: pyo.InputFader = my_pyo.cache["fader"]

        state: PlaylistState = my_pyo.cache.get("playlist_state")
        if not state:
            playlist = self.get_playlist_tree()
            state = PlaylistState(playlist)
            my_pyo.cache["playlist_state"] = state

        item = state.current_item
        prev_node = None
        if item:
            prev_node = ctx.bank.get(item.segment_id)

        while not state.finished:
            item = state.get_next_item()
            if not item:
                break

            node = ctx.bank.get(item.segment_id)
            if node:
                # Full transition support is a bit much for yonder, but we can do crossfades
                # TODO crossfade curves if we want to be fancy
                rule = self.music_trans_node_params.get_transition_rule(prev_node, node)
                xfade = (
                    max(
                        [
                            rule.source_transition_rule.transition_time,
                            rule.destination_transition_rule.transition_time,
                            50,
                        ]
                    )
                    / 1000
                )

                # TODO Not respecting Step modes, but should be fine for now
                if node is prev_node:
                    # A segment can't crossfade into itself, it starts over once
                    # it has ended
                    node.register_end_trigger(
                        ctx, lambda _: self._enter_segment(node, xfade)
                    )
                else:
                    self._enter_segment(node, xfade)
                    # Wait for the fader to finish
                    if prev_node:
                        prev_node.release_pyo(ctx, xfade + 0.1)

                break
            else:
                logger.warning(f"Segment {item.segment_id} not found, skipping")

        if state.finished:

            def finish() -> None:
                fader.setInput(pyo.Sig(0))
                for cb in my_pyo.cache.pop("end_callbacks", []):
                    cb(my_pyo.ctx)

            # We get here shortly before the last segment ends
            if not prev_node or not prev_node.register_end_trigger(
                ctx, lambda _: finish()
            ):
                finish()

    def _enter_segment(self, node: HIRCNode, xfade: float) -> None:
        my_pyo = self.pyo_state()
        node.play(my_pyo.ctx)
        # Segments only have something to trigger on once they are playing.
        # Their triggers pass the segment's context, we keep using ours
        node.register_end_trigger(my_pyo.ctx, lambda _: self._play_next(), xfade, 1)
        my_pyo.cache["fader"].setInput(node.pyo_state().output, xfade)

    def register_end_trigger(
        self,
        ctx: PlayContext,
        callback: Callable[[PlayContext], None],
        before: float = 0,
        max_triggers: int = 1,
    ) -> bool:
        """The playlist advances through its segments on its own, so external callbacks only fire once the playlist is exhausted. Infinite playlists never fire; `before` and `max_triggers` are ignored."""
        my_pyo = self.pyo_state()
        if not my_pyo or not my_pyo.playing:
            return False

        my_pyo.cache.setdefault("end_callbacks", []).append(callback)
        return True
