from typing import Any, ClassVar, Callable

from yonder import Soundbank
from yonder.util import logger
from yonder.hash import calc_hash, lookup_name
from yonder.types import HIRCNode, SwitchContainer
from yonder.game import get_selected_game
from yonder.gui.designer.graph_designer_node import GraphDesignerNode
from yonder.gui.localization import μ
from yonder.gui.widgets import add_state_value_input


class SCNode(GraphDesignerNode):
    """A SwitchContainer, playing one of its children based on a game sync."""

    node_type: ClassVar[type[HIRCNode]] = SwitchContainer
    label: ClassVar[str] = "SwitchContainer"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Event")
    outputs: ClassVar[tuple[str, ...]] = ("Switch 0",)

    def __init__(
        self,
        bnk: Soundbank,
        nid: str | int = 0,
        *,
        switch_group: str | int = None,
    ):
        super().__init__(bnk, nid)

        self.switch_group = switch_group
        self.switches: dict[str, str] = {}  # terminal to switch state
        self._game = get_selected_game()
        # The game syncs are keyed by name, while switch_group is a hash
        self._switch_group_name: str = None
        self._switch_group_widget: add_state_value_input = None
        self._switch_widgets: dict[str, add_state_value_input] = {}

    @classmethod
    def from_node(cls, bnk: Soundbank, node: SwitchContainer) -> "SCNode":
        ret = super().from_node(bnk, node)
        ret.switch_group = node.group_id
        ret._switch_group_name = lookup_name(node.group_id)
        return ret

    def load_links(self, bnk: Soundbank, node: SwitchContainer, link: Callable) -> None:
        num_linked = 0
        for group in node.switch_groups:
            for child in group.nodes:
                label = f"Switch {num_linked}"
                if link(label, child):
                    self._switch_widgets[label].value = group.switch_id
                    num_linked += 1
                else:
                    self._kept.append(child)

        self._on_switch_changed(None, None, None)

    def build_body(self) -> None:
        self._switch_group_widget = add_state_value_input(
            self._game.game_syncs.states,
            self._on_switch_group_changed,
            default_value=self.switch_group or "",
            tag=self._wtag("switch_group"),
        )

    def add_terminal(
        self,
        label: str,
        is_input: bool,
        *,
        before: str = None,
        widget: Callable[[], None] = None,
    ) -> str:
        if label.startswith("Switch"):
            widget = self._make_item_terminal

        return super().add_terminal(label, is_input, before=before, widget=widget)

    def remove_terminal(self, label: str, is_input: bool) -> None:
        self._switch_widgets.pop(label, None)
        super().remove_terminal(label, is_input)

    def on_connections_changed(self, inputs: set[str], outputs: set[str]) -> None:
        # Always keep exactly one free item slot at the bottom
        items = [o for o in self.get_terminals(False) if o.startswith("Switch")]
        last_used = max(
            (i for i, label in enumerate(items) if label in outputs), default=-1
        )
        wanted = last_used + 2

        for label in items[wanted:]:
            self.remove_terminal(label, False)

        for i in range(len(items), wanted):
            self.add_terminal(f"Switch {i}", False)

    def link_valid(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is self:
            return output.startswith("Switch") and input == "Playback"

        return super().link_valid(source, output, target, input)

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if not self.switch_group:
            return µ("Switch group not set")

        for terminal, state in self.switches.items():
            # The free terminal at the bottom never has a switch, so only the
            # ones that actually lead somewhere have to be set
            if output_map.get(terminal) and not state:
                return µ("Switch for {terminal} not set").format(terminal=terminal)

        if self._playback_missing(input_map):
            return µ("Playback not connected")

        if self._children_missing(output_map):
            logger.warning(µ("No switches connected"))

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> SwitchContainer:
        parent = input_map.get("Playback", 0)
        switch_map = {}

        for terminal, state in sorted(self.switches.items()):
            child = output_map.get(terminal)
            if child:
                switch_map[state] = child

        return SwitchContainer.new(
            self.node_id(),
            switch_group=self.switch_group,
            switch_states=switch_map,
            props=self.properties,
            parent=parent,
        )

    def update_node(
        self,
        bnk: Soundbank,
        node: SwitchContainer,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)
        node.group_id = calc_hash(self.switch_group)

        linked: dict[int, list[int]] = {}
        for terminal, state in self.switches.items():
            child = output_map.get(terminal)
            if child:
                linked.setdefault(calc_hash(state), []).append(child)

        # Children without a switch are not shown in the designer and stay. The
        # others keep their switch params, e.g. their fade times.
        assigned = {nid for group in node.switch_groups for nid in group.nodes}
        wanted = {nid for nodes in linked.values() for nid in nodes}
        for child in assigned - wanted - set(self._kept):
            node.detach(child)

        for group in node.switch_groups:
            # Keep the order of the nodes that stay
            stay = linked.get(group.switch_id, []) + self._kept
            group.nodes = [nid for nid in group.nodes if nid in stay]

        for switch, children in linked.items():
            for child in children:
                node.attach(child, switch)

        return ret

    # === Helpers =======================================================

    def get_free_states(self, exclude: str | list[str] = None) -> list[str]:
        if not exclude:
            exclude = []
        elif isinstance(exclude, str):
            exclude = [exclude]

        used = set(self.switches.values())
        used.update(exclude)

        states = set(self._game.game_syncs.states.get(self._switch_group_name, []))
        return sorted(states.difference(used))

    def update_combo_items(self) -> None:
        for widget in self._switch_widgets.values():
            widget.items = self.get_free_states(exclude=widget.string_value)

    def _make_item_terminal(self, label: str, is_input: bool) -> None:
        widget = add_state_value_input(
            self.get_free_states(),
            self._on_switch_changed,
            user_data=(label, is_input),
        )
        self._switch_widgets[label] = widget
        self.switches[label] = None

    # === DPG callbacks =================================================

    def _on_switch_group_changed(
        self, sender: str, switch_group: tuple[int, str], user_data: Any
    ) -> None:
        self.switch_group, self._switch_group_name = switch_group
        self.update_combo_items()

    def _on_switch_changed(
        self, sender: str, switch: tuple[int, str], user_data: Any
    ) -> None:
        self.switches = {
            terminal: self._switch_widgets[terminal].string_value
            for terminal in self._outputs
            if terminal.startswith("Switch")
        }
        self.update_combo_items()
