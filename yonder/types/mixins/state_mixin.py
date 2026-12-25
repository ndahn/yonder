from __future__ import annotations
from typing import TYPE_CHECKING

from yonder.hash import Hash, calc_hash
from yonder.types.base_types import (
    StateChunk,
    StateGroupChunk,
    StatePropertyInfo,
    AkState,
)
from yonder.enums import PropID, RtpcAccum

if TYPE_CHECKING:
    from yonder import Soundbank
    from yonder.types.state import State


# NOTE: mixed class must expose a "states" member
# (node) -> StatePropertyInfo & StateChunk -> StateGroupChunk -> AkState -> State
# States store their values by PropID, which should be listed in the StatePropertyInfo
class StateMixin:
    # Dummies, just for the type checker
    states: StateChunk

    def get_free_properties(self) -> list[PropID]:
        used = {p.property for p in self.states.state_property_info}
        return [p for p in PropID if p not in used]

    def get_controlled_properties(self) -> list[PropID]:
        return [p.property for p in self.states.state_property_info]

    def get_states_affecting_property(
        self, bnk: Soundbank, prop: PropID
    ) -> dict[int, list[AkState]]:
        if not self.states.get_property_info(prop):
            return {}

        ret = {}
        for group in self.states.state_group_chunks:
            affecting = []
            for state_value in group.states:
                state: State = bnk.get(state_value.state_instance_id)
                if state and state.has_param_for(prop):
                    affecting.append(state_value)

            if affecting:
                ret[group.state_group_id] = affecting

        return ret

    def get_state(
        self,
        bnk: Soundbank,
        state_group_id: Hash,
        state_value_id: Hash,
        unique: bool = True,
    ) -> State:
        from yonder.types.state import State

        if isinstance(state_group_id, str):
            state_group_id = calc_hash(state_group_id)

        if isinstance(state_value_id, str):
            state_value_id = calc_hash(state_value_id)

        # Locate state group
        for group in self.states.state_group_chunks:
            if group.state_group_id == state_group_id:
                break
        else:
            group = StateGroupChunk(state_group_id)
            self.states.state_group_chunks.append(group)

        # Check if state value is already present
        for value in group.states:
            if value.state_id == state_value_id:
                break
        else:
            value = AkState(state_value_id, 0)
            group.states.append(value)

        # Locate the state object
        state_obj = bnk.get(value.state_instance_id)
        if state_obj and unique:
            if state_obj.is_shared(bnk):
                # It's shared with other nodes, don't use it
                state_obj = None

        if not state_obj:
            state_obj = State(bnk.new_id())
            value.state_instance_id = state_obj.id
            bnk.add_nodes(state_obj)

        return state_obj

    def remove_ctrl_state(
        self, bnk: Soundbank, state_group_id: Hash, *state_value_ids: Hash
    ) -> None:
        if isinstance(state_group_id, str):
            state_group_id = calc_hash(state_group_id)

        state_value_ids = list(state_value_ids)
        for idx, value_id in enumerate(state_value_ids):
            if isinstance(value_id, str):
                state_value_ids[idx] = calc_hash(value_id)

        # Locate state group
        for group in self.states.state_group_chunks:
            if group.state_group_id == state_group_id:
                break
        else:
            return

        def matches(value: AkState) -> bool:
            return not state_value_ids or value.state_id in state_value_ids

        removed = [v for v in group.states if matches(v)]
        group.states = [v for v in group.states if not matches(v)]

        del_states = []
        for value in removed:
            state: State = bnk.get(value.state_instance_id)
            if state and not state.is_shared(bnk):
                del_states.append(state)

        if del_states:
            bnk.delete_nodes(*del_states)

    def remove_ctrl_property(self, bnk: Soundbank, property: PropID) -> None:
        info = self.states.get_property_info(property)
        if not info:
            return

        self.states.state_property_info.remove(info)

        for group in self.states.state_group_chunks:
            del_values = set()
            del_states = []

            for val_idx, value in enumerate(group.states):
                state_obj: State = bnk.get(value.state_instance_id)

                if not state_obj:
                    continue

                if not state_obj.has_param_for(property):
                    continue

                state_obj.remove_param(property)
                if not state_obj.parameters:
                    # Mark empty states and state values for deletion
                    del_values.add(val_idx)
                    del_states.append(state_obj)

            # Empty groups are allowed to remain
            group.states = [
                s for i, s in enumerate(group.states) if i not in del_values
            ]
            bnk.delete_nodes(*del_states)

    def set_state_ctrl(
        self,
        bnk: Soundbank,
        state_group_id: Hash,
        state_value_id: Hash,
        modifiers: dict[PropID, tuple[float | None, bool]],
        *,
        update: bool = False,
        unique: bool = True,
    ) -> State:
        """Apply property values while the given state value is active.

        Parameters
        ----------
        bnk : Soundbank
            The soundbank to add new State nodes to.
        state_group_id : Hash
            The state group to react to.
        state_value_id : Hash
            The state value to react to.
        modifiers : dict[PropID, tuple[float | None, bool]]
            Maps properties to their value and whether the value is in dB. A value of None only registers the property as state controlled.
        update : bool, default=False
            Keep values of the State that are not part of `modifiers`.
        unique : bool, default=True
            Don't modify State nodes shared with other nodes.

        Returns
        -------
        State
            The State node holding the values.
        """
        state_obj = self.get_state(bnk, state_group_id, state_value_id, unique=unique)
        if not update:
            state_obj.clear_params()

        for prop, (val, in_db) in modifiers.items():
            if not self.states.get_property_info(prop):
                self.states.state_property_info.append(
                    StatePropertyInfo(
                        prop,
                        RtpcAccum.Additive,
                        1 if in_db else 0,
                    )
                )

            if val is not None:
                state_obj.set_param(prop, val)

        return state_obj
