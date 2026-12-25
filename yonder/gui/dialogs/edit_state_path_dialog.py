from typing import Any, Callable
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode
from yonder.hash import lookup_name
from yonder.game import get_selected_game
from yonder.types.base_types import GameSync
from yonder.gui import style
from yonder.gui.localization import µ
from yonder.gui.widgets import DpgItem, add_select_node, add_state_value_input
from yonder.gui.widgets.select_node import get_details_generic


class edit_state_path_dialog(DpgItem):
    """A dialog for entering a state path into a ``MusicSwitchContainer``.

    Renders one input field per container argument, pre-filled from
    ``state_path`` if provided. Optionally shows a node reference picker for
    the target leaf node. On confirm, parses keys (optionally converting to
    raw integer hashes) and calls ``callback``.

    Parameters
    ----------
    bnk : Soundbank
        Used to query available leaf nodes.
    arguments : list[str]
        The arguments that define the path fields.
    callback : callable
        Called as ``callback(tag, keys, leaf_node_id)`` on confirm.
    state_path : list of str, optional
        Pre-filled values; must match ``len(node.arguments)`` if given.
    hide_node_id : bool
        Omit the leaf node reference picker when True.
    node_id : int, optional
        Pre-selected leaf node ID.
    node_filter : callable, optional
        Limits the nodes the leaf node picker offers.
    raw : bool
        Pass the keys as integer hashes to ``callback`` instead of names.
    modal : bool
        If True, the dialog will be modal.
    title : str
        Window title bar label.
    tag : int or str, optional
        Explicit tag; auto-generated if None. Existing item is deleted first.
    """

    def __init__(
        self,
        bnk: Soundbank,
        arguments: list[int | str | GameSync],
        callback: Callable[[str, list[str] | list[int], int], None],
        *,
        state_path: list[str] = None,
        hide_node_id: bool = False,
        node_id: int = None,
        node_filter: Callable[[HIRCNode], bool] = None,
        raw: bool = False,
        modal: bool = True,
        title: str = "Edit State Path",
        tag: str = None,
    ) -> None:
        if tag and dpg.does_item_exist(tag):
            dpg.delete_item(tag)

        super().__init__(tag)

        if state_path and len(state_path) != len(arguments):
            raise ValueError(
                "State path must have the same length as MusicSwitchContainer arguments"
            )

        arguments = list(arguments)
        for idx, arg in enumerate(arguments):
            if isinstance(arg, GameSync):
                arguments[idx] = arg.group_id

        self._bnk = bnk
        self._arguments = arguments
        self._callback = callback
        self._state_path = state_path
        self._hide_node_id = hide_node_id
        self._node_filter = node_filter
        self._raw = raw
        self._leaf_node_id: int = node_id or 0
        self._window: str = None
        self._state_inputs: dict[int, add_state_value_input] = {}

        self._build(title, state_path, hide_node_id, node_id, modal)

    # === Build =========================================================

    def _get_name(self, arg: int | str | GameSync) -> str:
        if isinstance(arg, GameSync):
            arg = arg.group_id

        if isinstance(arg, int):
            return lookup_name(arg, f"#{arg}")

        return arg

    def _build(
        self,
        title: str,
        state_path: list[str],
        hide_node_id: bool,
        node_id: int,
        modal: bool,
    ) -> None:
        with dpg.window(
            label=title,
            width=400,
            height=400,
            autosize=True,
            no_saved_settings=True,
            modal=modal,
            tag=self._tag,
            on_close=lambda: dpg.delete_item(self._window),
        ) as self._window:
            # All branches have the same length
            game_states = get_selected_game().game_syncs.states
            for i, arg in enumerate(self._arguments):
                name = self._get_name(arg)
                values = ["*"] + game_states.get(name, [])

                widget = add_state_value_input(
                    values,
                    None,
                    label=name,
                    default_value=state_path[i] if state_path else "*",
                    custom_values={"*": 0},
                    tag=self._t(f"arg_{name}"),
                )
                self._state_inputs[arg] = widget

            dpg.add_spacer(height=3)
            if not hide_node_id:
                with dpg.group(horizontal=True):
                    dpg.add_checkbox(
                        default_value=True,
                        tag=self._t("node_enabled"),
                    )
                    add_select_node(
                        self._bnk,
                        "Node",
                        self._on_node_selected,
                        get_node_details=get_details_generic,
                        node_filter=self._node_filter,
                        default=node_id or 0,
                        textbox_width=255,
                        tag=self._t("node"),
                    )

            dpg.add_separator()
            dpg.add_spacer(height=2)
            dpg.add_text(show=False, tag=self._t("notification"), color=style.red)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=µ("Okay", "button"),
                    callback=self._on_okay,
                    tag=self._t("button_okay"),
                )

    # === DPG callbacks =================================================

    def _on_node_selected(
        self, sender: str, leaf_node: int | HIRCNode, ud: Any
    ) -> None:
        if isinstance(leaf_node, HIRCNode):
            leaf_node = leaf_node.id
        self._leaf_node_id = leaf_node

    def _on_okay(self) -> None:
        node_enabled = dpg.get_value(self._t("node_enabled"))
        if not self._hide_node_id and node_enabled and self._leaf_node_id <= 0:
            self.show_message(µ("Leaf node ID not set", "msg"))
            return

        keys: list[int | str] = []
        for arg in self._arguments:
            widget = self._state_inputs[arg]
            if not widget.string_value:
                self.show_message(µ("Keys must not be empty", "msg"))
                return

            # Labels keep "*" and new names, see parse_state_path
            keys.append(widget.value if self._raw else widget.string_value)

        self.show_message()
        self._callback(self._tag, keys, self._leaf_node_id)
        dpg.delete_item(self._window)

    # === Public ========================================================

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
