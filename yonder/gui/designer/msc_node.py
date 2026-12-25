from typing import Any, Callable, ClassVar
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.types import (
    HIRCNode,
    MusicRandomSequenceContainer,
    MusicSegment,
    MusicSwitchContainer,
)
from yonder.types.base_types import DecisionTreeNode, GameSync
from yonder.gui.localization import μ
from yonder.gui.designer.graph_designer_node import (
    GraphDesignerNode,
    update_children,
)
from yonder.gui.widgets import add_decision_tree_editor


# What a branch of the decision tree may lead to
_MUSIC_NODES = (MusicSegment, MusicRandomSequenceContainer, MusicSwitchContainer)


class MSCNode(GraphDesignerNode):
    """A MusicSwitchContainer, playing one of its children based on a decision tree."""

    node_type: ClassVar[type[HIRCNode]] = MusicSwitchContainer
    label: ClassVar[str] = "MusicSwitchContainer"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Event")
    # One output per leaf of the decision tree, see _sync_terminals()
    outputs: ClassVar[tuple[str, ...]] = ()

    def __init__(self, bnk: Soundbank, nid: str | int = 0):
        super().__init__(bnk, nid)

        # Used for editing the decision tree, the real node is built in make_node()
        self._tree: MusicSwitchContainer = MusicSwitchContainer(self.nid)
        self._tree_editor: add_decision_tree_editor = None

    @classmethod
    def from_node(cls, bnk: Soundbank, node: MusicSwitchContainer) -> "MSCNode":
        ret = super().from_node(bnk, node)
        # Only the decision tree is used, which is edited in place
        ret._tree = deepcopy(node)
        return ret

    def load_links(
        self, bnk: Soundbank, node: MusicSwitchContainer, link: Callable
    ) -> None:
        for _, branch in self._tree_editor.branches():
            if branch.node_id > 0:
                label = self._tree_editor.get_branch_label(branch)
                if not link(label, branch.node_id):
                    self._kept.append(branch.node_id)

    def build(self, parent: str | int, pos: tuple[float, float] = None) -> None:
        super().build(parent, pos)
        self._sync_terminals()

    def build_body(self) -> None:
        with dpg.tree_node(label=µ("Decision Tree"), span_text_width=True):
            self._tree_editor = add_decision_tree_editor(
                self._tree,
                self._on_tree_changed,
                compact=True,
            )

    def link_valid(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is self:
            # Branches lead to other music objects, never into the actor mixer
            # hierarchy
            return (
                output.startswith("Item")
                and target.node_type in _MUSIC_NODES
                and input == "Playback"
            )

        # Either a parent container plays us, or an action targets us
        return super().link_valid(source, output, target, input)

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if not self._tree.arguments:
            return µ("Decision tree has no decisions")

        branches = list(self._tree_editor.branches())
        if not branches:
            return µ("Decision tree has no branches")

        for path, _ in branches:
            if 999999 in path:
                return µ("Branch key for {path} not set").format(path=path)

        if not self.source_id and not (
            input_map.get("Playback") or input_map.get("Event")
        ):
            # The root of a music hierarchy has no parent, so it has to be
            # driven by an event instead
            return µ("Not connected to a parent or an event")

        if self._children_missing(output_map):
            # make_node prunes the branches that don't lead anywhere, which
            # would leave us with an empty tree
            return µ("No branches connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> MusicSwitchContainer:
        parent = input_map.get("Playback", 0)

        # Resolve the leaves against the nodes connected to our terminals
        for _, branch in self._tree_editor.branches():
            label = self._tree_editor.get_branch_label(branch)
            kept = branch.node_id if branch.node_id in self._kept else 0
            branch.node_id = output_map.get(label, kept)

        # The tree is already exactly what the user built, so take it as is instead
        # of replaying it branch by branch
        node = MusicSwitchContainer.new(
            self.node_id(), [], props=self.properties, parent=parent
        )
        node.arguments = [GameSync(a.group_id) for a in self._tree.arguments]
        node.group_types = list(self._tree.group_types)
        node.tree_depth = len(node.arguments)
        node.tree_mode = self._tree.tree_mode
        node.tree = deepcopy(self._tree.tree)
        if not self.source_id:
            # Vanilla trees have branches that lead nowhere to play nothing
            self._prune_tree(node, node.tree, 0)

        for child_id in node.get_flat_tree(string_keys=False).values():
            if child_id > 0:
                node.children.add(child_id)

        return node

    def update_node(
        self,
        bnk: Soundbank,
        node: MusicSwitchContainer,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)
        before = set(node.get_flat_tree(string_keys=False).values())

        # Only the decision tree is edited here, e.g. the transition rules stay
        tree = self.make_node(bnk, input_map, output_map)
        for field in ("arguments", "group_types", "tree_depth", "tree_mode", "tree"):
            setattr(node, field, getattr(tree, field))

        after = set(node.get_flat_tree(string_keys=False).values())
        node.children.items = update_children(node.children, before, after)
        return ret

    # === Helpers =======================================================

    def _sync_terminals(self) -> None:
        """One output terminal per leaf of the decision tree."""
        labels = [
            self._tree_editor.get_branch_label(branch)
            for _, branch in self._tree_editor.branches()
        ]

        for label in list(self._outputs):
            if label not in labels:
                self.remove_terminal(label, False)

        for label in labels:
            self.add_terminal(label, False)

    @staticmethod
    def _prune_tree(
        node: MusicSwitchContainer, branch: DecisionTreeNode, depth: int
    ) -> bool:
        """Drop branches that don't lead anywhere, i.e. whose terminal is unused."""
        if depth == len(node.arguments):
            return branch.node_id > 0

        branch.children = [
            c for c in branch.children if MSCNode._prune_tree(node, c, depth + 1)
        ]
        branch.child_count = len(branch.children)
        return bool(branch.children)

    # === DPG callbacks =================================================

    def _on_tree_changed(
        self, sender: str, tree: MusicSwitchContainer, user_data: Any
    ) -> None:
        self._tree = tree
        self._sync_terminals()
