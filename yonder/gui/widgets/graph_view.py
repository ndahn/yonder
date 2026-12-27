from typing import Any, Callable
import itertools
import math
import networkx as nx
from dataclasses import dataclass
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode
from yonder.gui import style
from yonder.gui.icons import Icons
from yonder.gui.localization import µ
from .dpg_item import DpgItem
from .graph_layout import GraphLayout


@dataclass
class GraphNode:
    """layout + display info for one visible node."""

    label: str  # full "type (id)" description, used for tooltips/popups
    short_label: str  # 1-4 letter tag drawn inside the node marker
    type_name: str
    pos: tuple[float, float]
    hidden: list[int]  # sibling branch ids collapsed under this node


class add_graph_widget(DpgItem):
    """An interactive directed-graph widget.

    Renders a ``Soundbank`` subtree as a node-edge diagram inside a plot. The
    diagram is drawn once whenever the tree changes, panning and zooming are
    left to the plot. Nodes are laid out on a radial
    half-ring: the root sits at the center, each generation forms a wider
    ring around it (opening downward when vertical, rightward when
    horizontal), and siblings share their parent's angular wedge in
    proportion to subtree size - so a chain of single-child nodes forms a
    straight ray. Left-clicking a node selects and highlights it; hovering
    shows a tooltip with the node type and ID.

    Nodes with more than ``max_children`` children only show a single
    branch at a time, marked with a "+N" badge.
    Right-clicking such a node opens a popup to pick which branch to
    reveal. The currently shown branches, and the current selection, can
    also be driven manually so the widget can be used breadcrumb-style:

    - ``select_branch(parent_id, child_id)`` reveal a specific branch
    - ``reset_branch(parent_id)`` / ``reset_branches()`` revert to defaults
    - ``get_branches(parent_id)`` / ``get_selected_branch(parent_id)`` inspect state
    - ``select_node(node_id)`` highlight a node, expanding branches to reveal it

    Parameters
    ----------
    bnk : Soundbank
        Soundbank used to resolve node IDs and type names.
    root : HIRCNode
        Root node whose subtree is displayed.
    on_node_selected : callable, optional
        Called as ``on_node_selected(tag, node_id, user_data)`` on left click.
    node_color : callable, optional
        Called as ``node_color(node_id)``, returning an RGBA color tuple to
        use as that node's fill, or None to fall back to the default color.
    children_only : bool
        Pass ``children_only`` to ``bnk.get_subtree``.
    horizontal : bool
        Lay out generations left-to-right when True, top-to-bottom when False.
    max_children : int
        Nodes with more children than this only show one branch at a time.
    node_spacing : float
        Radial distance in plot units between successive rings (generations).
        Nodes are drawn up to a third of this in size.
    width : int
        Pixel width of the plot.
    height : int
        Pixel height of the plot.
    tag : int or str
        Explicit tag; auto-generated if None.
    user_data : any
        Passed through to ``on_node_selected``.
    """

    def __init__(
        self,
        bnk: Soundbank = None,
        root: int | HIRCNode = None,
        on_node_selected: Callable[[str, int | HIRCNode, Any], None] = None,
        *,
        nodes_only: bool = True,
        horizontal: bool = False,
        max_children: int = 5,
        node_spacing: float = 60.0,
        width: int = 400,
        height: int = 400,
        tag: str = None,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        self._bnk = bnk
        self._root = root
        self._on_node_selected = on_node_selected
        self._children_only = nodes_only
        self._max_children = max_children
        self._user_data = user_data

        # Mutable render state
        self._g: nx.DiGraph = None
        self._visible_g: nx.DiGraph = None
        self._layout: GraphLayout[GraphNode] = GraphLayout(
            self._store_node, None, horizontal=horizontal, node_spacing=node_spacing
        )
        self._branch_selection: dict[int, int] = {}  # parent id -> chosen child id
        self._hovered_node: int = 0
        self._selected_node: int = -1  # persistently selected node
        self._node_radius: float = node_spacing / 3
        self._badges: list[int] = []  # annotations can't go into a draw layer

        self._build(width, height)
        self.regenerate()

    def destroy(self) -> None:
        self._delete_item(self._t("mouse_handler_reg"))
        self._delete_item(self._t("resize_handler_reg"))
        self._delete_item(self._t("branch_popup"))

    # === Build =========================================================

    def _t(self, suffix: str) -> str:
        """build a unique, namespaced dpg tag for this widget."""
        return f"{self._tag}_{suffix}"

    def _build(self, width: int, height: int) -> None:
        with dpg.plot(
            no_mouse_pos=True,
            no_menus=True,
            no_frame=True,
            no_title=True,
            equal_aspects=True,
            width=width,
            height=height,
            tag=self._tag,
        ):
            dpg.add_plot_axis(
                dpg.mvXAxis,
                tag=self._t("xaxis"),
                no_highlight=True,
                no_label=True,
                no_tick_labels=True,
                no_tick_marks=True,
                no_gridlines=True,
                no_menus=True,
            )
            dpg.add_plot_axis(
                dpg.mvYAxis,
                tag=self._t("yaxis"),
                no_highlight=True,
                no_label=True,
                no_tick_labels=True,
                no_tick_marks=True,
                no_gridlines=True,
                no_menus=True,
            )
            # Invisible, only there to fit the view around the nodes
            dpg.add_scatter_series(
                [], [], parent=self._t("yaxis"), tag=self._t("bounds")
            )

            dpg.add_draw_layer(tag=self._t("content"))
            with dpg.draw_layer():
                for ring in ("selection_ring", "hover_ring"):
                    dpg.draw_circle(
                        (0, 0), 1, color=style.white, show=False, tag=self._t(ring)
                    )

            # Plots can't have tooltips
            dpg.add_plot_annotation(
                default_value=(0, 0),
                offset=(0, -10),
                color=(30, 30, 30, 230),
                show=False,
                tag=self._t("tooltip"),
            )

        dpg.bind_item_theme(self._tag, style.themes.graph_view)

        with dpg.item_handler_registry(tag=self._t("resize_handler_reg")):
            dpg.add_item_resize_handler(callback=self._rebuild)

        dpg.bind_item_handler_registry(self._tag, self._t("resize_handler_reg"))

        with dpg.handler_registry(tag=self._t("mouse_handler_reg")):
            dpg.add_mouse_move_handler(callback=self._on_mouse_move)
            dpg.add_mouse_click_handler(
                button=dpg.mvMouseButton_Left, callback=self._on_mouse_click
            )
            dpg.add_mouse_click_handler(
                button=dpg.mvMouseButton_Right, callback=self._on_mouse_right_click
            )

    # === Helpers =======================================================

    def _describe(self, node: HIRCNode | int) -> str:
        """human-readable label for a node: its type and id."""
        if not isinstance(node, HIRCNode):
            node = self._bnk.get(node)

        type_name = node.type_name if node else µ("(not found)")
        return f"{type_name} ({node})"

    def _store_node(self, nid: int, pos: tuple[float, float]) -> GraphNode:
        node = self._bnk.get(nid)
        short = f"[{node.type_name_short if node else '?'}]"
        type_name = node.type_name if node else None

        return GraphNode(
            label=self._describe(node),
            short_label=short,
            type_name=type_name,
            pos=pos,
            hidden=self._layout.hidden_branches.get(nid, []),
        )

    def _build_visible_subgraph(self) -> nx.DiGraph:
        """collapse branches with too many children down to the selected one."""
        visible = nx.DiGraph()
        self._layout.hidden_branches.clear()

        roots = [n for n in self._g if self._g.in_degree(n) == 0]
        visible.add_nodes_from(roots)
        stack = list(roots)

        while stack:
            node = stack.pop()
            children = list(self._g.successors(node))

            if len(children) > self._max_children:
                chosen = self._branch_selection.get(node, children[0])
                self._layout.hidden_branches[node] = [
                    c for c in children if c != chosen
                ]
                children = [chosen]

            for child in children:
                visible.add_edge(node, child)
                stack.append(child)

        return visible

    def _node_at(self, pos: tuple[float, float]) -> int:
        """the visible node at a position in plot units, or 0."""
        for nid, gnode in self._layout.nodes.items():
            if math.dist(pos, gnode.pos) <= self._node_radius:
                return nid

        return 0

    def _node_under_mouse(self) -> int:
        if not dpg.is_item_hovered(self._tag):
            return 0

        return self._node_at(dpg.get_plot_mouse_pos())

    # === DPG callbacks =================================================

    def _on_mouse_move(self) -> None:
        if not dpg.does_item_exist(self._tag):
            # Widget destroyed; remove the stale handler registry
            dpg.delete_item(self._t("mouse_handler_reg"))
            return

        self._set_hovered(self._node_under_mouse())

    def _on_mouse_click(self) -> None:
        if not dpg.does_item_exist(self._tag):
            return

        # Selecting the selected node again would only rebuild its attributes
        nid = self._node_under_mouse()
        if nid <= 0 or nid == self._selected_node:
            return

        self.select_node(nid)

        if self._on_node_selected:
            self._on_node_selected(self._tag, nid, self._user_data)

    def _on_mouse_right_click(self) -> None:
        if not dpg.does_item_exist(self._tag):
            return

        nid = self._node_under_mouse()
        if self._layout.hidden_branches.get(nid):
            self._open_branch_popup(nid)

    def _open_branch_popup(self, node_id: int) -> None:
        """let the user pick which child branch to reveal under node_id."""
        popup = self._t("branch_popup")
        if dpg.does_item_exist(popup):
            dpg.delete_item(popup)

        mouse_x, mouse_y = dpg.get_mouse_pos(local=False)
        current = self.get_selected_branch(node_id)

        with dpg.window(
            tag=popup,
            popup=True,
            no_title_bar=True,
            autosize=True,
            pos=(mouse_x, mouse_y),
        ):
            for child in self._g.successors(node_id):
                dpg.add_selectable(
                    label=self._describe(child),
                    default_value=child == current,
                    callback=self._on_branch_picked,
                    user_data=(node_id, child, popup),
                )

    def _on_branch_picked(self, sender: str, value: bool, user_data: tuple) -> None:
        parent_id, child_id, popup = user_data
        dpg.delete_item(popup)
        self.select_branch(parent_id, child_id)

    def _set_hovered(self, nid: int) -> None:
        if nid == self._hovered_node:
            return

        self._hovered_node = nid
        gnode = self._layout.nodes.get(nid)

        if not gnode:
            dpg.hide_item(self._t("hover_ring"))
            dpg.hide_item(self._t("tooltip"))
            return

        x, y = gnode.pos
        label = gnode.label
        if gnode.hidden:
            label += f"  (+{len(gnode.hidden)} more)"

        dpg.configure_item(
            self._t("hover_ring"),
            center=gnode.pos,
            radius=self._node_radius * 1.2,
            show=True,
        )
        dpg.configure_item(self._t("tooltip"), label=label, show=True)
        dpg.set_value(self._t("tooltip"), (x, y + self._node_radius))

    def _update_selection_ring(self) -> None:
        gnode = self._layout.nodes.get(self._selected_node)
        if gnode:
            dpg.configure_item(
                self._t("selection_ring"),
                center=gnode.pos,
                radius=self._node_radius * 1.2,
                show=True,
            )
        else:
            dpg.hide_item(self._t("selection_ring"))

    def _clear_drawing(self) -> None:
        dpg.delete_item(self._t("content"), children_only=True)
        for badge in self._badges:
            if dpg.does_item_exist(badge):
                dpg.delete_item(badge)

        self._badges.clear()
        self._hovered_node = 0
        dpg.hide_item(self._t("hover_ring"))
        dpg.hide_item(self._t("tooltip"))
        dpg.hide_item(self._t("selection_ring"))

    def _draw(self) -> None:
        """draw edges and nodes in plot units, so the plot can pan and zoom them."""
        r = self._node_radius
        content = self._t("content")

        for src, dst in self._visible_g.edges:
            sx, sy = self._layout[src].pos
            dx, dy = self._layout[dst].pos
            mid = (sx, dy) if self._layout.horizontal else (dx, sy)

            dpg.draw_bezier_quadratic(
                (sx, sy),
                mid,
                (dx, dy),
                color=style.purple.but(a=127),
                thickness=2,
                parent=content,
            )

        for nid in self._visible_g:
            gnode = self._layout[nid]
            px, py = gnode.pos
            color = style.type_colors.get(gnode.type_name)
            if not gnode.hidden:
                color = color.mix(style.black, 0.3)

            dpg.draw_circle(gnode.pos, r, fill=color, parent=content)

            icon = Icons.get_type_icon_tag(gnode.type_name)
            if icon:
                d = r * 0.57
                dpg.draw_image(icon, (px - d, py + d), (px + d, py - d), parent=content)
            else:
                # Plot y points up, text grows down from its position
                size = r * 0.8
                text = gnode.short_label
                pos = (px - len(text) * size / 4, py + size / 2)
                dpg.draw_text(pos, text, size=size, color=style.white, parent=content)

            if gnode.hidden:
                badge = dpg.add_plot_annotation(
                    label=f"+{len(gnode.hidden)}",
                    default_value=(px + r * 0.7, py - r * 0.7),
                    color=color.mix(style.black, 0.5),
                    parent=self._tag,
                )
                self._badges.append(badge)

    def _stretch_to_plot(self) -> None:
        """stretch the layout along the plot's longer side to use its space."""
        pw, ph = dpg.get_item_rect_size(self._tag)
        xs = [gnode.pos[0] for gnode in self._layout.nodes.values()]
        ys = [gnode.pos[1] for gnode in self._layout.nodes.values()]
        lw, lh = max(xs) - min(xs), max(ys) - min(ys)
        if min(pw, ph, lw, lh) <= 0:
            return

        # Only one of these can be larger than 1
        sx = max(1.0, (pw / ph) / (lw / lh))
        sy = max(1.0, (ph / pw) / (lh / lw))
        for gnode in self._layout.nodes.values():
            gnode.pos = (gnode.pos[0] * sx, gnode.pos[1] * sy)

    def _fit_node_radius(self) -> float:
        # Shrink the nodes where the layout puts them close together
        positions = [gnode.pos for gnode in self._layout.nodes.values()]
        closest = min(
            (math.dist(a, b) for a, b in itertools.combinations(positions, 2)),
            default=math.inf,
        )
        return min(self._layout.node_spacing / 3, closest * 0.45)

    # === Public ========================================================

    def clear(self) -> None:
        self._g = None
        self._layout.nodes = {}
        self._clear_drawing()
        dpg.set_value(self._t("bounds"), [[], []])

    def regenerate(
        self,
        bnk: Soundbank = None,
        root: int | HIRCNode = None,
        selection: int | HIRCNode = -1,
    ) -> None:
        """Re-fetch the subtree from the soundbank and redraw.

        Clears any manual branch selections, since they reference node
        ids from the previous subtree.
        """
        if isinstance(selection, HIRCNode):
            selection = selection.id
        elif selection is None:
            selection = -1

        unchanged = (
            bnk in (None, self._bnk)
            and root in (None, self._root)
            and selection in (-1, self._selected_node)
        )

        if bnk:
            self._bnk = bnk

        if root:
            self._root = root

        if not self._bnk or not self._root:
            # Bank or root missing, can't work yet
            return

        if self._root not in self._bnk:
            # The root has been deleted
            self._root = None
            self._g = None
            self.clear()
            return

        # The tree itself may have changed, e.g. after a child was added
        g = self._bnk.get_subtree(self._root, self._children_only, True)
        if unchanged and self._g is not None and nx.utils.graphs_equal(g, self._g):
            return

        self._g = g
        self._branch_selection.clear()
        self._selected_node = selection
        self._rebuild()

        if selection > 0:
            self.select_branch_from_node(selection)

    def select_branch(self, parent_id: int, child_id: int) -> None:
        """Reveal a specific child branch under parent_id and redraw."""
        self._branch_selection[parent_id] = child_id
        self._rebuild()

    def reset_branch(self, parent_id: int) -> None:
        """Clear a manual branch choice, reverting to the default (first) child."""
        self._branch_selection.pop(parent_id, None)
        self._rebuild()

    def reset_branches(self) -> None:
        """Clear all manual branch choices."""
        self._branch_selection.clear()
        self._rebuild()

    def get_branches(self, parent_id: int) -> list[int]:
        """Return all child node ids available under parent_id."""
        if self._g is None:
            return []
        return list(self._g.successors(parent_id))

    def get_selected_branch(self, parent_id: int) -> int:
        """Return the currently visible child id for a given parent."""
        children = self.get_branches(parent_id)
        return self._branch_selection.get(parent_id, children[0] if children else -1)

    def select_branch_from_node(self, node_id: int) -> None:
        """Select node_id, expanding any collapsed branches along the way.

        Walks node_id's ancestors in the full subtree and, for each one
        that's currently collapsed, picks the branch leading to node_id -
        so it becomes visible even if it started out hidden in a group.
        """
        if self._g is not None and node_id in self._g:
            parents, children = self._ancestor_chain(node_id)
            for parent, child in zip(parents, children):
                self._branch_selection[parent] = child
            self._rebuild()

        self._selected_node = node_id
        self._update_selection_ring()

    def select_node(self, node_id: int) -> None:
        """Select node_id without rebuilding the graph."""
        self._selected_node = node_id
        self._update_selection_ring()

    def _ancestor_chain(self, node_id: int) -> tuple[list[int], list[int]]:
        """parents and children, in order, from node_id's root down to it."""
        chain = [node_id]
        current = node_id
        while True:
            preds = list(self._g.predecessors(current))
            if not preds:
                break
            current = preds[0]
            chain.append(current)

        chain.reverse()
        return chain[:-1], chain[1:]

    def _rebuild(self) -> None:
        """Recompute the visible subgraph and layout, then redraw the plot."""
        if self._g is None:
            return

        self._visible_g = self._build_visible_subgraph()
        self._layout.regenerate(self._visible_g)
        if self._layout:
            self._stretch_to_plot()

        self._node_radius = r = self._fit_node_radius()

        # Holding the lock makes the new drawing appear in one go
        with dpg.mutex():
            self._clear_drawing()
            if not self._layout:
                return

            self._draw()
            self._update_selection_ring()

            xs = [gnode.pos[0] for gnode in self._layout.nodes.values()]
            ys = [gnode.pos[1] for gnode in self._layout.nodes.values()]
            ex, ey = max(r, 70), max (r, 10)
            dpg.set_value(
                self._t("bounds"),
                [[min(xs) - ex, max(xs) + ex], [min(ys) - ey, max(ys) + ey]],
            )
            dpg.fit_axis_data(self._t("xaxis"))
            dpg.fit_axis_data(self._t("yaxis"))
