from __future__ import annotations
from typing import Any, Callable
from dataclasses import dataclass
import webbrowser
import networkx as nx
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.hash import calc_hash
from yonder.types import Action, ActorMixer, HIRCNode
from yonder.gui.localization import µ
from yonder.util import logger
from yonder.gui import style
from yonder.gui.widgets import (
    DpgItem,
    GraphLayout,
    add_node_palette,
    yay,
)
from yonder.gui.designer import (
    GraphDesignerNode,
    designer_node_categories,
    get_templates,
    default_nodes,
    ActionNode,
    AMXNode,
    EventNode,
    LCNode,
    MRSCNode,
    MSCNode,
    MSNode,
    MTNode,
    ReferenceNode,
    RSCNode,
    SCNode,
    SoundNode,
)


# The designer nodes existing HIRC nodes can be loaded into, by HIRC type
_loadable_nodes: dict[type[HIRCNode], type[GraphDesignerNode]] = {
    cls.node_type: cls
    for cls in (
        ActionNode,
        EventNode,
        LCNode,
        MRSCNode,
        MSCNode,
        MSNode,
        MTNode,
        RSCNode,
        SCNode,
        SoundNode,
    )
}


@dataclass
class GraphNode:
    pos: tuple[float, float]
    type_name: str


class GraphBuilder:
    def __init__(self, dlg: graph_designer_dialog, *tails: GraphDesignerNode):
        self.dlg = dlg
        self.tails: list[GraphDesignerNode] = list(tails)

    def node(self, node: GraphDesignerNode) -> GraphBuilder:
        self.dlg.add_node(node)
        self.tails = [node]
        return self

    def to(self, output: str, target: GraphDesignerNode, input: str) -> GraphBuilder:
        self.dlg.add_node(target)

        for tail in self.tails:
            self.dlg.link_nodes(tail, output, target, input)

        self.tails = [target]
        return self

    def fork(self, *chain_funcs: Callable[[GraphBuilder], Any]) -> GraphBuilder:
        merged = []

        for func in chain_funcs:
            sub = GraphBuilder(self.dlg, *self.tails)
            func(sub)
            merged += sub.tails

        self.tails = merged
        return self

    def merge(
        self,
        func: Callable[[GraphBuilder], Any],
        output: str,
        *inputs: str,
        tail_idx: int = 0,
    ) -> GraphBuilder:
        sub = GraphBuilder(self.dlg, *self.tails)
        func(sub)

        for tail, input in zip(sub.tails, inputs):
            self.dlg.link_nodes(tail, output, self.tails[tail_idx], input)

        return self

    def select(self, tail_idx: int) -> GraphBuilder:
        self.tails = self.tails[tail_idx]
        return self

    def configure(
        self, func: Callable[[GraphDesignerNode], Any], tail_idx: int = 0
    ) -> GraphBuilder:
        func(self.tails[tail_idx])
        return self

    def call(self, func: Callable[[GraphBuilder], Any]) -> GraphBuilder:
        func(self)
        return self


