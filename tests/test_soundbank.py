from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from yonder.enums import ActionType, PropID, SourceType
from yonder.hash import calc_hash
from yonder.types import (
    Action,
    ActorMixer,
    Attenuation,
    Bus,
    EffectCustom,
    Event,
    RandomSequenceContainer,
    Sound,
    Soundbank,
)

from yonder.types.serialization import verify_values

from helpers import (
    build_demo_bank,
    concrete_node_types,
    empty_bank_data,
    json_roundtrip,
    strip_sizes,
)


@dataclass
class SmallBank:
    bnk: Soundbank
    amx: ActorMixer
    rsc: RandomSequenceContainer
    sounds: list[Sound]
    play: Action
    stop: Action
    event: Event
    stop_event: Event


@pytest.fixture
def small(empty_bank: Soundbank) -> SmallBank:
    """ActorMixer -> RSC -> 2 Sounds, played by an event and stopped by another."""
    bnk = empty_bank
    amx = next(bnk.query(node_type=ActorMixer))

    rsc = RandomSequenceContainer.new(1001)
    amx.attach(rsc)

    sounds = []
    for nid in (1003, 1002):
        snd = Sound.new(nid)
        snd.bank_source_data.source_id = nid + 10000
        rsc.attach(snd)
        sounds.append(snd)

    play = Action.new_play(1004, rsc)
    event = Event.new("Play_yonder_test_event", [play.id])
    stop = Action.new_stop(1005, rsc)
    stop_event = Event.new("Stop_yonder_test_event", [stop.id])

    bnk.add_nodes(rsc, *sounds, play, event, stop, stop_event)
    return SmallBank(bnk, amx, rsc, sounds, play, stop, event, stop_event)


# === Loading and saving ================================================


def test_load_from_dir_and_json(empty_bank: Soundbank):
    empty_bank.save(backup=False)

    for path in (empty_bank.bnk_dir, empty_bank.json_path):
        bnk = Soundbank.load(path)
        assert len(bnk) == len(empty_bank)


def test_load_packed_bank_requires_unpacked_dir(tmp_path: Path):
    with pytest.raises(ValueError):
        Soundbank.load(tmp_path / "missing.bnk")


def test_save_creates_backup(empty_bank: Soundbank):
    empty_bank.save(backup=False)
    empty_bank.save(backup=True)
    assert Path(str(empty_bank.json_path) + ".bak").is_file()


def test_save_to_other_path(empty_bank: Soundbank, tmp_path: Path):
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    empty_bank.save(other_dir, backup=False)

    assert (other_dir / "soundbank.json").is_file()
    assert not empty_bank.json_path.exists()


def test_save_load_roundtrip(small: SmallBank):
    small.bnk.save(backup=False)
    data = json.loads(small.bnk.json_path.read_text())
    reloaded = Soundbank.load(small.bnk.json_path)

    assert strip_sizes(reloaded.to_dict()) == strip_sizes(data)
    assert reloaded.verify() == 0


def test_create_empty_soundbank(tmp_path: Path):
    bnk = Soundbank.create_empty_soundbank(tmp_path, "yonder_test_bank")
    assert bnk.bank_id == calc_hash("yonder_test_bank")
    assert (tmp_path / "soundbank.json").is_file()
    assert bnk.verify() == 0


def test_empty_soundbank_names_its_actor_mixers(tmp_path: Path):
    bnk = Soundbank.create_empty_soundbank(tmp_path, "cs_c0010", save=False)
    amx = bnk["cs_c0010_enemy"]

    assert amx.id == calc_hash("cs_c0010_enemy")
    assert list(bnk[amx.parent].children) == [amx.id]
    assert not any(n.name and n.name.startswith("yonder_") for n in bnk)


def test_create_empty_soundbank_from_str(tmp_path: Path):
    bnk = Soundbank.create_empty_soundbank(str(tmp_path), "yonder_test_bank")
    assert bnk.json_path.is_file()


