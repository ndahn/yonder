"""Tests on real, unpacked soundbanks.

Game data is not part of the repository, so these only run when the YONDER_TEST_BANKS
environment variable points to some unpacked banks (see README).
"""

from __future__ import annotations
import json
from functools import cache
from pathlib import Path

import networkx as nx
import pytest

from yonder.hash import calc_hash
from yonder.types import HIRCNode, Soundbank, State, UnknownObject
from yonder.types.serialization import verify_values

from helpers import strip_sizes


@cache
def _load(path: Path) -> tuple[dict, Soundbank]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data, Soundbank.load(path)


def _normalize_ids(data):
    """Write all object IDs as hashes, yonder writes known names as strings instead."""
    if isinstance(data, dict):
        if data.keys() == {"String"}:
            return {"Hash": calc_hash(data["String"])}
        return {k: _normalize_ids(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_normalize_ids(x) for x in data]
    return data


def test_roundtrip_is_lossless(real_bank_path: Path):
    data, bnk = _load(real_bank_path)
    out = json.loads(json.dumps(bnk.to_dict()))

    assert _normalize_ids(strip_sizes(out)) == _normalize_ids(strip_sizes(data))


def test_value_types(real_bank_path: Path):
    _, bnk = _load(real_bank_path)
    for sec in bnk.sections.values():
        verify_values(sec, True)


def test_node_roundtrip(real_bank_path: Path):
    _, bnk = _load(real_bank_path)
    for node in bnk:
        data = json.loads(json.dumps(node.to_dict()))
        other = HIRCNode.from_dict(json.loads(json.dumps(data)))
        assert type(other) is type(node)
        assert other.to_dict() == data


@pytest.mark.xfail(
    strict=False,
    reason="BUG: effects are loaded as UnknownObject (only fails on banks with effects)",
)
def test_all_node_types_known(real_bank_path: Path):
    _, bnk = _load(real_bank_path)
    known = {c.__name__ for c in _all_subclasses(HIRCNode)}
    unknown = {n.node_type for n in bnk if isinstance(n, UnknownObject)}

    assert not (unknown & known)


def _all_subclasses(cls: type) -> set[type]:
    ret = set()
    for sub in cls.__subclasses__():
        ret.add(sub)
        ret |= _all_subclasses(sub)
    return ret


def test_state_params_are_prop_ids(real_bank_path: Path):
    """Every parameter of a State must be one of the properties its owners control."""
    _, bnk = _load(real_bank_path)

    for node in bnk:
        if isinstance(node, State) or not hasattr(node, "states"):
            continue

        controlled = {int(p.property) for p in node.states.state_property_info}
        for group in node.states.state_group_chunks:
            for value in group.states:
                state = bnk.get(value.state_instance_id)
                if state:
                    assert set(state.parameters) <= controlled, f"{node} -> {state}"


def test_state_api_matches_data(real_bank_path: Path):
    _, bnk = _load(real_bank_path)

    for node in bnk:
        if isinstance(node, State) or not hasattr(node, "states"):
            continue

        controlled = node.get_controlled_properties()
        for group in node.states.state_group_chunks:
            for value in group.states:
                state = bnk.get(value.state_instance_id)
                if state:
                    for prop, val in state.get_params().items():
                        assert prop in controlled
                        assert state.get_param(prop) == val


def test_solve_and_verify(real_bank_path: Path):
    bnk = Soundbank.load(real_bank_path)
    assert nx.is_directed_acyclic_graph(bnk.tree)

    bnk.solve()
    assert bnk.verify() <= 1
