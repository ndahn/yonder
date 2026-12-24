from __future__ import annotations
from dataclasses import dataclass, field
from typing import ClassVar
import pyo

from yonder.hash import Hash, calc_hash
from yonder.enums import PropID
from yonder.util import logger
from yonder.audio import PlayContext, PlaybackState
from .hirc_node import HIRCNode
from .base_types import (
    NodeBaseParams,
    Children,
    PropBundle,
    PropRangedModifier,
    SwitchPackage,
    SwitchNodeParams,
    RTPC,
    StateChunk,
)
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(repr=False, eq=False)
class SwitchContainer(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    body_type: ClassVar[int] = 6
    node_base_params: NodeBaseParams = field(default_factory=NodeBaseParams)
    group_type: int = 0
    group_id: int = 0
    default_switch: int = 0
    continuous_validation: int = 0
    children: Children = field(default_factory=Children)
    switch_group_count: int = 0
    switch_groups: list[SwitchPackage] = field(default_factory=list)
    switch_param_count: int = 0
    switch_params: list[SwitchNodeParams] = field(default_factory=list)

    @classmethod
    def new(
        cls,
        nid: Hash,
        switch_group: str | int = 0,
        switch_states: dict[str | int, int | HIRCNode | list[int | HIRCNode]] = None,
        default_state: str | int = None,
        props: dict[PropID, float] = None,
        xfade: float | tuple[float, float] = 0.0,
        parent: int | HIRCNode = 0,
    ) -> SwitchContainer:
        """Create a switch container.

        Parameters
        ----------
        nid : Hash
            ID of the new node.
        switch_group : str | int, optional
            The switch group deciding which nodes to play.
        switch_states : dict[str | int, int | HIRCNode | list[int | HIRCNode]], optional
            The nodes to play for each switch value.
        default_state : str | int, optional
            The switch value to use when the switch group is not set.
        props : dict[PropID, float], optional
            Initial properties.
        xfade : float | tuple[float, float], default=0.0
            Fade out and fade in time in seconds when switching between nodes.
        parent : int | HIRCNode, default=0
            The parent node.
        """
        obj = cls(nid)
        obj.group_id = calc_hash(switch_group or 0)
        obj.default_switch = calc_hash(default_state or 0)

        for state, nodes in (switch_states or {}).items():
            if isinstance(nodes, (int, HIRCNode)):
                nodes = [nodes]

            for node in nodes:
                obj.attach(node, state)

        if isinstance(xfade, (int, float)):
            xfade = (xfade, xfade)

        for params in obj.switch_params:
            params.fade_out_time = int(xfade[0] * 1000)
            params.fade_in_time = int(xfade[1] * 1000)

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self) -> str:
        return "https://ndahn.github.io/yonder/wwise/sounds/#switch-container"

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

    def get_nodes_for_switch(self, switch_state: str | int) -> list[int]:
        switch_state = calc_hash(switch_state)

        for group in self.switch_groups:
            if group.switch_id == switch_state:
                return group.nodes

        return []

    def attach(self, other: int | HIRCNode, switch: str | int = None) -> None:
        if isinstance(other, HIRCNode):
            if other.parent not in (0, self.id):
                logger.warning(
                    f"{other} is already parented to {other.parent} and will be detached"
                )
            other.parent = self.id
            other = other.id

        if switch is None:
            switch = self.default_switch

        switch = calc_hash(switch)
        for group in self.switch_groups:
            if group.switch_id == switch:
                if other not in group.nodes:
                    group.nodes.append(other)

                break
        else:
            self.switch_groups.append(SwitchPackage(switch, 1, [other]))

        # Vanilla banks have one entry per child
        if not any(p.node_id == other for p in self.switch_params):
            self.switch_params.append(SwitchNodeParams(other))

        self.children.add(other)

    def set_switch_nodes(self, switch: str | int, nodes: list[int | HIRCNode]) -> None:
        """Replace the nodes played for a switch value. New nodes are attached, removed
        nodes stay children of this container, like unassigned children in Wwise."""
        switch = calc_hash(switch)
        for group in self.switch_groups:
            if group.switch_id == switch:
                group.nodes.clear()

        for node in nodes:
            self.attach(node, switch)

    def detach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            other = other.id

        for group in self.switch_groups:
            if other in group.nodes:
                group.nodes.remove(other)

        self.switch_params = [p for p in self.switch_params if p.node_id != other]

        if other in self.children:
            self.children.remove(other)

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.PyoObject:
        # Faders have as many channels as their first input
        fader = pyo.InputFader(pyo.Sig([0, 0]))
        my_pyo.cache["fader"] = fader
        return pyo.Sig(fader)

    def play(self, ctx: PlayContext) -> None:
        if not self.switch_groups:
            return

        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        self.update_playback(ctx)
        my_pyo.play()

    def update_playback(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        ctx = my_pyo.ctx
        fader: pyo.InputFader = my_pyo.cache["fader"]

        switch_state = ctx.states.get(self.group_id, self.default_switch)

        # Make sure the nodes can update their state even if we have nothing to do
        node_ids = self.get_nodes_for_switch(switch_state)
        nodes: list[HIRCNode] = []
        for nid in node_ids:
            n = ctx.bank.get(nid)
            if n:
                n.play(ctx)
                n.update_playback(ctx)
                nodes.append(n)

        active_switch = my_pyo.cache.get("active_switch")
        if switch_state == active_switch:
            # Switch already active, nothing to do
            return

        # Setup the new input signal source
        if not nodes:
            input_sig = pyo.Sig(0)
        elif len(nodes) == 1:
            input_sig = nodes[0].pyo(ctx).output
        else:
            mixer = pyo.Mixer(outs=1, chnls=2)
            for n in nodes:
                mixer.addInput(n.id, n.pyo(ctx).output)
                mixer.setAmp(n.id, 0, 1)

            # Its outputs are plain streams, mix() would sum up the channels
            input_sig = pyo.Sig(mixer[0])
            my_pyo.cache["mixer"] = mixer

        # Per-node fading seems excessive for yonder, and fromsoft rarely uses it anyways
        xfade = 50
        for nid in node_ids:
            for params in self.switch_params:
                if nid == params.node_id:
                    xfade = max((params.fade_out_time, params.fade_in_time, xfade))

        xfade /= 1000
        fader.setInput(input_sig, xfade)

        # Cleanup old inputs; wait for the fader to finish
        if active_switch is not None:
            old_ids = self.get_nodes_for_switch(active_switch)
            for oid in old_ids:
                if oid not in node_ids:
                    n = ctx.bank.get(oid)
                    if n:
                        n.release_pyo(ctx, xfade + 0.1)

        my_pyo.cache["input_sig"] = input_sig
        my_pyo.cache["active_switch"] = switch_state

        super().update_playback(ctx)