def test_copy_to_with_backup(empty_bank: Soundbank, tmp_path: Path):
    empty_bank.save(backup=False)
    target = tmp_path / "copies"
    (target / empty_bank.name).mkdir(parents=True)
    (target / empty_bank.name / "old.txt").write_text("old")

    empty_bank.copy_to(str(target), backup=True)

    assert (target / (empty_bank.name + ".bak") / "old.txt").is_file()
    assert not (target / empty_bank.name / "old.txt").exists()
    assert empty_bank.json_path.is_file()


def test_copy_to(empty_bank: Soundbank, tmp_path: Path):
    empty_bank.save(backup=False)
    target = tmp_path / "copies"
    empty_bank.copy_to(target, backup=False)

    assert empty_bank.json_path == target / empty_bank.name / "soundbank.json"
    assert empty_bank.json_path.is_file()


def test_bank_name(empty_bank: Soundbank):
    empty_bank.bkhd.bank_name = "yonder_test_bank"
    assert empty_bank.bank_id == calc_hash("yonder_test_bank")


def test_rename_bank_updates_play_actions(small: SmallBank):
    old_id = small.bnk.bank_id
    small.play.params.bank_id = old_id

    small.bnk.rename_bank(12345, rename_dir=False)
    assert small.bnk.bank_id == 12345
    assert small.play.params.bank_id == 12345


# === Node access =======================================================


def test_getitem_by_id_name_and_hash_string(small: SmallBank):
    bnk = small.bnk
    assert bnk[small.rsc.id] is small.rsc
    assert bnk["Play_yonder_test_event"] is small.event
    assert bnk[f"#{small.rsc.id}"] is small.rsc


def test_get_with_default(small: SmallBank):
    assert small.bnk.get(999, "default") == "default"
    assert small.bnk.get(small.rsc.id) is small.rsc


def test_contains(small: SmallBank):
    bnk = small.bnk
    assert small.rsc in bnk
    assert small.rsc.id in bnk
    assert "Play_yonder_test_event" in bnk
    assert 999 not in bnk


def test_iter_and_len(small: SmallBank):
    template = empty_bank_data()["sections"][1]["body"]["HIRC"]
    assert len(small.bnk) == len(list(small.bnk)) == len(template["objects"]) + 7


def test_new_id_is_unused(small: SmallBank):
    ids = {n.id for n in small.bnk}
    for _ in range(100):
        assert small.bnk.new_id() not in ids


def test_add_nodes_rejects_duplicates(small: SmallBank):
    with pytest.raises(ValueError):
        small.bnk.add_nodes(Sound.new(small.rsc.id))


def test_add_nodes_exist_ok(small: SmallBank):
    small.bnk.add_nodes(Sound.new(small.rsc.id), exist_ok=True)
    assert small.bnk[small.rsc.id] is small.rsc


def test_add_nodes_rejects_invalid_ids(small: SmallBank):
    with pytest.raises(ValueError):
        small.bnk.add_nodes(Sound.new(0))


def test_delitem(small: SmallBank):
    del small.bnk[small.stop_event.id]
    assert small.stop_event.id not in small.bnk
    # Index table must stay consistent
    assert small.bnk[small.rsc.id] is small.rsc


# === Hierarchy =========================================================


def test_tree_edges(small: SmallBank):
    g = small.bnk.tree
    assert g.has_edge(small.event.id, small.play.id)
    assert g.has_edge(small.play.id, small.rsc.id)
    assert g.has_edge(small.rsc.id, small.sounds[0].id)
    # Parents are not references
    assert not g.has_edge(small.sounds[0].id, small.rsc.id)


def test_get_subtree(small: SmallBank):
    g = small.bnk.get_subtree(small.event)
    expected = {small.event.id, small.play.id, small.rsc.id}
    expected |= {s.id for s in small.sounds}
    assert set(g.nodes) == expected


def test_get_parent(small: SmallBank):
    assert small.bnk.get_parent(small.sounds[0]) is small.rsc
    assert small.bnk.get_parent(small.play) is small.event
    assert small.bnk.get_parent(small.event) is None


