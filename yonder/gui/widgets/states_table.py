from typing import Any, Callable
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode, Hash, lookup_name
from yonder.types.state import State
from yonder.types.base_types import (
    StateChunk,
    StateGroupChunk,
    StatePropertyInfo,
    AkState,
)
from yonder.types.mixins import StateMixin
from yonder.enums import PropID, RtpcAccum, SyncType
from yonder.gui.localization import µ
from .editable_table import add_widget_table
from .hash_widget import add_hash_widget
from .dpg_item import DpgItem
from .select_node import add_select_node


# Inherit the StateMixin so we can use its helpers
class add_states_table(StateMixin, DpgItem):
    """Widget to give access to and edit state chunks. States work as global variables
    that can be set by the game to control how audio is played.

    Parameters
    ----------
    bnk : Soundbank
        Used to allocate new IDs for added RTPCs.
    states : StateChunk
        Initial states; mutated directly by the widget.
    on_value_changed : callable
        Fired as ``on_value_changed(tag, states, user_data)`` on any edit.
    jump_to : callable
        Lets the user jump to referenced State objects if provided.
    label : str, optional
        Text label rendered above the table.
    tag : int or str
        Explicit tag; auto-generated if 0 or None.
    user_data : any
        Passed through to ``on_value_changed``.
    """

    def __init__(
        self,
        bnk: Soundbank,
        states: StateChunk,
        on_value_changed: Callable[[str, StateChunk, Any], None],
        *,
        jump_to: Callable[[str, HIRCNode, Any], None] = None,
        label: str = "States",
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        # Keep public to conform to the StateMixin
        self.states = states

        self._bnk = bnk
        self._on_value_changed = on_value_changed
        self._user_data = user_data
        self._jump_to = jump_to
        # Popups are not part of the rows they belong to, item -> popup
        self._popups: dict[str | int, str] = {}

        if label:
            dpg.add_text(label)

        self._properties_table: add_widget_table = None
        self._states_table: add_widget_table = None
        self._build()

    def destroy(self):
        for popup in self._popups.values():
            self._delete_item(popup)

    # === Internal ======================================================

    def _build(self) -> None:
        with dpg.child_window(auto_resize_y=True, border=False, tag=self._tag):
            with dpg.tree_node(label=µ("Controlled Properties"), span_full_width=True):
                self._properties_table = add_widget_table(
                    self.states.state_property_info,
                    self._property_to_row,
                    new_item=self._new_property,
                    on_add=self._on_property_added,
                    on_remove=self._on_property_removed,
                    header_row=True,
                    columns=[
                        µ("Property"),
                        µ("Accumulation"),
                        µ("in dB"),
                        µ("Affected by"),
                    ],
                    column_weights=(100, 100, 30, 30),
                    add_item_label=µ("+ Property"),
                    tag=self._t("properties_table"),
                )

            with dpg.tree_node(
                label=µ("State Groups"), span_full_width=True, default_open=True
            ):
                self._states_table = add_widget_table(
                    self.states.state_group_chunks,
                    self._state_group_to_row,
                    new_item=self._new_state_group,
                    on_add=self._on_state_group_added,
                    on_remove=self._on_state_group_removed,
                    add_item_label=µ("+ State Group"),
                    tag=self._t("states_table"),
                )

    def _make_setter(
        self,
        obj: Any,
        field: str,
        transformer: Callable[[Any], Any] = None,
        callback: Callable[[str, tuple, Any], None] = None,
    ) -> Callable:
        def cb(sender: str, new_val: Any, cb_user_data: Any) -> None:
            if transformer:
                new_val = transformer(new_val)
            setattr(obj, field, new_val)
            if callback:
                callback(sender, (obj, field, new_val), cb_user_data)

            if self._on_value_changed:
                self._on_value_changed(self._tag, self.states, self._user_data)

        return cb

    def _bind_hash_context_menu(
        self, item_tag: str, obj: Any, attr: str, label: str
    ) -> None:
        def update_label(
            sender: str,
            info: tuple[StateGroupChunk, str, tuple[Hash, str]],
            user_data: Any,
        ) -> None:
            h = info[2]
            name = lookup_name(h, f"#{h}")
            dpg.set_item_label(item_tag, name)

        # Rows are rebuilt whenever a table refreshes, which leaves their popups
        for item, old_popup in list(self._popups.items()):
            if not dpg.does_item_exist(item):
                self._delete_item(old_popup)
                del self._popups[item]

        popup = self._t(f"{item_tag}_popup")
        with dpg.popup(
            item_tag,
            mousebutton=dpg.mvMouseButton_Right,
            min_size=(100, 50),
            tag=popup,
        ):
            add_hash_widget(
                getattr(obj, attr),
                self._make_setter(obj, attr, lambda h: h[0], update_label),
                horizontal=False,
                string_label=label,
                width=120,
            )

        self._popups[item_tag] = popup

    # === Properties ======================================================

    def _property_to_row(self, prop: StatePropertyInfo, idx: int) -> None:
        dpg.add_combo(
            [p.name for p in self.get_free_properties()],
            default_value=prop.property.name,
            # Refresh so the other rows no longer offer the property
            callback=self._make_setter(
                prop, "property", lambda s: PropID[s], lambda *_: self.refresh()
            ),
            width=-1,
            user_data=idx,
        )
        dpg.add_combo(
            [a.name for a in RtpcAccum],
            default_value=prop.accum_type.name,
            callback=self._make_setter(prop, "accum_type", lambda s: RtpcAccum[s]),
            width=-1,
            user_data=idx,
        )
        dpg.add_checkbox(
            default_value=(prop.in_db == 1),
            callback=self._make_setter(prop, "in_db", lambda b: int(b)),
            user_data=idx,
        )
        num_affecting_states = len(
            self.get_states_affecting_property(self._bnk, prop.property)
        )
        dpg.add_text(num_affecting_states)

    def _new_property(self, done: Callable[[StatePropertyInfo], None]) -> None:
        available = self.get_free_properties()
        if not available:
            return

        done(StatePropertyInfo(sorted(available)[0], RtpcAccum.Additive, 0))

    def _on_property_added(
        self,
        sender: str,
        info: tuple[int, StatePropertyInfo, list[StatePropertyInfo]],
        user_data: Any,
    ) -> None:
        self.states.state_property_info.append(info[1])

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    def _on_property_removed(
        self,
        sender: str,
        info: tuple[int, StatePropertyInfo, list[StatePropertyInfo]],
        user_data: Any,
    ) -> None:
        from yonder.gui.dialogs.choice_dialog import simple_choice_dialog

        self.states.state_property_info.pop(info[0])

        # Let the user decide what to do with states that still hold values for the property
        def choice_callback(sender: str, idx: int, cb_user_data: Any) -> None:
            if idx == 0:
                # Update all affected states
                self.update_states_on_property_removal(info[1].property, True)
                self.refresh()
            elif idx == 1:
                # Update affected non-shared states
                self.update_states_on_property_removal(info[1].property, False)
                self.refresh()

        simple_choice_dialog(
            µ("Remove the property's values from affected states?"),
            [µ("All"), µ("Non-shared"), µ("No")],
            choice_callback,
            title=µ("Property removed"),
        )

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    # === State Groups ======================================================

    def _state_group_to_row(self, group: StateGroupChunk, idx: int) -> None:
        name = lookup_name(group.state_group_id, f"#{group.state_group_id}")

        with dpg.tree_node(label=name, span_full_width=True) as tree_node:
            dpg.add_combo(
                [s.name for s in SyncType],
                default_value=group.sync_type.name,
                label=µ("Synchronization"),
                width=200,
                callback=self._make_setter(group, "sync_type", lambda s: SyncType[s]),
                user_data=group,
            )

            add_widget_table(
                group.states,
                self._state_value_to_row,
                new_item=self._create_state_value,
                on_add=self._on_state_value_added,
                on_remove=self._on_state_value_removed,
                add_item_label=µ("+ State Value"),
                user_data=group,
            )

        # Connect edit dialog
        self._bind_hash_context_menu(
            tree_node, group, "state_group_id", µ("State Group")
        )

    def _new_state_group(self, done: Callable[[StateGroupChunk], None]) -> None:
        done(StateGroupChunk())

    def _on_state_group_added(
        self,
        sender: str,
        info: tuple[int, StateGroupChunk, list[StateGroupChunk]],
        user_data: Any,
    ) -> None:
        self.states.state_group_chunks.append(info[1])

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    def _on_state_group_removed(
        self,
        sender: str,
        info: tuple[int, StateGroupChunk, list[StateGroupChunk]],
        user_data: Any,
    ) -> None:
        self.states.state_group_chunks.pop(info[0])

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    # === States ======================================================

    def _state_value_to_row(self, state_value: AkState, idx: int) -> None:
        name = lookup_name(state_value.state_id, f"#{state_value.state_id}")

        state: State = self._bnk.get(state_value.state_instance_id)
        properties = self.get_controlled_properties()
        longest_prop = max((len(p.name) for p in properties), default=0)

        if state:
            referees = len(list(self._bnk.tree.predecessors(state.id)))
        else:
            referees = "?"

        def new_state() -> State:
            new = State(self._bnk.new_id())
            self._bnk.add_nodes(new)
            return new

        with dpg.tree_node(label=name, span_full_width=True) as tree_node:
            # TODO Should we enforce 1:1 relationships to states?
            add_select_node(
                self._bnk,
                µ("State").format(num_references=referees),
                self._make_setter(state_value, "state_instance_id", lambda n: n.id),
                jump_to=self._jump_to,
                create_new=new_state,
                get_node_details=self._get_state_summary,
                default=state_value.state_instance_id,
                textbox_width=300,
                node_type=State,
                user_data=idx,
            )
            dpg.add_spacer(height=5)

            if state:
                for prop in properties:
                    has_override = state.has_param_for(prop)
                    value_widget_id = self._get_state_prop_value_widgets(state, prop)[
                        -1
                    ]

                    enabled = bool(state)
                    value = state.get_param(prop, 0.0)

                    with dpg.group(horizontal=True):
                        dpg.add_text(prop.name.rjust(longest_prop))
                        dpg.add_checkbox(
                            # label=prop.name.ljust(longest_prop),
                            default_value=has_override,
                            enabled=enabled,
                            callback=self._set_state_property_override,
                            user_data=(state, prop),
                        )
                        dpg.add_input_float(
                            default_value=value,
                            width=220,
                            enabled=has_override,
                            callback=self._set_state_property_value,
                            user_data=(state, prop),
                            tag=value_widget_id,
                        )
            else:
                dpg.add_text(µ("(state node not found)"))

            dpg.add_spacer(height=3)

        # Connect edit dialog
        self._bind_hash_context_menu(
            tree_node, state_value, "state_id", µ("State Value")
        )

    def _get_state_prop_value_widgets(self, state: State, prop: PropID) -> list[str]:
        offset = 0
        ret = [self._t(f"{state.id}_{prop.name}_#{offset}")]

        while dpg.does_item_exist(ret[-1]):
            offset += 1
            ret.append(self._t(f"{state.id}_{prop.name}_#{offset}"))

        return ret

    def _set_state_property_override(
        self, sender: str, connected: bool, info: tuple[State, PropID]
    ) -> None:
        state, prop = info

        if prop not in self.get_controlled_properties():
            raise RuntimeError(
                f"Requested to update connection for {prop}, but property is not controlled by state chunk"
            )

        value_widgets = self._get_state_prop_value_widgets(state, prop)[:-1]
        value = dpg.get_value(value_widgets[-1])

        if connected:
            if state.has_param_for(prop):
                raise RuntimeError(
                    f"State {state} is already connected to {prop}, this should not happen"
                )

            state.set_param(prop, value)

            for widget in value_widgets:
                dpg.configure_item(widget, enabled=True, default_value=value)
        else:
            if not state.has_param_for(prop):
                raise RuntimeError(
                    f"State {state} is already disconnected from {prop}, this should not happen"
                )

            state.remove_param(prop)

            for widget in value_widgets:
                dpg.disable_item(widget)

    def _set_state_property_value(
        self, sender: str, new_val: float, info: tuple[State, PropID]
    ) -> None:
        state, prop = info

        if prop not in self.get_controlled_properties():
            raise RuntimeError(
                f"Requested to update state value for {prop}, but property is not controlled by state chunk"
            )

        state.set_param(prop, new_val)

    def _create_state_value(self, done: Callable[[AkState], None]) -> None:
        done(AkState())

    def _on_state_value_added(
        self,
        sender: str,
        info: tuple[int, AkState, list[AkState]],
        group: StateGroupChunk,
    ) -> None:
        group.states.append(info[1])

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    def _on_state_value_removed(
        self,
        sender: str,
        info: tuple[int, AkState, list[AkState]],
        group: StateGroupChunk,
    ) -> None:
        group.states.pop(info[0])

        if self._on_value_changed:
            self._on_value_changed(self.tag, self.states, self._user_data)

    def _get_state_summary(self, state: State) -> list[str]:
        ret = []

        for prop, val in state.get_params().items():
            label = prop.name if isinstance(prop, PropID) else f"(p{prop})"
            ret.append(f"{label}: {val}")

        return ret

    # === Public ======================================================

    def refresh(self) -> None:
        self._properties_table.refresh()
        self._states_table.refresh()

    def update_states_on_property_removal(
        self, prop: PropID, include_shared: bool = False
    ) -> None:
        for group in self.states.state_group_chunks:
            for aks in group.states:
                if (
                    not include_shared
                    and self._bnk.tree.in_degree(aks.state_instance_id) > 1
                ):
                    continue

                state: State = self._bnk.get(aks.state_instance_id)
                if not state:
                    continue

                state.remove_param(prop)
