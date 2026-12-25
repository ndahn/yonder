from __future__ import annotations
from dataclasses import dataclass, field
from typing import ClassVar
import pyo

from yonder.hash import Hash
from yonder.enums import PropID, RtpcType
from yonder.util import logger
from yonder.audio import PlayContext, PlaybackState
from yonder.audio.audiomath import eval_curve
from .hirc_node import HIRCNode
from .base_types import (
    NodeBaseParams,
    Children,
    Layer,
    AssociatedChildData,
    PropBundle,
    PropRangedModifier,
    RTPC,
    StateChunk,
    RTPCGraphPoint,
)
from .mixins import PropertyMixin, RtpcMixin, StateMixin


@dataclass(repr=False, eq=False)
class LayerContainer(StateMixin, RtpcMixin, PropertyMixin, HIRCNode):
    """Manages transitions between crossfade groups (layers), where each node in a group will get their own fade curve driven by a single RTPC."""

    body_type: ClassVar[int] = 9
    node_base_params: NodeBaseParams = field(default_factory=NodeBaseParams)
    children: Children = field(default_factory=Children)
    layer_count: int = 0
    layers: list[Layer] = field(default_factory=list)
    is_continuous_validation: int = 0

    @classmethod
    def new(
        cls,
        nid: Hash,
        layer_nodes: list[list[int]] = None,
        props: dict[PropID, float] = None,
        parent: int | HIRCNode = 0,
    ) -> LayerContainer:
        obj = cls(nid)

        if layer_nodes:
            for idx, layer in enumerate(layer_nodes):
                # TODO must layer IDs be unique across the soundbank?
                obj.add_layer(idx + 1, layer)

        if props:
            for prop, val in props.items():
                obj.set_property(prop, val)

        obj.parent = parent
        return obj

    @property
    def wwise_link(self) -> str:
        return "https://ndahn.github.io/yonder/wwise/sounds/#layer-container"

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

    def add_layer(
        self,
        layer_id: int,
        nodes: list[int | HIRCNode],
        rtpc_id: int = 0,
        rtpc_type: RtpcType = RtpcType.GameParameter,
        curves: dict[int, list[RTPCGraphPoint]] = None,
    ) -> Layer:
        """Add a blend track covering all `nodes`.

        A layer is a crossfade group, and each node in the group will get their own fade curve driven by a single RTPC. Children that merely play together don't need a layer.
        """
        if any(layer.layer_id == layer_id for layer in self.layers):
            raise ValueError(f"layer_id {layer_id} is already used")

        curves = curves or {}
        assoc = []

        for node in nodes:
            nid = node.id if isinstance(node, HIRCNode) else int(node)
            points = list(curves.get(nid, []))
            assoc.append(AssociatedChildData(nid, len(points), points))
            self.children.add(nid)

        layer = Layer(
            layer_id=layer_id,
            rtpc_id=rtpc_id,
            rtpc_type=rtpc_type,
            associated_childen_count=len(assoc),
            associated_children=assoc,
        )

        self.layers.append(layer)
        return layer

    def get_layer(self, layer_id: int) -> Layer:
        for layer in self.layers:
            if layer.layer_id == layer_id:
                return layer

        return None

    def remove_layer(self, layer_id: int) -> None:
        self.layers = [x for x in self.layers if x.layer_id != layer_id]

    def assign_layer(
        self,
        node: HIRCNode | int,
        layer_id: int,
        curve: list[RTPCGraphPoint] = None,
        exclusive: bool = False,
    ) -> Layer:
        nid = node.id if isinstance(node, HIRCNode) else int(node)

        if exclusive:
            self.remove_from_layer(nid, None)

        for layer in self.layers:
            if layer.layer_id == layer_id:
                for assoc in layer.associated_children:
                    if assoc.associated_child_id == nid:
                        break
                else:
                    assoc = AssociatedChildData(nid)
                    layer.associated_children.append(assoc)

                if curve:
                    assoc.graph_point_count = len(curve)
                    assoc.graph_points = curve

                return layer

        return self.add_layer(layer_id, [nid], curves={nid: curve} if curve else None)

    def remove_from_layer(self, node: HIRCNode | int, layer_id: int = None) -> None:
        nid = node.id if isinstance(node, HIRCNode) else int(node)

        for layer in self.layers:
            if not layer_id or layer.layer_id == layer_id:
                layer.associated_children = [
                    a for a in layer.associated_children if a.associated_child_id != nid
                ]

    def get_layers_for(self, child: HIRCNode | int) -> list[Layer]:
        if isinstance(child, HIRCNode):
            child = child.id

        if child not in self.children:
            raise ValueError(f"{child} is not associated with this container")

        ret = []

        for layer in self.layers:
            for associated in layer.associated_children:
                if associated.associated_child_id == child:
                    ret.append(layer)
                    break

        return ret

    def attach(self, other: int | HIRCNode, layer_id: int = None) -> None:
        if isinstance(other, HIRCNode):
            if other.parent not in (0, self.id):
                logger.warning(
                    f"{other} is already parented to {other.parent} and will be detached"
                )
            other.parent = self.id
            other = other.id

        self.children.add(int(other))

        if layer_id:
            self.assign_layer(other, layer_id)

    def detach(self, other: int | HIRCNode) -> None:
        if isinstance(other, HIRCNode):
            other = other.id

        if other in self.children:
            self.children.remove(other)
            for layer in self.layers:
                layer.associated_children = [
                    a
                    for a in layer.associated_children
                    if a.associated_child_id != other
                ]

    def validate(self) -> None:
        for layer in self.layers:
            if layer.layer_id == 0:
                raise ValueError(
                    f"{self}: corrupted layers found, you probably want to remove those"
                )

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.PyoObject:
        mixer = pyo.Mixer(outs=1, chnls=2)
        controls = {}

        for child_id in self.children.items:
            child = my_pyo.ctx.bank.get(child_id)

            if child:
                # TODO not sure how to use the layer.initial_rtpc data here
                # layer = self.get_layer(child_id)
                # rtpc_defaults = {r.param_id: r for r in layer.initial_rtpc.rtpcs}
                ctrl = pyo.SigTo(1)
                controls[child_id] = ctrl
                child_pyo = child.pyo(my_pyo.ctx).output
                mixer.addInput(child_id, child_pyo * ctrl)
                mixer.setAmp(child_id, 0, 1)

        my_pyo.cache["controls"] = controls
        my_pyo.cache["mixer"] = mixer
        # NOTE a mixer by itself is not an output object, and its outputs are
        # plain streams. mix() would sum up the channels
        return pyo.Sig(mixer[0])

    def play(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        if my_pyo.playing:
            return

        self.update_playback(ctx)

        ctx = my_pyo.ctx
        for child_id in self.children.items:
            child = ctx.bank.get(child_id)
            if child:
                child.play(ctx)

        my_pyo.play()

    def update_playback(self, ctx: PlayContext) -> None:
        my_pyo = self.pyo(ctx)
        ctx = my_pyo.ctx
        controls: dict[int, pyo.SigTo] = my_pyo.cache["controls"]

        for child_id in self.children.items:
            layers = self.get_layers_for(child_id)
            ctrl = controls[child_id]
            val = 0.0

            if layers:
                for layer in layers:
                    for info in layer.associated_children:
                        if info.associated_child_id == child_id:
                            # Children without a curve keep their volume. Unset
                            # rtpcs read 0 like everywhere else, the actual
                            # defaults live in the init bank
                            if info.graph_points:
                                x = ctx.rtpc_x.get(layer.rtpc_id, 0.0)
                                val += eval_curve(info.graph_points, x)
                            else:
                                val += 1.0
                            break
            else:
                val = 1

            ctrl.value = val

        self._update_children(ctx)