def test_get_parent_chain(small: SmallBank):
    chain = small.bnk.get_parent_chain(small.sounds[0])
    assert chain[:2] == [small.rsc.id, small.amx.id]


def test_get_parent_chain_detects_loops(small: SmallBank):
    small.amx.parent = small.rsc.id
    with pytest.raises(ValueError):
        small.bnk.get_parent_chain(small.sounds[0])


def test_get_branch_root(small: SmallBank):
    bnk = small.bnk
    assert bnk.get_branch_root(small.event) is small.rsc
    assert bnk.get_branch_root(small.play) is small.rsc
    # Stops at actor mixers
    assert bnk.get_branch_root(small.sounds[0]) is small.rsc


def test_find_events_for(small: SmallBank):
    events = set(small.bnk.find_events_for(small.sounds[0]))
    assert events == {small.event, small.stop_event}


def test_find_events(small: SmallBank):
    assert list(small.bnk.find_events(ActionType.Play)) == [small.event]
    assert set(small.bnk.find_events(None)) == {small.event, small.stop_event}


def test_find_related_events(small: SmallBank):
    assert small.bnk.find_related_events(small.event) == [small.stop_event]
    assert small.bnk.find_related_events(small.stop_event) == [small.event]
    assert small.bnk.find_related_events(small.event.id) == [small.stop_event]
    assert set(small.bnk.find_related_events(small.rsc)) == {
        small.event,
        small.stop_event,
    }


def test_find_related_events_skips_other_play_events(small: SmallBank):
    # Plays another node while stopping ours, so it belongs to the other node
    other = Sound.new(2000)
    small.amx.attach(other)
    play = Action.new_play(2001, other)
    stop = Action.new_stop(2002, small.rsc)
    evt = Event.new("Play_yonder_other_event", [play.id, stop.id])
    small.bnk.add_nodes(other, play, stop, evt)

    assert evt not in small.bnk.find_related_events(small.event)


def test_find_orphans(small: SmallBank):
    orphan = Sound.new(2000)
    small.bnk.add_nodes(orphan)
    assert small.bnk.find_orphans() == [orphan]


def test_get_related_events(small: SmallBank):
    assert small.event.get_related_events(small.bnk) == [small.stop_event]


# === Queries ===========================================================


def test_query_by_type(small: SmallBank):
    assert set(small.bnk.query(node_type=Sound)) == set(small.sounds)
    assert set(small.bnk.query(node_type="sound")) == set(small.sounds)


def test_query_start_from(small: SmallBank):
    result = set(small.bnk.query(node_type=Sound, start_from=small.event))
    assert result == set(small.sounds)


@pytest.mark.parametrize(
    "query, expected",
    [
        ("1001", ["rsc"]),
        ("id=1001", ["rsc"]),
        ("type=Sound", ["s0", "s1"]),
        ("type=Sound AND id=1002", ["s1"]),
        ("type=Sound and id=1002", ["s1"]),
        ("type=Sound AND id=1002 AND source_id=11002", ["s1"]),
        ("type=Sound AND NOT id=1002", ["s0"]),
        ("id=1001 OR type=Sound AND id=1002", ["rsc", "s1"]),
        ("type=Sound NOT id=1002", ["s0"]),
        ("id=1002 OR id=1003", ["s0", "s1"]),
        ("id=[1001..1002]", ["rsc", "s1"]),
        ("name=Play_yonder*", ["event"]),
        ("name=~tst_event", ["event", "stop_event"]),
        ("source_id=11002", ["s1"]),
        ("has=children", ["amx", "rsc"]),
        ("type=Sound (id=1002 OR id=1001)", ["s1"]),
        ("type=Sound AND (id=1002 OR id=1001)", ["s1"]),
    ],
)
def test_query_syntax(small: SmallBank, query: str, expected: list[str]):
    names = {
        "rsc": small.rsc,
        "s0": small.sounds[0],
        "s1": small.sounds[1],
        "event": small.event,
        "stop_event": small.stop_event,
        "amx": small.amx,
    }
    result = {n.id for n in small.bnk.query(query)}
    # The template's other actor mixers also have children
    if query == "has=children":
        result &= {small.amx.id, small.rsc.id}

    assert result == {names[n].id for n in expected}


