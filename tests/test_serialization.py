from __future__ import annotations
import json
from dataclasses import dataclass, field

import pytest

from yonder.enums import CurveInterpolation, CurveScaling, PropID, SoundType
from yonder.types import (
    Action,
    HIRCNode,
    Section,
    Sound,
    Attenuation,
    EffectCustom,
    EffectShareSet,
    UnknownObject,
    Soundbank,
)
from yonder.types import NODE_TYPE_MAP
from yonder.types.base_types import (
    Children,
    ConversionTable,
    PropBundle,
    PropRangedModifier,
    RTPCGraphPoint,
)
from yonder.types.serialization import (
    WrongValueTypeError,
    deserialize,
    serialize,
    verify_values,
)

from helpers import empty_bank_data, json_roundtrip, strip_sizes


@dataclass
class _Typed:
    an_int: int = 0
    a_float: float = 0.0
    a_bool: bool = False
    maybe_float: float | None = None
    ints: list[int] = field(default_factory=list)


# === Primitives ========================================================


def test_serialize_enums_by_name():
    point = RTPCGraphPoint(1.0, 2.0, CurveInterpolation.Log3)
    assert serialize(point) == {"from": 1.0, "to": 2.0, "interpolation": "Log3"}


def test_serialize_enum_with_reserved_name():
    # Python keywords and builtins get a trailing underscore that must not leak into the json
    table = ConversionTable(CurveScaling.None_, 0, [])
    assert serialize(table)["curve_scaling"] == "None"


def test_serialize_str_enum_by_value():
    assert serialize(SoundType.Character) == "c"


def test_deserialize_reserved_field_names():
    point = deserialize(
        RTPCGraphPoint, {"from": 1.0, "to": 2.0, "interpolation": "Linear"}
    )
    assert point.from_ == 1.0
    assert point.interpolation == CurveInterpolation.Linear


def test_deserialize_reserved_enum_values():
    table = deserialize(
        ConversionTable, {"curve_scaling": "None", "point_count": 0, "points": []}
    )
    assert table.curve_scaling == CurveScaling.None_


def test_deserialize_enum_from_int():
    point = deserialize(RTPCGraphPoint, {"from": 0, "to": 0, "interpolation": 4})
    assert point.interpolation == CurveInterpolation.Linear


def test_deserialize_missing_field_raises():
    with pytest.raises(KeyError):
        deserialize(RTPCGraphPoint, {"from": 0.0, "to": 0.0})


def test_deserialize_non_dataclass_raises():
    with pytest.raises(TypeError):
        deserialize(int, {})


# === Type verification =================================================


def test_verify_accepts_valid_values():
    verify_values(_Typed(1, 1.5, True, None, [1, 2]), True)


def test_verify_accepts_int_for_float():
    verify_values(_Typed(a_float=1), True)


def test_verify_accepts_integral_float_for_int():
    verify_values(_Typed(an_int=1.0), True)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"an_int": True},
        {"an_int": 1.5},
        {"a_bool": 1},
        {"a_float": "1.0"},
        {"ints": [1, "2"]},
        {"ints": (1, 2)},
    ],
    ids=lambda kw: next(iter(kw)) + "=" + repr(next(iter(kw.values()))),
)
def test_verify_rejects_wrong_types(kwargs):
    with pytest.raises(WrongValueTypeError):
        verify_values(_Typed(**kwargs), True)


def test_verify_only_logs_when_not_raising(caplog):
    verify_values(_Typed(an_int=True), False)
    assert "an_int" in caplog.text


def test_verify_recurses_into_nested_dataclasses():
    node = Sound(1)
    node.node_base_params.override_bus_id = True

    with pytest.raises(WrongValueTypeError):
        verify_values(node, True)


def test_verify_reports_union_mismatches(caplog):
    verify_values(_Typed(maybe_float="x"), False)
    assert "float | NoneType" in caplog.text


def test_verify_checks_inherited_fields():
    @dataclass
    class _Derived(_Typed):
        extra: int = 0

    with pytest.raises(WrongValueTypeError):
        verify_values(_Derived(an_int="1"), True)


def test_verify_can_skip_nested_dataclasses():
    node = Sound(1)
    node.node_base_params.override_bus_id = True
    verify_values(node, True, recursive=False)


def test_deserialize_logs_wrong_nested_types(caplog):
    data = {"from": 0.0, "to": "1", "interpolation": "Linear"}
    deserialize(
        ConversionTable, {"curve_scaling": "None", "point_count": 1, "points": [data]}
    )
    assert "to" in caplog.text


