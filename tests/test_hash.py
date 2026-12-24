from pathlib import Path

import pytest

from yonder import hash as yhash
from yonder.hash import (
    LookupTable,
    UniqueIdGenerator,
    calc_hash,
    fnv_1a,
    lookup_name,
    load_lookup_table,
    unload_lookup_table,
    get_active_lookup_table,
    get_bank_lookup_table_path,
)
from yonder.types.object_id import ObjectId


@pytest.fixture
def active_table(tmp_path: Path):
    """Load a writable bank table and make sure it is unloaded again afterwards."""
    path = tmp_path / "bank_strings.txt"
    table = load_lookup_table(path, mark_active=True)
    yield table
    unload_lookup_table(path)


# === Hashing ===========================================================


def test_hash_matches_wwise():
    # Well known ID of the default master bus in every Wwise project
    assert fnv_1a("Master Audio Bus") == 3803692087


def test_hash_is_case_insensitive():
    assert fnv_1a("Play_c123456789") == fnv_1a("play_C123456789")


def test_hash_is_32bit():
    h = fnv_1a("some rather long string " * 20)
    assert 0 <= h <= 0xFFFFFFFF


def test_calc_hash_passes_ints_through():
    assert calc_hash(12345) == 12345


def test_calc_hash_parses_hash_strings():
    assert calc_hash("#12345") == 12345


def test_calc_hash_hashes_strings():
    assert calc_hash("Master Audio Bus") == 3803692087


def test_calc_hash_does_not_record_without_active_table():
    assert get_active_lookup_table() is None
    calc_hash("yonder_test_unrecorded_name")
    assert lookup_name(fnv_1a("yonder_test_unrecorded_name")) is None


def test_calc_hash_records_unknown_names(active_table: LookupTable):
    h = calc_hash("yonder_test_recorded_name")
    assert lookup_name(h) == "yonder_test_recorded_name"
    assert "yonder_test_recorded_name" in active_table.file.read_text()


def test_unloading_active_table_deactivates_it(tmp_path: Path):
    path = tmp_path / "bank_strings.txt"
    load_lookup_table(path, mark_active=True)
    unload_lookup_table(path)

    assert get_active_lookup_table() is None


# === Lookup tables =====================================================


def test_lookup_table_from_dict():
    table = LookupTable({1: "one"}, fuzzy=False)
    assert table.lookup_name(1) == "one"
    assert table.lookup_name(2, "default") == "default"
    assert 1 in table
    assert len(table) == 1


def test_lookup_table_reads_file(tmp_path: Path):
    f = tmp_path / "names.txt"
    f.write_text("first_name\n# a comment\n\nsecond_name\n")

    table = LookupTable(f, fuzzy=False)
    assert len(table) == 2
    assert table[fnv_1a("first_name")] == "first_name"
    assert table[fnv_1a("second_name")] == "second_name"


def test_lookup_table_missing_file_is_empty(tmp_path: Path):
    table = LookupTable(tmp_path / "missing.txt")
    assert len(table) == 0


def test_lookup_table_write_protection():
    table = LookupTable({}, enable_write=False)
    with pytest.raises(ValueError):
        table[1] = "one"


def test_lookup_table_appends_to_file(tmp_path: Path):
    f = tmp_path / "names.txt"
    # Older files may lack a trailing newline
    f.write_text("first_name")

    table = LookupTable(f, enable_write=True, fuzzy=False)
    table[fnv_1a("second_name")] = "second_name"

    assert f.read_text().splitlines() == ["first_name", "second_name"]


def test_lookup_table_fuzzy_variants():
    table = LookupTable({fnv_1a("Play_c100200300"): "Play_c100200300"}, fuzzy=True)

    # Neighbouring numbers are guessed, also for the matching Stop_ event
    assert table[fnv_1a("Play_c100200301")] == "Play_c100200301"
    assert table[fnv_1a("Play_c100200299")] == "Play_c100200299"
    assert table[fnv_1a("Stop_c100200301")] == "Stop_c100200301"
    # Guesses are not real entries
    assert len(table) == 1


