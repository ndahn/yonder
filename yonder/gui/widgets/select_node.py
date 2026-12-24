from __future__ import annotations
from typing import Any, Callable, Iterable
from dearpygui import dearpygui as dpg

from yonder import HIRCNode
from yonder.types import Soundbank, ActorMixer, MusicSwitchContainer
from yonder.hash import lookup_name
from yonder.game.data import AmxData, build_bank_actormixer_summary
from yonder.gui import style
from yonder.gui.icons import Icons
from yonder.gui.helpers import center_window
from yonder.gui.localization import µ
from yonder.gui.dialogs.select_nodes_dialog import (
    select_nodes_dialog,
    select_actormixer,
)
from .dpg_item import DpgItem


def get_details_musicswitchcontainer(msc: MusicSwitchContainer) -> list[str]:
    return [µ("States:")] + [
        lookup_name(s.group_id, f"#{s.group_id}") for s in msc.arguments
    ]


def get_details_generic(node: HIRCNode) -> list[str]:
    details = [node.get_name()]

    if hasattr(node, "children"):
        details.append(µ("Children: {num}").format(num=len(node.children)))

    if hasattr(node, "properties") and node.properties:
        details.append(µ("Properties") + ":")
        for prop in node.properties:
            details.append(f" {prop}")

    if hasattr(node, "rtpcs") and node.rtpcs:
        details.append("RTPCs:")
        for rtpc in node.rtpcs:
            details.append(f" {rtpc}")

    return details


class add_select_node(DpgItem):
    def __init__(
        self,
        bnk: Soundbank = None,
        label: str = None,
        callback: Callable[[str, int | HIRCNode | list[HIRCNode], Any], None] = None,
        *,
        get_node_details: Callable[[HIRCNode], list[str]] = None,
        allow_select: bool = True,
        jump_to: Callable[[str, HIRCNode, Any], None] = None,
        create_new: Callable[[], HIRCNode] = None,
        multiple: bool = False,
        default: HIRCNode | str = None,
        node_type: type[HIRCNode] = None,
        node_filter: Callable[[HIRCNode], bool] = None,
        extra_query: str = None,
        readonly: bool = True,
        textbox_width: int = 0,
        parent: str = 0,
        tag: str = 0,
        user_data: Any = None,
    ) -> str:
        super().__init__(tag)

        if default and bnk and not isinstance(default, HIRCNode):
            default = bnk.get(default, default)

        self._bnk = bnk
        self._callback = callback
        self._selected_node = default
        self._user_data = user_data
        self._multiple = multiple
        self._readonly = readonly
        self._node_type = node_type
        self._node_filter = node_filter
        self._extra_query = extra_query
        self._get_node_details = get_node_details
        self._allow_select = allow_select
        self._jump_to = jump_to
        self._create_new = create_new

        self._build(label, default, readonly, textbox_width, parent)

    def destroy(self):
        self._delete_item(self._t("context_popup"))

    # === Build =================

    def _build(
        self,
        label: str,
        default: HIRCNode | str,
        readonly: bool,
        textbox_width: int,
        parent: str,
    ):
        with dpg.group(horizontal=True, parent=parent, tag=self.tag):
            dpg.add_input_text(
                default_value=str(default),
                decimal=True,
                readonly=readonly,
                enabled=not readonly,
                width=textbox_width,
                callback=self._on_node_edit,
                user_data=self._user_data,
                tag=self._t("text_input"),
            )

            if self._create_new:
                with dpg.popup(
                    dpg.last_item(), min_size=(100, 20), tag=self._t("context_popup")
                ):
                    dpg.add_menu_item(
                        label=µ("Create New"),
                        callback=lambda s, a, u: self._on_node_selected(
                            self.tag, self._create_new(), self._user_data
                        ),
                        tag=self._t("create_new_button"),
                    )

            if self._allow_select:
                dpg.add_image_button(
                    Icons.select16,
                    callback=self._select_node,
                    tag=self._t("select_button"),
                )

            if self._jump_to:
                dpg.add_image_button(
                    Icons.jump16,
                    callback=lambda s, a, u: self._jump_to(
                        self.tag, self._selected_node, self._user_data
                    ),
                    tag=self._t("jump_to_button"),
                )

            if label:
                dpg.add_text(label)

        self._update_widget_state()

    def _get_nodes(self, filt: str) -> Iterable[HIRCNode]:
        if self._extra_query:
            filt += " " + self._extra_query

        for node in self._bnk.query(filt, self._node_type):
            if self._node_type and not isinstance(node, self._node_type):
                continue

            if self._node_filter and not self._node_filter(node):
                continue

            yield node

    def _on_node_edit(self, sender: str, name: str, user_data: Any) -> None:
        if not name:
            node = 0
        else:
            node = self._bnk.get(name)
            if not node:
                name = name.removeprefix("#")
                if not name.isdigit():
                    # Not a valid node identifier
                    return

                # Ids of nodes in this bank resolve to the node so callbacks can check them
                node = self._bnk.get(int(name), int(name))

        self.selected_node = node
        if self._callback:
            self._callback(self.tag, node, user_data)

    def _on_node_selected(self, sender: str, node: HIRCNode, user_data: Any) -> None:
        self.selected_node = node
        if self._callback:
            self._callback(self.tag, node, self._user_data)

    def _select_node(
        self,
    ) -> None:
        tag = self._t("select_node_dialog")
        if dpg.does_item_exist(tag):
            dpg.focus_item(tag)
            return

        select_nodes_dialog(
            self._get_nodes,
            self._on_node_selected,
            get_node_details=self._get_node_details,
            multiple=self._multiple,
            user_data=self._user_data,
            tag=tag,
        )
        center_window(tag, 0.2, 0.2)

    def _update_widget_state(self) -> None:
        if isinstance(self._selected_node, HIRCNode):
            dpg.bind_item_theme(self._t("text_input"), style.themes.node_link_enabled)
            if self._jump_to:
                dpg.configure_item(
                    self._t("jump_to_button"), tint_color=style.white, enabled=True
                )
        else:
            dpg.bind_item_theme(self._t("text_input"), style.themes.node_link_disabled)
            if self._jump_to:
                dpg.configure_item(
                    self._t("jump_to_button"),
                    tint_color=style.light_grey,
                    enabled=False,
                )

    # === Public accessors =================

    def set_bank(self, bnk: Soundbank, fire_callback: bool = True) -> None:
        # Update the bank and keep the node selected if it still exists in that bank
        nid = self.selected_node
        if isinstance(nid, HIRCNode):
            nid = nid.id

        self._bnk = bnk
        if bnk:
            self.selected_node = bnk.get(nid)

        if fire_callback and self._callback:
            self._callback(self.tag, self.selected_node, self._user_data)

    @property
    def selected_node(self) -> int | HIRCNode:
        node = self._selected_node

        if self._bnk and not isinstance(self._selected_node, HIRCNode):
            node = self._bnk.get(node, node)

        return node

    @selected_node.setter
    def selected_node(self, node: int | HIRCNode) -> None:
        dpg.set_value(self._t("text_input"), str(node))
        self._selected_node = node
        self._update_widget_state()


