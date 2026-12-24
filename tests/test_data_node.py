from __future__ import annotations

import pytest

from yonder.enums import PropID
from yonder.types import RandomSequenceContainer, Sound


@pytest.fixture
def rsc() -> RandomSequenceContainer:
    return RandomSequenceContainer.new(1, [10, 11], props={PropID.Volume: -6.0})


def test_get_value(rsc: RandomSequenceContainer):
    assert rsc.get_value("loop_count") == 1
    assert rsc.get_value("/playlist/items:1/play_id") == 11
    assert (
        rsc["node_base_params/node_initial_params/prop_initial_values:0/value"] == -6.0
    )


@pytest.mark.parametrize("path", ["playlist/", "playlist/items:", "does_not_exist"])
def test_get_value_invalid_paths(rsc: RandomSequenceContainer, path: str):
    with pytest.raises((ValueError, AttributeError)):
        rsc.get_value(path)


def test_contains(rsc: RandomSequenceContainer):
    assert "playlist/items:1/play_id" in rsc
    assert "playlist/items:5/play_id" not in rsc
    assert "nonsense" not in rsc
    assert 5 not in rsc


def test_set_value(rsc: RandomSequenceContainer):
    rsc.set_value("loop_count", 5)
    rsc["playlist/items:0/play_id"] = 12
    rsc.set_value("children/items:0", 13)

    assert rsc.loop_count == 5
    assert rsc.playlist[0].play_id == 12
    assert rsc.children[0] == 13


def test_set_value_strict_types(rsc: RandomSequenceContainer):
    with pytest.raises(ValueError):
        rsc.set_value("loop_count", 5.0)

    rsc.set_value("loop_count", 5.0, strict=False)
    assert rsc.loop_count == 5.0


def test_set_value_glob(rsc: RandomSequenceContainer):
    rsc.set_value("playlist/items:*/weight", 100)
    assert [p.weight for p in rsc.playlist] == [100, 100]


def test_glob(rsc: RandomSequenceContainer):
    matches = dict(rsc.glob("playlist/items:*/play_id"))
    assert matches == {"playlist/items:0/play_id": 10, "playlist/items:1/play_id": 11}

    matches = dict(rsc.glob("**/play_id"))
    assert sorted(matches.values()) == [10, 11]

    matches = dict(rsc.glob("node_base_params/*"))
    assert "node_base_params/override_bus_id" in matches


def test_glob_array_access_on_non_array(rsc: RandomSequenceContainer):
    with pytest.raises(ValueError):
        rsc.glob("loop_count:0")


def test_json(rsc: RandomSequenceContainer):
    assert '"RandomSequenceContainer"' in rsc.json()


def test_copy_is_new_object(rsc: RandomSequenceContainer):
    other = rsc.copy()
    assert other is not rsc
    assert type(other) is RandomSequenceContainer
    assert other.id == rsc.id
    assert other.to_dict() == rsc.to_dict()

    other.id = 2
    assert rsc.id == 1


def test_copy_is_deep(rsc: RandomSequenceContainer):
    other = rsc.copy()
    other.set_property(PropID.Volume, 10.0)
    other.attach(12)

    assert rsc.get_property(PropID.Volume) == -6.0
    assert rsc.children.items == [10, 11]


def test_copy_skips_runtime_attributes(rsc: RandomSequenceContainer):
    rsc._pyo = object()
    other = rsc.copy()
    assert not other.is_pyo_initialized()


def test_copy_name():
    snd = Sound.new("yonder_test_sound")
    other = snd.copy()
    other.name = "yonder_test_other"

    assert snd.name == "yonder_test_sound"
    assert other.id != snd.id


def test_copy_section(empty_bank):
    bkhd = empty_bank.bkhd
    other = bkhd.copy()
    other.padding.append(1)

    assert other.to_dict() != bkhd.to_dict()
    assert type(other) is type(bkhd)


def test_merge():
    snd = Sound.new(1)
    other = Sound.new(2, props={PropID.Volume: -6.0})
    other.node_base_params.override_bus_id = 5

    snd.merge(other)

    assert snd.get_property(PropID.Volume) == -6.0
    assert snd.node_base_params.override_bus_id == 5
    # Lists get fresh items
    assert snd.properties[0] is not other.properties[0]