def test_query_quoted_field_path(small: SmallBank):
    result = list(
        small.bnk.query('"bank_source_data/media_information/source_id"=11002')
    )
    assert result == [small.sounds[1]]


def test_query_invalid_syntax(small: SmallBank):
    with pytest.raises(ValueError):
        list(small.bnk.query("id=(("))


def test_query_one(small: SmallBank):
    assert small.bnk.query_one("id=1001") is small.rsc
    assert small.bnk.query_one("id=1", default="none") == "none"


# === Editing ===========================================================


def test_delete_nodes_clears_references(small: SmallBank):
    snd = small.sounds[0]
    small.bnk.delete_nodes(snd)

    assert snd.id not in small.bnk
    assert snd.id not in small.rsc.children
    assert all(p.play_id != snd.id for p in small.rsc.playlist)


def test_delete_nodes_clears_scalar_references(small: SmallBank):
    small.bnk.delete_nodes(small.rsc)
    assert small.play.external_id == 0
    assert small.rsc.id not in small.amx.children


def test_delete_nodes_clears_property_references(small: SmallBank):
    # Attenuations are referenced through property bundles
    att = next(small.bnk.query(node_type=Attenuation))
    small.rsc.set_property(PropID.AttenuationID, att.id)
    small.bnk.delete_nodes(att)

    assert small.rsc.get_property(PropID.AttenuationID) in (None, 0)


def test_delete_nodes_clears_float_references(empty_bank: Soundbank):
    fx = EffectCustom.new(500)
    bus = Bus.new(600, props={PropID.AttachedPluginFXID: 500.0})
    empty_bank.add_nodes(fx, bus)

    empty_bank.delete_nodes(fx)
    assert bus.get_property(PropID.AttachedPluginFXID) == 0.0
    assert isinstance(bus.get_property(PropID.AttachedPluginFXID), float)


def test_delete_nodes_clears_bus_references(small: SmallBank):
    bus = Bus.new(600)
    small.bnk.add_nodes(bus)
    small.rsc.node_base_params.override_bus_id = bus.id

    small.bnk.delete_nodes(bus)
    assert small.rsc.node_base_params.override_bus_id == 0
    assert bus.id not in small.bnk.tree


def test_delete_subtree(small: SmallBank):
    small.bnk.delete_subtree(small.rsc)

    for n in [small.rsc, *small.sounds]:
        assert n.id not in small.bnk

    assert small.event in small.bnk


def test_rename_node(small: SmallBank):
    old_id = small.rsc.id
    small.bnk.rename_node(small.rsc, "yonder_test_rsc")
    new_id = calc_hash("yonder_test_rsc")

    assert small.rsc.id == new_id
    assert small.bnk[new_id] is small.rsc
    assert old_id not in small.bnk
    assert small.play.external_id == new_id
    assert new_id in small.amx.children
    assert old_id not in small.amx.children
    assert all(s.parent == new_id for s in small.sounds)
    assert small.bnk.tree.has_edge(small.play.id, new_id)


def test_rename_node_keeps_name(small: SmallBank):
    small.bnk.rename_node(small.rsc, "yonder_unrecorded_name")
    assert small.rsc.name == "yonder_unrecorded_name"


def test_rename_node_accepts_hash_strings(small: SmallBank):
    small.bnk.rename_node(small.rsc, "#123456")
    assert small.rsc.id == 123456


def test_rename_node_rejects_existing_id(small: SmallBank):
    with pytest.raises(ValueError):
        small.bnk.rename_node(small.rsc, small.sounds[0].id)


