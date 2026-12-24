"""Creating nodes from scratch, the way the "Isolated Node" dialog does it.

The dialog calls `cls.new(**args)` with the defaults of `new`'s signature (None for
arguments without a default), so every node type must produce valid, serializable data
from those defaults alone.
"""

from __future__ import annotations
from typing import Any

import pytest

from yonder.enums import ActionScope, ActionType, PropID
from yonder.types import Action, Attenuation, HIRCNode, Soundbank, UnknownObject
from yonder.types.action import get_params_for_action
from yonder.types.base_types import ConeParams
from yonder.types.serialization import verify_values
from yonder.util import get_function_spec

from helpers import json_roundtrip


def _concrete_node_types() -> list[type[HIRCNode]]:
    ret = []
    todo = list(HIRCNode.__subclasses__())

    while todo:
        cls = todo.pop(0)
        todo.extend(cls.__subclasses__())

        if cls.__name__.startswith("_") or cls is UnknownObject:
            continue

        ret.append(cls)

    return sorted(ret, key=lambda c: c.__name__)


NODE_TYPES = _concrete_node_types()

# Arguments without defaults which a user would have to fill in
REQUIRED_ARGS: dict[str, dict[str, Any]] = {
    "SwitchContainer": {
        "switch_group": "yonder_test_switch_group",
        "switch_states": {"yonder_test_state": 12345},
    },
    "MusicSwitchContainer": {"arguments": []},
}

# Known bugs in the constructors, keyed by type name
KNOWN_BUGS: dict[str, str] = {
    "Attenuation": "BUG: Attenuation.new sets is_cone_enabled as bool and "
    "curves_to_use as tuple",
}

_EFFECT_BUG = (
    "BUG: HIRCNode.from_dict only checks direct subclasses, so effects are loaded "
    "as UnknownObject"
)

# Known bugs that only show once a node is deserialized again
KNOWN_LOAD_BUGS: dict[str, str] = KNOWN_BUGS | {
    "EffectCustom": _EFFECT_BUG,
    "EffectShareSet": _EFFECT_BUG,
}


def _make_isolated_node(cls: type[HIRCNode], nid: int = 12345) -> HIRCNode:
    spec = get_function_spec(cls.new, None)
    args = {name: arg.default for name, arg in spec.items()}
    args.update(REQUIRED_ARGS.get(cls.__name__, {}))
    args["nid"] = nid
    return cls.new(**args)


def _node_type_params(cls_list: list[type], known_bugs: dict[str, str]) -> list:
    params = []
    for cls in cls_list:
        marks = []
        if cls.__name__ in known_bugs:
            marks.append(
                pytest.mark.xfail(strict=True, reason=known_bugs[cls.__name__])
            )
        params.append(pytest.param(cls, id=cls.__name__, marks=marks))
    return params


def test_all_node_types_found():
    names = {c.__name__ for c in NODE_TYPES}
    assert {"Sound", "Action", "Event", "EffectCustom", "EffectShareSet"} <= names


def test_body_types_are_unique():
    body_types = [c.body_type for c in NODE_TYPES]
    assert 0 not in body_types
    assert len(body_types) == len(set(body_types))


@pytest.mark.parametrize(
    "cls", _node_type_params([c for c in NODE_TYPES if c is not Action], KNOWN_BUGS)
)
def test_isolated_node_has_valid_types(cls: type[HIRCNode]):
    node = _make_isolated_node(cls)
    assert type(node) is cls
    assert node.id == 12345
    verify_values(node, True)


@pytest.mark.parametrize(
    "cls",
    _node_type_params([c for c in NODE_TYPES if c is not Action], KNOWN_LOAD_BUGS),
)
def test_isolated_node_roundtrip(cls: type[HIRCNode]):
    node = _make_isolated_node(cls)
    data = json_roundtrip(node.to_dict())
    other = HIRCNode.from_dict(json_roundtrip(data))

    assert type(other) is cls
    assert other.to_dict() == data
    verify_values(other, True)


@pytest.mark.parametrize(
    "cls",
    _node_type_params([c for c in NODE_TYPES if c is not Action], KNOWN_LOAD_BUGS),
)
def test_isolated_node_save_and_reload(cls: type[HIRCNode], empty_bank: Soundbank):
    node = _make_isolated_node(cls, empty_bank.new_id())
    empty_bank.add_nodes(node)
    empty_bank.save(backup=False)

    reloaded = Soundbank.load(empty_bank.json_path)
    other = reloaded[node.id]
    assert type(other) is cls
    assert other.to_dict() == node.to_dict()