class add_select_actormixer(add_select_node):
    def __init__(
        self,
        bnk: Soundbank = None,
        label: str = None,
        callback: Callable[[str, AmxData | list[AmxData], Any], None] = None,
        *,
        amx_filter: Callable[[ActorMixer], bool] = None,
        current_bank_only: bool = False,
        multiple: bool = False,
        default: ActorMixer | int = None,
        readonly: bool = True,
        textbox_width: int = 0,
        parent: str = 0,
        tag: str = 0,
        user_data: Any = None,
    ) -> str:
        super().__init__(
            bnk,
            label,
            callback,
            multiple=multiple,
            default=default,
            readonly=readonly,
            textbox_width=textbox_width,
            parent=parent,
            tag=tag,
            user_data=user_data,
        )

        self._amx_filter = amx_filter
        self._current_bank_only = current_bank_only

    def _select_node(self):
        if self._bnk:
            bank_name = self._bnk.name
            extra = {bank_name: build_bank_actormixer_summary(self._bnk)}
            top = [bank_name]
        else:
            bank_name = None
            extra = None
            top = None

        select_actormixer(
            self._on_node_selected,
            default_summary_key=bank_name,
            extra_summaries=extra,
            top_banks=top,
            multiple=self._multiple,
            user_data=self._user_data,
        )

    def _on_node_selected(self, sender: str, info: AmxData, user_data: Any) -> None:
        dpg.set_value(self._t("text_input"), lookup_name(info.nid, f"#{info.nid}"))
        self._selected_node = info.nid
        if self._callback:
            self._callback(self.tag, info, self._user_data)