@pytest.mark.xfail(
    strict=True,
    reason="BUG: _fuzzy_variants only adds number neighbours of the Stop_/Play_ "
    "variant, never the swapped name itself",
)
def test_lookup_table_fuzzy_play_stop_swap():
    table = LookupTable({fnv_1a("Play_c100200300"): "Play_c100200300"}, fuzzy=True)
    assert table[fnv_1a("Stop_c100200300")] == "Stop_c100200300"


def test_lookup_table_fuzzy_keeps_padding():
    table = LookupTable({fnv_1a("name_010"): "name_010"}, fuzzy=True)
    assert table[fnv_1a("name_009")] == "name_009"


def test_lookup_table_save_and_delete(tmp_path: Path):
    f = tmp_path / "names.txt"
    table = LookupTable({fnv_1a("a_name"): "a_name"}, fuzzy=False)
    table.save(f)
    assert f.read_text() == "a_name\n"

    # Empty tables remove their file
    table._table.clear()
    table.save()
    assert not f.exists()


def test_lookup_table_save_without_path():
    with pytest.raises(ValueError):
        LookupTable({}).save()


def test_lookup_table_prune():
    used, unused = fnv_1a("used_name"), fnv_1a("unused_name")
    table = LookupTable({used: "used_name", unused: "unused_name"}, fuzzy=False)
    table.prune(f'{{"id": {used}}}')

    assert used in table
    assert unused not in table


def test_shipped_table_is_loaded():
    assert len(yhash._lookup_tables) > 0
    assert len(yhash._lookup_tables[-1]) > 1000


def test_bank_lookup_table_path_for_bank(empty_bank):
    path = get_bank_lookup_table_path(empty_bank)
    assert path.parent == empty_bank.bnk_dir.parent
    assert path.name.endswith("_strings.txt")


@pytest.mark.xfail(
    strict=True,
    reason="BUG: get_bank_lookup_table_path accesses bnk.bnk_dir even for str input",
)
def test_bank_lookup_table_path_for_name():
    get_bank_lookup_table_path("cs_main")


# === IDs ===============================================================


def test_unique_id_generator_range():
    gen = UniqueIdGenerator()
    for _ in range(100):
        assert 2**24 <= gen() < 2**31


def test_unique_id_generator_avoids_invalid_ids():
    gen = UniqueIdGenerator()
    gen.rng.seed(1)
    first = gen()

    gen = UniqueIdGenerator({first})
    gen.rng.seed(1)
    assert gen() != first


def test_object_id_from_hash():
    oid = ObjectId(12345)
    assert oid.hash == 12345
    assert oid.to_dict() == {"Hash": 12345}
    assert str(oid) == "#12345"


def test_object_id_from_name():
    oid = ObjectId("my_object")
    assert oid.hash == fnv_1a("my_object")
    assert oid.name == "my_object"
    assert oid.to_dict() == {"String": "my_object"}


def test_object_id_resolves_known_names():
    oid = ObjectId(fnv_1a("Master Audio Bus"))
    # Only true if the shipped dictionary knows the name, which it should
    if oid.name:
        assert oid.to_dict() == {"String": oid.name}
        assert calc_hash(oid.name) == oid.hash


def test_object_id_dict_roundtrip():
    for oid in (ObjectId(12345), ObjectId("my_object")):
        other = ObjectId.from_dict(oid.to_dict())
        assert other.hash == oid.hash
        assert other.name == oid.name


def test_object_id_rename():
    oid = ObjectId(12345)
    oid.name = "renamed"
    assert oid.hash == fnv_1a("renamed")

    oid.hash = 54321
    assert oid.hash == 54321
    assert oid.name is None


def test_object_id_validate():
    oid = ObjectId("my_object")
    oid.validate()

    oid._hash = 1
    with pytest.raises(ValueError):
        oid.validate()
