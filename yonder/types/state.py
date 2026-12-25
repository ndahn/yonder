from __future__ import annotations
from dataclasses import dataclass, field
from typing import ClassVar, TYPE_CHECKING

from yonder.hash import Hash
from yonder.enums import PropID
from .hirc_node import HIRCNode

if TYPE_CHECKING:
    from yonder import Soundbank


@dataclass(repr=False, eq=False)
class State(HIRCNode):
    """Property values a node applies while a state value is active.

    `parameters` holds the PropIDs of the affected properties, `values` the matching values. The properties should also be listed in the referencing node's `state_property_info`.
    """

    body_type: ClassVar[int] = 1
    entry_count: int = 0
    parameters: list[int] = field(default_factory=list)
    values: list[float] = field(default_factory=list)

    @classmethod
    def new(cls, nid: Hash, params: dict[PropID | str, float] = None) -> State:
        obj = cls(nid)

        if params:
            for prop, val in params.items():
                if isinstance(prop, str):
                    prop = PropID[prop]

                obj.set_param(prop, val)

        return obj

    def is_shared(self, bnk: Soundbank) -> bool:
        return bnk.tree.in_degree(self.id) > 1

    def has_param_for(self, prop: PropID) -> bool:
        return prop in self.parameters

    def get_param(self, prop: PropID, default: float = None) -> float:
        for i, p in enumerate(self.parameters):
            if p == prop:
                return self.values[i]

        return default

    def get_params(self) -> dict[PropID | int, float]:
        """All values by property. Properties yonder doesn't know are returned as ints."""
        return {
            (PropID(p) if p in PropID else p): v
            for p, v in zip(self.parameters, self.values)
        }

    def set_param(self, prop: PropID, value: float) -> None:
        for i, p in enumerate(self.parameters):
            if p == prop:
                self.values[i] = value
                return

        # Store plain ints, the serializer would write enums by name
        self.parameters.append(int(prop))
        self.values.append(value)

    def remove_param(self, prop: PropID) -> float:
        for i, p in enumerate(self.parameters):
            if p == prop:
                self.parameters.pop(i)
                return self.values.pop(i)

        return None

    def clear_params(self) -> None:
        self.parameters.clear()
        self.values.clear()

    def validate(self) -> None:
        if len(self.parameters) != len(self.values):
            raise ValueError(f"{self}: parameters and values must be the same length")