def test_check_conflicts(small: SmallBank, bank_dir: Path):
    other = Soundbank.from_dict(bank_dir / "other.json", empty_bank_data())
    other.add_nodes(Event.new(small.rsc.id))

    conflicts = small.bnk.check_conflicts(other)
    assert conflicts == [(small.rsc.id, RandomSequenceContainer, Event)]


def test_check_conflicts_soft(small: SmallBank, bank_dir: Path):
    other = Soundbank.from_dict(bank_dir / "other.json", empty_bank_data())
    changed = next(n for n in other if n.type_name == "ActorMixer")
    changed.set_property(PropID.Volume, -3.0)

    assert small.bnk.check_conflicts(other) == []
    assert len(small.bnk.check_conflicts(other, soft=True)) >= 1


# === Solving and verification ==========================================


def test_solve_orders_references_first(small: SmallBank):
    bnk = small.bnk
    # Scramble the order
    bnk.hirc.objects.reverse()
    bnk._regenerate_index_table()

    bnk.solve()
    order = {n.id: i for i, n in enumerate(bnk)}

    for src, dst in bnk.tree.edges:
        assert order[dst] < order[src], f"{bnk[src]} placed before {bnk[dst]}"

    # Events come last
    assert all(isinstance(n, Event) for n in list(bnk)[-2:])


def test_move_node(small: SmallBank):
    snd = small.sounds[0]
    small.bnk.move_node(snd, small.amx)

    assert snd.parent == small.amx.id
    assert snd.id in small.amx.children
    assert snd.id not in small.rsc.children
    assert snd.id not in [p.play_id for p in small.rsc.playlist.items]
    small.bnk.solve()
    assert small.bnk.verify() == 0


def test_solve_after_moving_nodes(small: SmallBank):
    # A new actor mixer comes before the container in a tree that doesn't know the move
    new_amx = ActorMixer.new(small.bnk.new_id())
    small.bnk.add_nodes(new_amx)
    small.bnk.move_node(small.rsc, new_amx)

    small.bnk.solve()
    assert small.bnk.verify() == 0


def test_move_node_invalid_parent(small: SmallBank):
    snd = small.sounds[0]
    with pytest.raises(ValueError):
        small.bnk.move_node(snd, small.event)

    assert snd.parent == small.rsc.id
    assert snd.id in small.rsc.children

def test_verify_clean(small: SmallBank):
    small.bnk.solve()
    assert small.bnk.verify() == 0


def test_verify_detects_missing_child(small: SmallBank):
    small.bnk.solve()
    small.rsc.children.remove(small.sounds[0].id)
    assert small.bnk.verify() >= 2


def test_verify_detects_wrong_order(small: SmallBank):
    small.bnk.solve()
    small.bnk.hirc.objects.reverse()
    small.bnk._regenerate_index_table()
    assert small.bnk.verify() >= 2


def test_verify_detects_wrong_types(small: SmallBank):
    small.bnk.solve()
    small.rsc.loop_count = True
    assert small.bnk.verify() == 3


def test_verify_detects_cycles(small: SmallBank):
    small.bnk.solve()
    small.sounds[0].node_base_params.override_bus_id = small.rsc.id
    small.rsc.node_base_params.override_bus_id = small.sounds[0].id
    small.bnk.regenerate_tree()
    assert small.bnk.verify() >= 2


@pytest.mark.parametrize("solve", [True, False])
def test_save_invalid_keeps_file(empty_bank: Soundbank, solve: bool):
    from yonder.enums import GroupType
    from yonder.types import MusicSwitchContainer

    empty_bank.save()
    saved = empty_bank.json_path.read_text()

    # Arguments but no branches yet, e.g. while editing it
    msc = MusicSwitchContainer.new(
        empty_bank.new_id(), [("BgmPlaceType", GroupType.State)]
    )
    empty_bank.add_nodes(msc)

    with pytest.raises(ValueError, match="does not reach the required depth"):
        empty_bank.save(solve=solve)
    # The previous state is still intact
    assert empty_bank.json_path.read_text() == saved

# === Wems ==============================================================


