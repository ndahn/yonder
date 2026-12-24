from typing import Callable, ClassVar

from yonder import Soundbank
from yonder.gui.designer.graph_designer_node import GraphDesignerNode
from yonder.gui.localization import μ
from yonder.enums import ActionType
from yonder.types import HIRCNode, Action, Event


class EventNode(GraphDesignerNode):
    """An Event that will trigger playback of a node. When built this creates both a Play and a StopEO action."""

    node_type: ClassVar[type[HIRCNode]] = Event
    label: ClassVar[str] = "Event"
    show_name_field: ClassVar[bool] = True
    inputs: ClassVar[tuple[str, ...]] = ()
    outputs: ClassVar[tuple[str, ...]] = ("Play/Stop", "Extra0")

    def __init__(
        self,
        bnk: Soundbank,
        nid: str | int = 0,
        *,
        name: str = "c100200300",
    ):
        super().__init__(bnk, nid)
        self.name = name

        self.extra_actions: list[str] = []

    @classmethod
    def from_node(cls, bnk: Soundbank, node: Event) -> "EventNode":
        ret = super().from_node(bnk, node)
        # The play and stop events are both named after us
        ret.name = node.get_name("").removeprefix("Play_").removeprefix("Stop_")
        return ret

    def load_links(self, bnk: Soundbank, node: Event, link: Callable) -> None:
        # Play/Stop stands for the actions we create ourselves, so the first of
        # these is linked to its target instead
        own_types = (ActionType.Play, ActionType.StopE, ActionType.StopEO)
        target_linked = False
        extras = []

        for action in node.get_action_nodes(bnk):
            if not target_linked and action.action_type_enum in own_types:
                target_linked = link("Play/Stop", action.external_id, "Event")
            else:
                extras.append(action.id)

        self._load_children(extras, "Extra{}", link, "Event")

    def build_body(self) -> None:
        pass

    def on_connections_changed(
        self,
        inputs: dict[str, GraphDesignerNode],
        outputs: dict[str, GraphDesignerNode],
    ) -> None:
        # Always keep exactly one free extra slot at the bottom
        items = [o for o in self.get_terminals(False) if o.startswith("Extra")]
        last_used = max(
            (i for i, label in enumerate(items) if label in outputs), default=-1
        )
        wanted = last_used + 2

        for label in items[wanted:]:
            self.remove_terminal(label, False)

        for i in range(len(items), wanted):
            self.add_terminal(f"Extra{i}", False)

    def link_valid(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is self:
            if input != "Event":
                return False
            if output == "Play/Stop":
                return hasattr(target.node_type, "parent")
            elif output.startswith("Extra"):
                return target.node_type is Action

        return super().link_valid(source, output, target, input)

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if not self.name:
            # Events are posted by name, an ID only event can never fire
            return µ("Name not set")

        if not output_map.get("Play/Stop"):
            return µ("Play/Stop not connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> tuple[Event, Action, Action]:
        target = output_map.get("Play/Stop", 0)
        extras = [
            aid
            for terminal, aid in sorted(output_map.items())
            if terminal.startswith("Extra") and aid > 0
        ]

        play_act = Action.new_play(bnk.new_id(), target, bank_id=bnk.bank_id)
        play_evt = Event.new(f"Play_{self.node_id()}", [play_act.id] + extras)

        stop_act = Action.new_stop(bnk.new_id(), target)
        stop_evt = Event.new(f"Stop_{self.node_id()}", [stop_act.id])

        return (play_evt, play_act, stop_evt, stop_act)