def test_attenuation_without_cone():
    node = Attenuation.new(12345)
    assert node.is_cone_enabled == 0
    assert node.get_cone_attenuation_factor(180.0) == 0.0


@pytest.mark.xfail(strict=True, reason=KNOWN_BUGS["Attenuation"])
def test_attenuation_with_cone_types():
    node = Attenuation.new(12345, cone_params=ConeParams(90.0, 180.0, -10.0))
    assert node.is_cone_enabled == 1
    verify_values(node, True)


# === Actions ===========================================================


@pytest.mark.parametrize(
    "action_type",
    Action.supported_types(),
    ids=lambda t: t.name,
)
def test_action_new_roundtrip(action_type: ActionType):
    action = Action.new(12345, action_type, 54321)
    assert action.action_type_enum == action_type
    assert action.external_id == 54321
    verify_values(action, True)

    data = json_roundtrip(action.to_dict())
    other = HIRCNode.from_dict(json_roundtrip(data))
    assert type(other) is Action
    assert other.action_type_enum == action_type
    assert other.to_dict() == data


def test_action_new_unsupported_type():
    unsupported = next(t for t in ActionType if get_params_for_action(t) is None)
    with pytest.raises(ValueError):
        Action.new(12345, unsupported, 54321)


def _action_constructors() -> list:
    return [
        pytest.param(
            lambda: Action.new_play(1, 2, bank_id=3), ActionType.Play, id="play"
        ),
        pytest.param(
            lambda: Action.new_play_event(1, 2), ActionType.PlayEvent, id="play_event"
        ),
        pytest.param(lambda: Action.new_stop(1, 2), ActionType.StopEO, id="stop"),
        pytest.param(
            lambda: Action.new_stop(
                1, 2, scope=ActionScope.Target, exceptions=[3, (4, True)]
            ),
            ActionType.StopE,
            id="stop_except",
        ),
        pytest.param(lambda: Action.new_pause(1, 2), ActionType.PauseE, id="pause"),
        pytest.param(lambda: Action.new_resume(1, 2), ActionType.ResumeE, id="resume"),
        pytest.param(lambda: Action.new_mute(1, 2), ActionType.MuteM, id="mute"),
        pytest.param(lambda: Action.new_unmute(1, 2), ActionType.UnmuteM, id="unmute"),
        pytest.param(
            lambda: Action.new_set_prop(1, 2, PropID.Volume, -6.0),
            ActionType.SetVolumeM,
            id="set_volume",
        ),
        pytest.param(
            lambda: Action.new_reset_prop(1, 2, PropID.Pitch),
            ActionType.ResetPitchM,
            id="reset_pitch",
        ),
        pytest.param(lambda: Action.new_seek(1, 2, 0.5), ActionType.SeekEO, id="seek"),
        pytest.param(
            lambda: Action.new_set_state(1, "yonder_test_group", "yonder_test_state"),
            ActionType.SetState,
            id="set_state",
        ),
        pytest.param(
            lambda: Action.new_set_switch(1, "yonder_test_group", "yonder_test_state"),
            ActionType.SetSwitch,
            id="set_switch",
        ),
        pytest.param(
            lambda: Action.new_set_game_parameter(1, 2, 50.0),
            ActionType.SetGameParameter,
            id="set_game_parameter",
        ),
    ]


@pytest.mark.parametrize("make, expected_type", _action_constructors())
def test_action_constructors(make, expected_type: ActionType):
    action: Action = make()
    assert action.action_type_enum == expected_type
    verify_values(action, True)

    other = HIRCNode.from_dict(json_roundtrip(action.to_dict()))
    assert other.to_dict() == action.to_dict()


def test_action_change_scope_keeps_params():
    action = Action.new_stop(1, 2, flags1=7)
    action.change_scope(ActionScope.Target)

    assert action.action_type_enum == ActionType.StopE
    assert action.params.stop.flags1 == 7
    verify_values(action, True)


def test_action_change_type_resets_params():
    action = Action.new_play(1, 2, bank_id=3)
    action.change_type(ActionType.StopE)

    assert action.action_type_enum == ActionType.StopE
    assert action.params.action_type == ActionType.StopE
    verify_values(action, True)


def test_action_change_to_play_event():
    action = Action.new_play(1, 2)
    action.change_type(ActionType.PlayEvent)
    assert action.params == "PlayEvent"


def test_action_valid_scopes():
    from yonder.types.action import get_valid_action_scopes

    scopes = get_valid_action_scopes(ActionType.StopE)
    assert ActionScope.Target in scopes
    assert ActionScope.TargetLocal in scopes