class graph_designer_dialog(DpgItem):
    """A node editor for assembling and editing HIRC hierarchies by hand.

    Nodes are added from the palette on the left, the "Add" menu, or by right
    clicking the canvas, and are wired up by dragging between their terminals.
    Every terminal holds at most one link, except for shared inputs like the
    one events and actions connect to, and inputs linked to several terminals
    of the same node; containers that can take more than one child grow a new
    slot whenever the last free one is used. Existing hierarchies are edited
    by loading them, see `load_hierarchy`.

    Nothing is written to the soundbank until "Apply" is pressed, at which
    point new nodes turn into actual `HIRCNode`s, loaded nodes are updated,
    and the links are applied as parent/child relations, see `build_nodes`.

    The designer only knows about node types that have a `GraphDesignerNode`
    registered for them; everything else is shown greyed out.

    Parameters
    ----------
    bnk : Soundbank
        Target soundbank; used for ID allocation and duplicate checking.
    callback : callable
        Called as ``callback(created, released)`` on success, see `build_nodes`.
    title : str
        Window title bar label.
    add_default_nodes : bool
        Add a simple default nodes setup.
    tag : int or str, optional
        Explicit tag; auto-generated if None. Existing item is deleted first.
    """

    def __init__(
        self,
        bnk: Soundbank,
        callback: Callable[[list[HIRCNode], list[HIRCNode]], None],
        *,
        title: str = "Graph Designer",
        add_default_nodes: bool = True,
        tag: str = None,
    ) -> None:
        if tag and dpg.does_item_exist(tag):
            dpg.delete_item(tag)

        super().__init__(tag)

        self._bnk = bnk
        self._callback = callback

        # Several branches of a decision tree may lead to the same node
        self._g = nx.MultiDiGraph()
        # IDs of the nodes load_hierarchy put on the canvas
        self._loaded: set[int] = set()
        self._spawn_pos: tuple[float, float] = (40.0, 40.0)
        self._palette: add_node_palette = None
        self._palette_shown: bool = True
        self._build(title)

        if add_default_nodes:
            default_nodes(self, self._bnk)
            self.auto_layout()

    def destroy(self):
        if self._palette:
            self._palette.destroy()

        self._delete_item(self._t("context"))
        self._delete_item(self._t("handler_reg"))

    # === Build =========================================================

    def _build(self, title: str) -> None:
        with dpg.window(
            width=1200,
            height=700,
            label=title,
            menubar=True,
            no_saved_settings=True,
            tag=self.tag,
            on_close=self._on_close,
        ):
            with dpg.menu_bar():
                with dpg.menu(label=µ("Add", "menu")):
                    self._build_add_menu()

                self._build_templates_menu()

                with dpg.menu(label=µ("Graph", "menu")):
                    dpg.add_menu_item(
                        label=µ("Auto Layout", "menu"),
                        callback=self.auto_layout,
                    )
                    dpg.add_menu_item(
                        label=µ("Delete Selected", "menu"),
                        shortcut="del",
                        callback=self.delete_selection,
                    )
                    dpg.add_separator()
                    dpg.add_menu_item(
                        label=µ("Clear", "menu"),
                        callback=self.clear,
                    )

            with dpg.group(horizontal=True):
                self._palette = add_node_palette(
                    designer_node_categories,
                    lambda s, a, u: self.add_node(a),
                    get_icon=lambda t, e: t.icon,
                    get_color=lambda t, e: t.color,
                    width=180,
                    height=-60,
                    autosize_y=False,
                    tag=self._t("palette"),
                )

                with dpg.child_window(
                    width=-1, height=-60, border=False, tag=self._t("canvas_container")
                ):
                    dpg.add_node_editor(
                        callback=self._on_link_nodes,
                        delink_callback=self._on_unlink_nodes,
                        minimap=True,
                        minimap_location=dpg.mvNodeMiniMap_Location_BottomRight,
                        tag=self._t("canvas"),
                    )

                # For some reason the node editor ignores themes bound to it directly
                dpg.bind_item_theme(
                    self._t("canvas_container"), style.themes.node_editor
                )

            dpg.add_text(show=False, tag=self._t("notification"), color=style.red)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=µ("Apply", "button"),
                    callback=self._on_okay,
                    tag=self._t("button_okay"),
                )
                dpg.add_button(
                    label="?",
                    callback=lambda s, a, u: webbrowser.open(u),
                    user_data="https://ndahn.github.io/yonder/tools/graph_designer/",
                )
                with dpg.tooltip(dpg.last_item()):
                    dpg.add_text("https://ndahn.github.io/yonder/tools/graph_designer/")

        # NOTE node editor doesn't accept popups at the moment
        with dpg.window(
            popup=True,
            show=False,
            tag=self._t("context"),
        ):
            self._build_add_menu()
            dpg.add_separator()
            self._build_templates_menu()

        with dpg.handler_registry(tag=self._t("handler_reg")):
            dpg.add_mouse_click_handler(callback=self._on_mouse_click)
            dpg.add_key_press_handler(
                dpg.mvKey_Delete, callback=self._on_delete_pressed
            )

    def _build_add_menu(self) -> None:
        """Menu items for every known node type, grouped like the palette."""
        for category, node_types in designer_node_categories.items():
            with dpg.menu(label=µ(category)):
                for designer_node in node_types:
                    dpg.add_menu_item(
                        label=designer_node.node_type.__name__,
                        enabled=designer_node is not None,
                        callback=lambda s, a, u: self.add_node(u),
                        user_data=designer_node,
                    )

        dpg.add_separator()

        dpg.add_menu_item(
            label=µ("Palette"),
            callback=self._toggle_nodes_panel,
        )

    def _build_templates_menu(self) -> None:
        with dpg.menu(label=µ("Templates", "menu")):
            for label in get_templates():
                dpg.add_menu_item(
                    label=µ(label),
                    callback=self._add_template,
                    user_data=label,
                )

    # === Helpers =======================================================

    def _add_template(self, sender: str, user_data: Any, key: str) -> None:
        get_templates()[key](self, self._bnk)
        self.auto_layout()

    def _add_reference(self, node: int | HIRCNode) -> ReferenceNode:
        ref: ReferenceNode = self.add_node(ReferenceNode(self._bnk))
        ref.select(node)
        return ref

    def _link_to_parent(self, node: GraphDesignerNode, parent_id: int) -> None:
        """Attach a loaded node to the existing parent of its original."""
        parent = self._bnk.get(parent_id)

        if parent is None or isinstance(parent, ActorMixer):
            # Usually an actor mixer in the game's main bank
            stand_in = self.add_node(AMXNode(self._bnk))
            stand_in._amx_selector.selected_node = parent or parent_id
            output = "Child 0"
        else:
            stand_in = self._add_reference(parent)
            stand_in.set_mode("Source")
            output = "Child"

        self.link_nodes(stand_in, output, node, "Playback")

    def _get_node(self, nid: int) -> GraphDesignerNode:
        data = self._g.nodes.get(nid)
        return data["node"] if data else None

    def _get_input_terminal_for(self, dpg_item: int) -> tuple[GraphDesignerNode, str]:
        for nid, data in self._g.nodes(data=True):
            node: GraphDesignerNode = data["node"]
            label = node.get_input_label(dpg_item)
            if label:
                return (node, label)

        return (None, None)

    def _get_output_terminal_for(self, dpg_item: int) -> tuple[GraphDesignerNode, str]:
        for nid, data in self._g.nodes(data=True):
            node: GraphDesignerNode = data["node"]
            label = node.get_output_label(dpg_item)
            if label:
                return (node, label)

        return (None, None)

    def _get_node_for_item(self, dpg_item: int | str) -> GraphDesignerNode:
        """Resolve a dpg node widget back to its designer node."""
        if not isinstance(dpg_item, str):
            dpg_item = dpg.get_item_alias(dpg_item)

        try:
            nid, kind = dpg_item.split("#")
            if kind != "NODE":
                return None
        except (AttributeError, ValueError):
            return None

        return self._get_node(int(nid))

    def _get_edges_at(
        self, nid: int, label: str, is_input: bool
    ) -> list[tuple[int, int, int]]:
        """The edges connected to a terminal, as (source, target, key)."""
        if is_input:
            edges, side = self._g.in_edges(nid, keys=True, data=True), "input"
        else:
            edges, side = self._g.out_edges(nid, keys=True, data=True), "output"

        return [(src, dst, key) for src, dst, key, data in edges if data[side] == label]

    def _get_edge_for_link(self, link: Any) -> tuple[int, int, int]:
        """Resolve whatever dpg hands us for a link to an edge in our graph."""
        if isinstance(link, (list, tuple)):
            # Some dpg versions report links as their two attributes
            source, output = self._get_output_terminal_for(link[0])
            target, input = self._get_input_terminal_for(link[1])
            if source and target:
                for edge in self._get_edges_at(source.nid, output, False):
                    if edge[1] == target.nid and self._g.edges[edge]["input"] == input:
                        return edge

            return None

        for src, dst, key, data in self._g.edges(keys=True, data=True):
            if data["link"] == link:
                return (src, dst, key)

        return None

    def _remove_edge(self, src: int, dst: int, key: int) -> None:
        if not self._g.has_edge(src, dst, key):
            return

        data = self._g.edges[src, dst, key]
        if dpg.does_item_exist(data["link"]):
            dpg.delete_item(data["link"])

        self._g.remove_edge(src, dst, key)
        self._notify_connections(self._get_node(src))
        self._notify_connections(self._get_node(dst))

    def _get_terminal_map(
        self, node: GraphDesignerNode
    ) -> tuple[dict[str, GraphDesignerNode], dict[str, GraphDesignerNode]]:
        """The nodes connected to a node's terminals, keyed by terminal label."""

        # Children are attached in terminal order, which decides e.g. the
        # playlist order of a container
        def link_order(edge: tuple[int, int, dict]) -> int:
            return node.terminal_index(edge[2]["output"], False)

        input_map = {
            data["input"]: self._get_node(src)
            for src, _, data in self._g.in_edges(node.nid, data=True)
        }
        output_map = {
            data["output"]: self._get_node(dst)
            for _, dst, data in sorted(
                self._g.out_edges(node.nid, data=True), key=link_order
            )
        }

        return input_map, output_map

    def _get_id_map(
        self, node: GraphDesignerNode
    ) -> tuple[dict[str, int], dict[str, int]]:
        """Same as `_get_terminal_map`, but with the IDs the nodes will have."""
        input_map, output_map = self._get_terminal_map(node)
        return (
            {label: calc_hash(n.node_id()) for label, n in input_map.items()},
            {label: calc_hash(n.node_id()) for label, n in output_map.items()},
        )

    def _notify_connections(self, node: GraphDesignerNode) -> None:
        """Let a node adjust its terminals to the links it currently has."""
        if not node or not dpg.does_item_exist(node.node_tag):
            return

        input_map, output_map = self._get_terminal_map(node)
        node.notify_connections(input_map, output_map)

    def _link_allowed(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> bool:
        if source is target:
            self.show_message(µ("A node cannot be linked to itself", "msg"))
            return False

        # Linking a terminal that doesn't exist crashes dearpygui
        if not (
            dpg.does_item_exist(source.get_output_terminal(output))
            and dpg.does_item_exist(target.get_input_terminal(input))
        ):
            self.show_message(
                µ(
                    "{source}:{output} cannot be linked to {target}:{input}", "msg"
                ).format(
                    source=source.title,
                    output=output,
                    target=target.title,
                    input=input,
                )
            )
            return False

        if nx.has_path(self._g, target.nid, source.nid):
            self.show_message(µ("Link would create a cycle", "msg"))
            return False

        if not (
            source.link_valid(source, output, target, input)
            and target.link_valid(source, output, target, input)
        ):
            self.show_message(
                µ(
                    "{source}:{output} cannot be linked to {target}:{input}", "msg"
                ).format(
                    source=source.title,
                    output=output,
                    target=target.title,
                    input=input,
                )
            )
            return False

        return True

    def _canvas_pos(self, global_pos: tuple[float, float]) -> tuple[float, float]:
        """Convert a global mouse position to node editor coordinates."""
        ox, oy = dpg.get_item_rect_min(self._t("canvas"))
        return (max(global_pos[0] - ox, 0.0), max(global_pos[1] - oy, 0.0))

    def _cascade(self, pos: tuple[float, float]) -> tuple[float, float]:
        """Where the next node goes if the user didn't pick a spot."""
        x, y = pos[0] + 30.0, pos[1] + 30.0
        if y > 400.0:
            return (40.0, 40.0)

        return (x, y)

    # === DPG callbacks =================================================

    def _toggle_nodes_panel(self) -> None:
        if self._palette_shown:
            dpg.hide_item(self._t("palette"))
            self._palette_shown = False
        else:
            dpg.show_item(self._t("palette"))
            self._palette_shown = True

    def _on_close(self) -> None:
        # Clear first so the nodes get a chance to release their tags
        self.clear()
        self._delete_item(self.tag)
        self.destroy()

    def _on_mouse_click(
        self, sender: str, button: tuple[float, float, int], user_data: Any
    ) -> None:
        if dpg.is_item_hovered(self._t("canvas")):
            if button == dpg.mvMouseButton_Left:
                # Need to split, otherwise a previous pos might be returned
                dpg.split_frame()
                self._spawn_pos = dpg.get_mouse_pos(local=True)

            elif button == dpg.mvMouseButton_Right:
                # Prevent opening context menu while hovering one of the nodes
                for node in dpg.get_item_children(self._t("canvas"), slot=1):
                    if dpg.is_item_hovered(node):
                        return

                dpg.configure_item(
                    self._t("context"), pos=dpg.get_mouse_pos(local=False), show=True
                )

    def _on_delete_pressed(self, sender: str, key: int, user_data: Any) -> None:
        if not dpg.does_item_exist(self._t("canvas")):
            # Dialog is gone, get rid of the stale handlers
            self._delete_item(self._t("handler_reg"))
            return

        if not dpg.is_item_hovered(self._t("canvas")):
            return

        focused = dpg.get_focused_item()
        if focused and "Input" in dpg.get_item_type(focused):
            # Don't eat the key while someone is editing a node's widgets
            return

        self.delete_selection()

    def _on_link_nodes(self, sender: str, app_data: Any, user_data: Any) -> None:
        dpg_src, dpg_dst = app_data

        source, output = self._get_output_terminal_for(dpg_src)
        if not source:
            return

        target, input = self._get_input_terminal_for(dpg_dst)
        if not target:
            return

        self.link_nodes(source, output, target, input)

    def _on_unlink_nodes(self, sender: str, app_data: Any, user_data: Any) -> None:
        edge = self._get_edge_for_link(app_data)
        if edge:
            self._remove_edge(*edge)
        elif dpg.does_item_exist(app_data):
            dpg.delete_item(app_data)

    def _on_okay(self) -> None:
        try:
            created, released = self.build_nodes()
        except ValueError as e:
            self.show_message(str(e))
            return
        except Exception as e:
            logger.exception(f"Failed to create graph: {e}")
            self.show_message(str(e))
            return

        logger.info(
            µ("Created {created} and released {released} nodes", "log").format(
                created=len(created), released=len(released)
            )
        )
        self._callback(created, released)
        self._on_close()
        yay()

    # === Public ========================================================

    def chain(self) -> GraphBuilder:
        # Builder style graph builder
        return GraphBuilder(self)

    def add_node(
        self,
        designer_node: GraphDesignerNode | type[GraphDesignerNode],
        pos: tuple[float, float] = None,
    ) -> GraphDesignerNode:
        """Add a new node of the given HIRC type to the canvas."""

        if isinstance(designer_node, type):
            node = designer_node(self._bnk, self._bnk.new_id())
        else:
            node = designer_node

        node.set_unlink_handler(self.unlink_terminal)
        self._g.add_node(node.nid, type=designer_node.node_type, node=node)

        pos = pos or self._spawn_pos
        node.build(self._t("canvas"), pos)
        self._spawn_pos = self._cascade(pos)

        self.show_message()
        return node

    def link_nodes(
        self,
        source: GraphDesignerNode,
        output: str,
        target: GraphDesignerNode,
        input: str,
    ) -> None:
        if not self._link_allowed(source, output, target, input):
            return

        # Terminals are 1:1 except for shared inputs and inputs linked to the
        # same node more than once, so whatever was connected before gets dropped
        replaced = self._get_edges_at(source.nid, output, False)
        if input not in target.shared_inputs:
            replaced += [
                edge
                for edge in self._get_edges_at(target.nid, input, True)
                if edge[0] != source.nid
            ]

        for edge in replaced:
            self._remove_edge(*edge)

        link = dpg.add_node_link(
            source.get_output_terminal(output),
            target.get_input_terminal(input),
            parent=self._t("canvas"),
        )
        self._g.add_edge(
            source.nid,
            target.nid,
            link=link,
            output=output,
            input=input,
        )

        self._notify_connections(source)
        self._notify_connections(target)
        self.show_message()

    def unlink_terminal(
        self, node: GraphDesignerNode, label: str, is_input: bool
    ) -> None:
        """Drop the link on one of a node's terminals, e.g. before removing it.

        Nodes call this through the handler they get in `add_node`, so they can
        rearrange their terminals without leaving edges behind.
        """
        if node.nid not in self._g:
            return

        for edge in self._get_edges_at(node.nid, label, is_input):
            self._remove_edge(*edge)

    def remove_node(self, node: GraphDesignerNode) -> None:
        """Remove a node and all links attached to it."""
        if node.nid not in self._g:
            return

        for edge in list(self._g.in_edges(node.nid, keys=True)) + list(
            self._g.out_edges(node.nid, keys=True)
        ):
            self._remove_edge(*edge)

        self._g.remove_node(node.nid)
        node.destroy()

    def delete_selection(self) -> None:
        """Remove all selected links and nodes."""
        canvas = self._t("canvas")

        for link in dpg.get_selected_links(canvas):
            edge = self._get_edge_for_link(link)
            if edge:
                self._remove_edge(*edge)

        for item in dpg.get_selected_nodes(canvas):
            node = self._get_node_for_item(item)
            if node:
                self.remove_node(node)

        dpg.clear_selected_links(canvas)
        dpg.clear_selected_nodes(canvas)

    def clear(self) -> None:
        """Remove everything from the canvas."""
        for node in [data["node"] for _, data in self._g.nodes(data=True)]:
            self.remove_node(node)

        self._g.clear()
        self._loaded.clear()
        self._spawn_pos = (40.0, 40.0)
        self.show_message()

    def auto_layout(self) -> None:
        """Arrange the nodes left to right, parents before their children."""
        if not self._g:
            return

        layout: GraphLayout[GraphNode] = GraphLayout(
            lambda nid, pos: GraphNode(pos, self._g.nodes[nid]["type"].__name__),
            nx.DiGraph(self._g),
            horizontal=True,
            node_spacing=280.0,
        )
        if not layout:
            return

        positions = [n.pos for n in layout.nodes.values()]
        ox = 40.0 - min(p[0] for p in positions)
        oy = 40.0 - min(p[1] for p in positions)

        for nid, gnode in layout.nodes.items():
            node = self._get_node(nid)
            if node and dpg.does_item_exist(node.node_tag):
                dpg.set_item_pos(node.node_tag, (gnode.pos[0] + ox, gnode.pos[1] + oy))

    @staticmethod
    def can_load(node: HIRCNode) -> bool:
        """Whether `load_hierarchy` can start from this node."""
        return type(node) in _loadable_nodes and not isinstance(node, Action)

    def load_hierarchy(self, root: HIRCNode) -> None:
        """Add an existing hierarchy to the canvas to edit it.

        The loaded nodes keep their IDs and are updated in place once the graph
        is applied. Events bring the hierarchy they play. Actions target the
        loaded node if there is one, and a reference to the existing node
        otherwise, which is also used for whatever the designer cannot load.
        Nodes that are also played by events outside of the canvas are marked,
        since editing them affects those events as well.
        """
        loaded: dict[int, GraphDesignerNode] = {}

        def load(node: HIRCNode) -> GraphDesignerNode:
            designer_node = self._get_node(node.id)
            if designer_node:
                # Already on the canvas, including its links
                return designer_node

            designer_node = _loadable_nodes[type(node)].from_node(self._bnk, node)
            self.add_node(designer_node)
            loaded[node.id] = designer_node

            def link(output: str, nid: int, input: str = "Playback") -> bool:
                return load_link(designer_node, output, nid, input)

            designer_node.load_links(self._bnk, node, link)
            return designer_node

        def load_link(
            source: GraphDesignerNode, output: str, nid: int, input: str
        ) -> bool:
            target = self._get_node(nid)
            node = self._bnk.get(nid)

            if target is None:
                # Actions don't own their targets, so they keep the original
                if isinstance(source, ActionNode) or type(node) not in _loadable_nodes:
                    target = self._add_reference(node or nid)
                    input = "Parent"
                else:
                    try:
                        target = load(node)
                    except ValueError as e:
                        logger.warning(
                            µ("Could not load {node}: {error}", "log").format(
                                node=node, error=e
                            )
                        )
                        return False

            self.link_nodes(source, output, target, input)
            return any(
                edge[1] == target.nid
                for edge in self._get_edges_at(source.nid, output, False)
            )

        load(root)
        self._loaded.update(loaded)

        for nid, designer_node in loaded.items():
            parent = getattr(self._bnk[nid], "parent", 0)
            if (
                parent
                and "Playback" in designer_node.get_terminals(True)
                and not self._get_edges_at(designer_node.nid, "Playback", True)
            ):
                self._link_to_parent(designer_node, parent)

        self._mark_shared(loaded)
        self.auto_layout()

    def _mark_shared(self, loaded: dict[int, GraphDesignerNode]) -> None:
        events_on_canvas = {
            n.source_id for n in loaded.values() if isinstance(n, EventNode)
        }
        others: dict[int, set[int]] = {
            nid: {e.id for e in self._bnk.find_events_for(nid)} - events_on_canvas
            for nid in loaded
        }

        for nid, node in loaded.items():
            # Children are played by their parent's events too, mark the
            # topmost node only
            parent = getattr(self._bnk[nid], "parent", 0)
            if others[nid] - others.get(parent, set()):
                node.mark_shared(len(others[nid]))

    def build_nodes(self) -> tuple[list[HIRCNode], list[HIRCNode]]:
        """Apply the graph to the soundbank.

        New nodes are created and added to the bank, loaded ones are updated
        in place. Loaded nodes that were removed from the canvas or lost their
        parent are released: they are detached from their old parent, but stay
        in the bank.

        Returns
        -------
        tuple[list[HIRCNode], list[HIRCNode]]
            The created and the released nodes.

        Raises
        ------
        ValueError
            If the graph is empty or any of its nodes is not ready to be built.
        """
        if not self._g:
            raise ValueError(µ("There is nothing to create", "msg"))

        nodes = [self._get_node(nid) for nid in nx.topological_sort(self._g)]
        names: set[str] = set()

        for node in nodes:
            if node.source_id and node.source_id not in self._bnk:
                raise ValueError(
                    µ("{node} is no longer part of the soundbank", "msg").format(
                        node=node
                    )
                )

            msg = node.validate(self._bnk, *self._get_id_map(node))
            if msg:
                raise ValueError(f"{node}: {msg}")

            # Loaded play and stop events share their name
            if node.name and not node.source_id:
                if node.name in names:
                    raise ValueError(
                        µ("{name} is used more than once", "msg").format(name=node.name)
                    )
                names.add(node.name)

        edited = {nid: self._bnk[nid] for nid in self._loaded if nid in self._bnk}
        old_parents = {nid: getattr(n, "parent", 0) for nid, n in edited.items()}
        on_canvas = {n.source_id for n in nodes if n.source_id}
        created: list[HIRCNode] = []

        for node in nodes:
            if node.source_id:
                ret = node.update_node(
                    self._bnk, self._bnk[node.source_id], *self._get_id_map(node)
                )
            else:
                ret = node.make_node(self._bnk, *self._get_id_map(node))

            for obj in ret if isinstance(ret, (list, tuple)) else [ret]:
                if obj is None:
                    # A node that only stands in for something that exists
                    # already, e.g. a reference - see GraphDesignerNode.node_id
                    continue

                if not isinstance(obj, HIRCNode):
                    raise TypeError(
                        µ("{node} is not a HIRCNode", "msg").format(node=node)
                    )

                if obj.id in self._bnk:
                    raise ValueError(
                        µ("The soundbank already contains {name}", "msg").format(
                            name=obj.get_name()
                        )
                    )

                created.append(obj)

        released: list[HIRCNode] = []
        for nid, hirc in edited.items():
            if nid not in on_canvas and hasattr(hirc, "parent"):
                hirc.parent = 0

            old, new = old_parents[nid], getattr(hirc, "parent", 0)
            if old != new:
                # Parents on the canvas have dropped it already
                parent = self._bnk.get(old)
                if old not in on_canvas and hasattr(parent, "detach"):
                    parent.detach(hirc)

            if (old and not new) or nid not in on_canvas:
                released.append(hirc)

        if created:
            # Regenerates the bank's index, which takes a while for large banks
            self._bnk.add_nodes(*created)

        return created, released

    def show_message(self, msg: str = None, color: style.RGBA = style.red) -> None:
        """Show or hide the notification label. Pass ``msg=None`` to hide."""
        if not msg:
            dpg.hide_item(self._t("notification"))
            return

        dpg.configure_item(
            self._t("notification"),
            default_value=msg,
            color=color,
            show=True,
        )