def _make_wem(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF" + b"\0" * 64)
    return path


def test_add_wem_embedded(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "123456.wem")
    target = empty_bank.add_wem(wem, SourceType.Embedded)

    assert target == empty_bank.bnk_dir / "123456.wem"
    assert target.is_file()
    assert empty_bank.get_wem_path(123456, SourceType.Embedded) == target


def test_add_wem_streaming(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "123456.wem")
    target = empty_bank.add_wem(wem, SourceType.Streaming)

    assert target == empty_bank.bnk_dir.parent / "wem" / "12" / "123456.wem"
    assert target.is_file()
    assert empty_bank.get_wem_path(123456) == target


def test_add_wem_renames_non_numeric(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "my_sound.wem")
    target = empty_bank.add_wem(wem, SourceType.Embedded)
    assert target.stem == str(calc_hash("my_sound"))
    assert list(wem.parent.iterdir()) == [wem]


def test_add_wem_renames_streamed(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "my_sound.wem")
    target = empty_bank.add_wem(wem, SourceType.Streaming)

    name = str(calc_hash("my_sound"))
    assert target == empty_bank.bnk_dir.parent / "wem" / name[:2] / f"{name}.wem"
    assert target.is_file()


def test_add_wem_keeps_decimal_names(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "123456.wem")
    assert empty_bank.add_wem(wem, SourceType.Streaming).name == "123456.wem"


def test_add_wem_hashes_other_digits(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "½.wem")
    target = empty_bank.add_wem(wem, SourceType.Embedded)
    assert target.stem == str(calc_hash("½"))


def test_add_wem_strips_leading_zeros(empty_bank: Soundbank, tmp_path: Path):
    wem = _make_wem(tmp_path / "src" / "00123.wem")
    target = empty_bank.add_wem(wem, SourceType.Embedded)
    assert target.name == "123.wem"


def test_add_wem_rejects_other_files(empty_bank: Soundbank, tmp_path: Path):
    wav = _make_wem(tmp_path / "src" / "123.wav")
    with pytest.raises(ValueError):
        empty_bank.add_wem(wav, SourceType.Embedded)


def test_sound_sources(small: SmallBank):
    sources = small.bnk.sound_sources()
    assert set(sources) == {(11002, SourceType.Embedded), (11003, SourceType.Embedded)}


def test_delete_unused_wems(small: SmallBank):
    used = _make_wem(small.bnk.bnk_dir / "11002.wem")
    unused = _make_wem(small.bnk.bnk_dir / "99999.wem")
    other = _make_wem(small.bnk.bnk_dir / "not_a_source.wem")

    small.bnk.delete_unused_wems()

    assert not unused.exists()
    assert used.exists()
    assert other.exists()


def test_copy_event_keeps_source_intact(small: SmallBank, bank_dir: Path):
    from yonder.transfer import copy_event

    small.play.params.bank_id = small.bnk.bank_id
    other = Soundbank.from_dict(bank_dir / "other.json", empty_bank_data())
    other.bank_id = 12345

    copy_event(small.bnk, other, small.event, "Play_yonder_test_copy")

    assert small.play.params.bank_id == small.bnk.bank_id
    assert other[small.play.id].params.bank_id == 12345
    assert small.event.name == "Play_yonder_test_event"


def test_demo_bank_is_valid(empty_bank: Soundbank):
    nodes = build_demo_bank(empty_bank)

    # Warnings only, e.g. for the parentless music switch container
    assert empty_bank.verify() <= 1
    for node in nodes.values():
        verify_values(node, True)

    # Every node type is part of the bank
    types = {type(n) for n in empty_bank}
    assert {c for c in concrete_node_types()} <= types

    data = json_roundtrip(empty_bank.to_dict())
    loaded = Soundbank.from_dict(empty_bank.json_path, data)
    assert json_roundtrip(loaded.to_dict()) == data


def test_from_dict_keeps_data(bank_dir: Path):
    data = empty_bank_data()
    Soundbank.from_dict(bank_dir / "soundbank.json", data)
    assert data == empty_bank_data()
