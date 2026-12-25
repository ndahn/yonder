from __future__ import annotations
from typing import Callable, ClassVar
import random
from dataclasses import dataclass, field
import pyo

from yonder.hash import Hash
from yonder.enums import PropID, RandomMode, PlaybackMode, TransitionMode
from yonder.util import logger
from yonder.audio import PlayContext, PlaybackState
from .hirc_node import HIRCNode
from .base_types import (
    NodeBaseParams,
    Children,
    PropBundle,
    PropRangedModifier,
    Playlist,
    PlaylistItem,
    RTPC,
    StateChunk,
)
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(repr=False, eq=False)
class RandomSequenceContainer(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    body_type: ClassVar[int] = 5
    node_base_params: NodeBaseParams = field(default_factory=NodeBaseParams)
    loop_count: int = 1
    loop_mod_min: int = 0
    loop_mod_max: int = 0
    transition_time: float = 1000.0
    transition_time_mod_min: float = 0.0
    transition_time_mod_max: float = 0.0
    avoid_repeat_count: int = 1
    transition_mode: int = 0
    random_mode: int = 0
    mode: int = 0
    flags: int = 18
    children: Children = field(default_factory=Children)
    playlist: Playlist = field(default_factory=Playlist)

    @classmethod
    def new(
        cls,
        nid: Hash,
        nodes: int | list[int] = None,
        playback_mode: PlaybackMode = PlaybackMode.Random,
        random_mode: RandomMode = RandomMode.Standard,
        loop_count: int = 1,
        avoid_repeat_count: int = 0,
        props: dict[PropID, float] = None,
        parent: int | HIRCNode = 0,
    ) -> RandomSequenceContainer:
        obj = cls(
            nid,
            mode=playback_mode.value,
            random_mode=random_mode.value,
            loop_count=loop_count,
            avoid_repeat_count=avoid_repeat_count,
        )

        if nodes:
            if isinstance(nodes, (int, HIRCNode)):
                nodes = [nodes]

            for node in nodes:
                obj.add_playlist_item(node)

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self) -> str:
        return "https://ndahn.github.io/yonder/wwise/sounds/#random-sequence-container"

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

    def add_playlist_item(self, child_id: int | HIRCNode) -> None:
        if isinstance(child_id, HIRCNode):
            child_id = child_id.id

        child_id = int(child_id)
        self.children.add(child_id)
        self.playlist.add(PlaylistItem(child_id))

    def pick_next_child(self) -> tuple[int, PlaylistItem]:
        """Pick the next playlist item according to the playback and random modes. Like in wwise, what was picked before is remembered across plays."""
        count = len(self.playlist)
        # Not dataclass fields, so they are not serialized
        history: list[int] = self.__dict__.setdefault("_pick_history", [])
        pool: list[int] = self.__dict__.setdefault("_shuffle_pool", [])

        if self.mode_enum == PlaybackMode.Sequence:
            idx = (history[-1] + 1) % count if history else 0
        else:
            candidates = list(range(count))
            if self.random_mode_enum == RandomMode.Shuffle:
                # Every item is picked once before any of them repeats
                if not pool:
                    pool.extend(candidates)
                candidates = list(pool)

            # Avoid the most recent picks as long as there is something left
            recent = (
                history[-self.avoid_repeat_count :] if self.avoid_repeat_count else []
            )
            candidates = [i for i in candidates if i not in recent] or candidates

            weights = [self.playlist[i].weight for i in candidates]
            if sum(weights) <= 0:
                weights = None
            idx = random.choices(candidates, weights)[0]

            if idx in pool:
                pool.remove(idx)

        history.append(idx)
        del history[:-count]
        return (idx, self.playlist[idx])

    def attach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            if other.parent not in (0, self.id):
                logger.warning(
                    f"{other} is already parented to {other.parent} and will be detached"
                )
            other.parent = self.id
            other = other.id

        self.add_playlist_item(other)

    def detach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            other = other.id

        if other in self.children:
            self.children.remove(other)

            indices = []
            for idx, item in enumerate(self.playlist):
                if item.play_id == other:
                    indices.append(idx)

            for idx in reversed(indices):
                self.playlist.pop(idx)

    @property
    def mode_enum(self) -> PlaybackMode:
        return PlaybackMode(self.mode)

    @property
    def random_mode_enum(self) -> RandomMode:
        return RandomMode(self.random_mode)

    @property
    def continuous(self) -> bool:
        """Continuous containers play through their playlist by themselves, step containers play one item each time they are played."""
        # Bit 3 of the flags, see AkRanSeqCntr in wwiser
        return bool(self.flags & 0x08)

    @continuous.setter
    def continuous(self, continuous: bool) -> None:
        if continuous:
            self.flags |= 0x08
        else:
            self.flags &= ~0x08

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.InputFader:
        # Faders have as many channels as their first input
        fader = pyo.InputFader(pyo.Sig([0, 0]))
        my_pyo.cache["fader"] = fader
        return pyo.Sig(fader)

    def play(self, ctx: PlayContext, force_playlist_idx: int = -1) -> None:
        if not self.playlist:
            return

        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        # Continuous containers pick once per playlist item and loop, a loop
        # count of 0 means forever
        if not self.continuous:
            picks = 1
        elif self.loop_count > 0:
            picks = len(self.playlist) * self.loop_count
        else:
            picks = None

        # Triggers armed by an earlier play must not advance this one
        epoch = my_pyo.cache.get("epoch", 0) + 1
        my_pyo.cache.update(epoch=epoch, picks=picks, end_callbacks=[])
        my_pyo.play()
        self._play_next(epoch, force_playlist_idx)

    def _get_xfade(self, ctx: PlayContext) -> float:
        if self.continuous:
            # Only crossfades overlap the items, other transitions are played
            # as if there was none
            crossfades = (TransitionMode.CrossFadeAmp, TransitionMode.CrossFadePower)
            if self.transition_mode in crossfades:
                return self.transition_time / 1000
            return 0.0

        fades = [
            ctx.properties.get(PropID.FadeOutTime, 0.0),
            ctx.properties.get(PropID.FadeInTime, 0.0),
            50,
        ]
        return max(fades) / 1000

    def _play_next(self, epoch: int, force_playlist_idx: int = -1) -> None:
        my_pyo = self.pyo_state()
        if not my_pyo or not my_pyo.playing or my_pyo.cache["epoch"] != epoch:
            return

        ctx = my_pyo.ctx
        prev_node: HIRCNode = ctx.bank.get(my_pyo.cache.get("prev_node", -1))
        picks = my_pyo.cache["picks"]

        if picks == 0:

            def finish() -> None:
                for cb in my_pyo.cache.pop("end_callbacks", []):
                    cb(my_pyo.ctx)

            # We get here shortly before the last item ends
            if not prev_node or not prev_node.register_end_trigger(
                ctx, lambda _: finish()
            ):
                finish()
            return

        if picks is not None:
            my_pyo.cache["picks"] = picks - 1

        if force_playlist_idx >= 0:
            playlist_item = self.playlist[force_playlist_idx]
        else:
            _, playlist_item = self.pick_next_child()

        child = ctx.bank.get(playlist_item.play_id)
        xfade = self._get_xfade(ctx)
        if child and child is prev_node and child.is_playing():
            # A node can't crossfade into itself, it starts over once it ended
            child.register_end_trigger(
                ctx, lambda _: self._enter_child(epoch, child, 0.0)
            )
        else:
            self._enter_child(epoch, child, xfade)

    def _enter_child(self, epoch: int, child: HIRCNode, xfade: float) -> None:
        my_pyo = self.pyo_state()
        if not my_pyo or my_pyo.cache["epoch"] != epoch:
            return

        ctx = my_pyo.ctx
        fader: pyo.InputFader = my_pyo.cache["fader"]
        prev_node: HIRCNode = ctx.bank.get(my_pyo.cache.get("prev_node", -1))
        # A fade time of 0 would click
        fade_time = max(xfade, 0.005)

        if child:
            child.play(ctx)
            fader.setInput(child.pyo_state().output, fade_time)
            my_pyo.cache["prev_node"] = child.id

            if self.continuous:
                # Move on early enough for the next item to fade in
                child.register_end_trigger(ctx, lambda _: self._play_next(epoch), xfade)
        else:
            fader.setInput(pyo.Sig(0), fade_time)

        # Don't kill the voice we just started
        if prev_node and prev_node != child:
            prev_node.release_pyo(ctx, xfade + 0.1)

    def register_end_trigger(
        self,
        ctx: PlayContext,
        callback: Callable[[PlayContext], None],
        before: float = 0,
        max_triggers: int = 1,
    ) -> bool:
        """Continuous containers move on to their next item when one ends, so external callbacks only fire once they ran out of items. Infinite loops never fire; `before` and `max_triggers` are ignored for them."""
        if not self.continuous:
            return super().register_end_trigger(ctx, callback, before, max_triggers)

        my_pyo = self.pyo_state()
        if not my_pyo or not my_pyo.playing:
            return False

        my_pyo.cache.setdefault("end_callbacks", []).append(callback)
        return True
