from typing import Any, Callable
from copy import deepcopy
from dearpygui import dearpygui as dpg

from yonder.types.base_types import MusicTransitionRule
from yonder.enums import SyncType
from yonder.gui import style
from yonder.gui.helpers import center_window
from yonder.gui.localization import µ
from yonder.gui.dialogs.edit_transition_dialog import edit_transition_dialog
from .dpg_item import DpgItem


def make_track_ref_remap(removed: int | None) -> Callable[[Any], Any]:
    """Maps "Track #N" transition targets to their index after a track was removed.
    Removes all track references if removed is None."""

    def remap(ref: Any) -> Any:
        if not isinstance(ref, str):
            return ref

        idx = int(ref.split("#")[-1])
        if removed is None or idx == removed:
            return None

        if idx > removed:
            idx -= 1

        # NOTE not using format to make sure the # survives for later
        return µ("Track ") + f"#{idx}"

    return remap


class add_transition_matrix(DpgItem):
    """A matrix widget showing transition rules between music container children.

    Renders an N×N table of clickable cells, where each cell represents the
    best-matching ``MusicTransitionRule`` for a (source, destination) child
    pair. Clicking a cell opens an edit dialog; right-clicking shows a context
    menu to add or delete the rule for that specific pair.

    The ``any`` row/column (id -1) represents wildcard matches and is always
    shown first. Rule specificity follows: exact+exact > exact+wildcard >
    wildcard+exact > wildcard+wildcard.

    Parameters
    ----------
    bnk : Soundbank
        Soundbank context (reserved for future use).
    node : TransitionNode
        Music container whose ``transition_rules`` are displayed and mutated.
    on_transition_rules_changed : callable, optional
        Fired as ``on_transition_rules_changed(tag, node, user_data)`` after any rule change.
    label : str
        A label to place above this matrix.
    fixed_sync_type : SyncType
        If set, rules created by this matrix will use this sync type and the sync type cannot be changed.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to ``on_transition_rules_changed``.
    """

    def __init__(
        self,
        rules: list[MusicTransitionRule],
        targets: list[int],
        on_transition_rules_changed: Callable[
            [str, list[MusicTransitionRule], Any], None
        ] = None,
        *,
        label: str = "Transition Rules",
        rule_template: MusicTransitionRule = None,
        fixed_sync_type: SyncType = None,
        initial_height: int = 400,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        self.rules = rules
        self.targets = targets

        if rule_template:
            self._rule_template = deepcopy(rule_template)
        else:
            self._rule_template = MusicTransitionRule().configure(
                src_transition_time=500,
                src_fade_offset=500,
                dst_transition_time=500,
            )

        self._fixed_sync_type = fixed_sync_type
        if fixed_sync_type:
            self._rule_template.source_transition_rule.sync_type = fixed_sync_type

        self._on_transition_rules_changed = on_transition_rules_changed
        self._user_data = user_data

        # Construction-time constants
        self._cell_size = 30

        # Per-instance color state; cache persists across regenerate() calls
        self._color_gen = style.HighContrastColorGenerator(
            0.4, 0.27, saturation=0.7, value=0.6
        )
        self._color_cache: dict[int, tuple] = {}
        self._theme_cache: dict[tuple, str] = {}

        # Large matrices have many thousands of cells, so they share one handler
        # registry and a single tooltip that moves to the hovered cell
        self._cells: dict[int, tuple[int, int, int, MusicTransitionRule]] = {}
        self._hovered_cell: int = 0
        self._tooltip: int = 0
        with dpg.item_handler_registry(tag=self._t("cell_handlers")):
            dpg.add_item_clicked_handler(
                dpg.mvMouseButton_Right, callback=self._on_cell_right_clicked
            )
            dpg.add_item_hover_handler(callback=self._on_cell_hovered)

        # TODO consider using a heatmap for better performance instead
        if label:
            dpg.add_text(label, parent=parent, tag=self._t("transition_matrix/title"))

        with dpg.child_window(
            border=False,
            autosize_x=True,
            resizable_y=True,
            height=initial_height,
            horizontal_scrollbar=True,
            parent=parent,
        ):
            with dpg.child_window(
                border=False,
                auto_resize_x=True,
                auto_resize_y=True,
            ):
                dpg.add_table(
                    header_row=True,
                    no_pad_innerX=True,
                    scrollX=False,
                    scrollY=False,
                    policy=dpg.mvTable_SizingFixedFit,
                    tag=self.tag,
                )

        self.regenerate()

    def destroy(self) -> None:
        self._delete_item(self._t("cell_handlers"))

    # === Helpers =======================================================

    @staticmethod
    def _id_label(child_id: int) -> str:
        return "any" if child_id == -1 else str(child_id)

    @staticmethod
    def _get_cell_label(rule: MusicTransitionRule) -> str:
        return "x" if rule.transition_object.segment_id > 0 else ""

    def _get_rule_color(self, rule_idx: int) -> tuple:
        if rule_idx not in self._color_cache:
            self._color_cache[rule_idx] = self._color_gen()
        return self._color_cache[rule_idx]

    @staticmethod
    def _find_best_rules(
        rules: list[MusicTransitionRule], ids: list[int]
    ) -> dict[tuple[int, int], tuple[int, MusicTransitionRule]]:
        """Return ``(index, rule)`` of the most specific matching rule for every
        ``(source, destination)`` pair of ids. Pairs without a matching rule are
        left out.

        Specificity: exact+exact > exact+wildcard > wildcard+exact > wildcard+wildcard. First encountered wins among equal scores.
        """
        # Sets, since rules of large containers can list hundreds of ids
        rule_ids = [(set(r.source_ids), set(r.destination_ids)) for r in rules]
        best = {}

        for src in ids:
            # An exact source counts for more than any destination
            candidates = [
                (i, 2 if src in src_ids else 0, dst_ids)
                for i, (src_ids, dst_ids) in enumerate(rule_ids)
                if src in src_ids or -1 in src_ids
            ]

            for dst in ids:
                best_idx = -1
                best_score = -1

                for i, src_score, dst_ids in candidates:
                    if dst in dst_ids:
                        score = src_score + 1
                    elif -1 in dst_ids:
                        score = src_score
                    else:
                        continue

                    if score > best_score:
                        best_score = score
                        best_idx = i

                if best_idx >= 0:
                    best[src, dst] = (best_idx, rules[best_idx])

        return best

    def _make_cell_theme(self, color: tuple) -> int:
        if color in self._theme_cache:
            return self._theme_cache[color]

        theme_tag = dpg.generate_uuid()
        with dpg.theme(tag=theme_tag):
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, color)
                dpg.add_theme_color(
                    dpg.mvThemeCol_ButtonHovered,
                    (
                        min(color[0] + 40, 255),
                        min(color[1] + 40, 255),
                        min(color[2] + 40, 255),
                        230,
                    ),
                )
                dpg.add_theme_color(
                    dpg.mvThemeCol_ButtonActive,
                    (
                        min(color[0] + 60, 255),
                        min(color[1] + 60, 255),
                        min(color[2] + 60, 255),
                        255,
                    ),
                )
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255, 255))

        self._theme_cache[color] = theme_tag
        return theme_tag

    def _show_cell_info(self, cell: int) -> None:
        src, dst, rule_idx, rule = self._cells[cell]
        if self._tooltip and dpg.does_item_exist(self._tooltip):
            dpg.delete_item(self._tooltip)

        if not rule:
            return

        source_label = (
            self._id_label(rule.source_ids[0])
            if len(rule.source_ids) == 1
            else f"[{len(rule.source_ids)}]"
        )
        dest_label = (
            self._id_label(rule.destination_ids[0])
            if len(rule.destination_ids) == 1
            else f"({len(rule.destination_ids)})"
        )
        total_time = (
            rule.source_transition_rule.transition_time
            + rule.destination_transition_rule.transition_time
        )
        lines = [
            µ("Rule #{rule_idx}").format(rule_idx=rule_idx),
            f"{source_label} -> {dest_label}",
            µ("Total transition time: {time}ms").format(time=total_time),
            µ("Sync type: {sync_type}").format(
                sync_type=rule.source_transition_rule.sync_type.name
            ),
        ]

        # dpg loses tooltips when moving them, so a new one is created instead
        with dpg.tooltip(cell) as self._tooltip:
            for line in lines:
                dpg.add_text(line)

    # === DPG callbacks =================================================

    def _on_cell_hovered(self, sender: str, cell: int) -> None:
        # Called every frame while a cell is hovered
        if cell == self._hovered_cell or cell not in self._cells:
            return

        self._hovered_cell = cell
        self._show_cell_info(cell)

    def _on_cell_right_clicked(self, sender: str, app_data: tuple[int, int]) -> None:
        cell = app_data[1]
        if cell in self._cells:
            self._open_context_menu(sender, None, self._cells[cell][:3])

    def _add_rule_for_cell(
        self, sender: str, app_data: Any, cell_info: tuple[int, int, int]
    ) -> None:
        tag = self._t("add_rule_dialog")
        if dpg.does_item_exist(tag):
            dpg.focus_item(tag)
            return

        src, dst, _ = cell_info
        new_rule = deepcopy(self._rule_template)
        new_rule.source_ids = [src]
        new_rule.destination_ids = [dst]

        edit_transition_dialog(
            new_rule,
            self.targets,
            self._on_rule_changed,
            lock_sync_type=self._fixed_sync_type is not None,
            user_data=True,
            tag=tag,
        )
        center_window(tag, 0.2, 0.2)

    def _delete_rule_for_cell(
        self, sender: str, app_data: Any, cell_info: tuple[int, int, int]
    ) -> None:
        _, _, rule_idx = cell_info
        # Rule 0 (any -> any) cannot be deleted
        if rule_idx > 0:
            self.rules.pop(rule_idx)
            self.regenerate()

    def _open_context_menu(
        self, sender: str, app_data: Any, cell_info: tuple[int, int, int]
    ) -> None:
        tag = self._t("context_menu")
        # Popups are only hidden when clicking elsewhere
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)

        with dpg.window(
            popup=True,
            min_size=(50, 20),
            no_saved_settings=True,
            tag=tag,
            on_close=lambda: dpg.delete_item(context_win),
        ) as context_win:
            dpg.add_menu_item(
                label=µ("Add rule", "menu"),
                callback=self._add_rule_for_cell,
                user_data=cell_info,
            )
            dpg.add_menu_item(
                label=µ("Delete rule", "menu"),
                callback=self._delete_rule_for_cell,
                user_data=cell_info,
            )

    def _open_edit_transition_dialog(
        self, sender: str, app_data: Any, rule: MusicTransitionRule
    ) -> None:
        tag = self._t(f"edit_rule_dialog_{id(rule)}")
        if dpg.does_item_exist(tag):
            dpg.focus_item(tag)
            return

        is_new = not rule
        if is_new:
            rule = deepcopy(self._rule_template)

        edit_transition_dialog(
            rule,
            self.targets,
            self._on_rule_changed,
            lock_sync_type=self._fixed_sync_type is not None,
            user_data=is_new,
            tag=tag,
        )
        center_window(tag, 0.2, 0.2)

    def _on_rule_changed(self, sender: str, rule: dict, is_new: bool) -> None:
        if is_new:
            self.rules.append(rule)
        if self._on_transition_rules_changed:
            self._on_transition_rules_changed(self.tag, self.rules, self._user_data)
        self.regenerate()

    # === Public ========================================================

    def remap_rule_targets(self, remap: Callable[[Any], Any]) -> None:
        """Update the source and destination ids of all rules, e.g. after a target
        was removed. remap returns None for ids that no longer exist. Rules that
        only referred to removed ids are dropped. Does not call the rules changed
        callback.
        """
        rules = []
        for rule in self.rules:
            src = [ref for ref in map(remap, rule.source_ids) if ref is not None]
            dst = [ref for ref in map(remap, rule.destination_ids) if ref is not None]
            if (rule.source_ids and not src) or (rule.destination_ids and not dst):
                continue

            rule.source_ids = src
            rule.destination_ids = dst
            rules.append(rule)

        self.rules = rules

    def regenerate(self) -> None:
        """Rebuild the full matrix from the node's current transition rules."""
        dpg.delete_item(self.tag, children_only=True, slot=0)
        dpg.delete_item(self.tag, children_only=True, slot=1)
        self._cells.clear()
        self._hovered_cell = 0
        dpg.push_container_stack(self.tag)

        children = [-1] + list(self.targets)
        cell_size = self._cell_size

        table_h = min(
            400, 60 + self._cell_size * 1.8 + len(self.targets) * (self._cell_size + 5)
        )
        dpg.configure_item(self.tag, height=table_h)

        # Row-label column (no header — header row shows destination IDs)
        dpg.add_table_column()

        for dst in children:
            dpg.add_table_column(
                label=self._id_label(dst),
                angled_header=True,
                width_fixed=True,
                init_width_or_weight=cell_size,
            )

        best_rules = self._find_best_rules(self.rules, children)

        for src in children:
            with dpg.table_row():
                dpg.add_text(self._id_label(src) + " ")

                for dst in children:
                    rule_idx, rule = best_rules.get((src, dst), (-1, None))

                    if rule:
                        color = self._get_rule_color(rule_idx)
                        cell_label = self._get_cell_label(rule)
                    else:
                        color = (60, 60, 60, 200)
                        cell_label = ""

                    btn = dpg.add_button(
                        label=cell_label,
                        width=cell_size - 4,
                        height=cell_size - 4,
                        callback=self._open_edit_transition_dialog,
                        user_data=rule,
                    )
                    dpg.bind_item_theme(btn, self._make_cell_theme(color))
                    dpg.bind_item_handler_registry(btn, self._t("cell_handlers"))
                    self._cells[btn] = (src, dst, rule_idx, rule)

        dpg.pop_container_stack()