def test_verify_calls_validate():
    children = Children(items=[3, 1, 3, 2])
    verify_values(children, True)
    assert children.items == [1, 2, 3]


# === Custom (de)serializers ============================================


def test_prop_bundle_roundtrip():
    bundle = PropBundle(PropID.Volume, -3.5)
    assert serialize(bundle) == {"Volume": -3.5}
    assert PropBundle.from_dict({"Volume": -3.5}) == bundle


@pytest.mark.parametrize(
    "prop", [PropID.DelayTime, PropID.AttenuationID, PropID.AttachedPluginFXID]
)
def test_prop_bundle_integer_props(prop: PropID):
    # rewwise expects some properties as integers
    value = serialize(PropBundle(prop, 123.0))[prop.name]
    assert value == 123
    assert isinstance(value, int)


def test_prop_ranged_modifier_omits_none():
    assert serialize(PropRangedModifier(1, None, 2.0)) == {"prop_type": 1, "max": 2.0}
    assert serialize(PropRangedModifier(1, -1.0, None)) == {"prop_type": 1, "min": -1.0}


# === Nodes and sections ================================================


def test_node_header_layout():
    data = Sound.new(12345).to_dict()
    assert data["body_type"] == Sound.body_type
    assert data["id"] == {"Hash": 12345}
    assert list(data["body"].keys()) == ["Sound"]


def test_node_dict_roundtrip():
    node = Sound.new(12345, props={PropID.Volume: -6.0})
    data = json_roundtrip(node.to_dict())
    other = HIRCNode.from_dict(data)

    assert type(other) is Sound
    assert other.id == 12345
    assert other.get_property(PropID.Volume) == -6.0
    assert other.to_dict() == node.to_dict()


def test_node_name_roundtrip():
    node = Sound.new("yonder_test_named_sound")
    other = HIRCNode.from_dict(json_roundtrip(node.to_dict()))
    assert other.name == "yonder_test_named_sound"
    assert other.id == node.id


def test_unknown_node_type_roundtrip():
    data = {
        "body_type": 99,
        "size": 0,
        "id": {"Hash": 12345},
        "body": {"SomethingNew": {"foo": [1, 2, 3], "bar": {"baz": 1.5}}},
    }
    node = HIRCNode.from_dict(json_roundtrip(data))

    assert isinstance(node, UnknownObject)
    assert node.id == 12345
    assert node.to_dict() == data


@pytest.mark.parametrize("cls", [EffectShareSet, EffectCustom])
def test_effect_roundtrip(cls: type):
    node = cls.new(12345)
    other = HIRCNode.from_dict(json_roundtrip(node.to_dict()))
    assert type(other) is cls


def test_node_type_map():
    assert NODE_TYPE_MAP[Sound.body_type] is Sound
    assert NODE_TYPE_MAP[Attenuation.body_type] is Attenuation
    assert NODE_TYPE_MAP[EffectCustom.body_type] is EffectCustom
    assert UnknownObject not in NODE_TYPE_MAP.values()


def test_section_roundtrip():
    for sec_data in empty_bank_data()["sections"]:
        sec = deserialize(Section, json_roundtrip(sec_data))
        assert strip_sizes(serialize(sec)) == strip_sizes(sec_data)


def test_unknown_section_raises():
    with pytest.raises(ValueError):
        Section.from_dict({"magic": [], "size": 0, "body": {"XYZW": {}}})


def test_empty_bank_roundtrip(bank_dir):
    data = empty_bank_data()
    bnk = Soundbank.from_dict(bank_dir / "soundbank.json", empty_bank_data())

    assert strip_sizes(json_roundtrip(bnk.to_dict())) == strip_sizes(data)


def test_duplicate_nodes_are_skipped(bank_dir):
    data = empty_bank_data()
    hirc = next(s for s in data["sections"] if "HIRC" in s["body"])
    objects = hirc["body"]["HIRC"]["objects"]
    objects.append(json.loads(json.dumps(objects[0])))

    bnk = Soundbank.from_dict(bank_dir / "soundbank.json", data)
    assert len(bnk) == len(objects) - 1


@pytest.mark.parametrize(
    "node",
    [Sound.new(1234), Action.new_play(1235, 1234)],
    ids=lambda n: type(n).__name__,
)
def test_node_from_dict_keeps_data(node: HIRCNode):
    data = json_roundtrip(node.to_dict())
    expected = json_roundtrip(data)

    first = HIRCNode.from_dict(data)
    assert data == expected
    # The same data can be loaded again, e.g. when pasting a node twice
    second = HIRCNode.from_dict(data)
    assert first.to_dict() == second.to_dict()
