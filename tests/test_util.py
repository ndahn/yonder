from __future__ import annotations
import time
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import pytest

from yonder import util
from yonder.enums import CurveInterpolation
from yonder.hash import calc_hash
from yonder.interpolation import interpolate
from yonder.types import Soundbank
from yonder.util import (
    deepmerge,
    format_hierarchy,
    get_function_spec,
    get_key_hash,
    is_event_name_valid,
    parse_state_path,
    resolve_typehint,
)


def test_get_key_hash():
    assert get_key_hash(123) == 123
    assert get_key_hash("*") == 0
    assert get_key_hash("#123") == 123
    assert get_key_hash("name") == calc_hash("name")

    with pytest.raises(ValueError):
        get_key_hash("#abc")


def test_parse_state_path():
    assert parse_state_path(["*", "#5", "name", 7]) == [0, 5, calc_hash("name"), 7]


@pytest.mark.parametrize(
    "name, valid",
    [
        ("c123456789", True),
        ("Play_c123456789", True),
        ("Stop_s100", True),
        ("Play_q123", False),
        ("Play_c123abc", False),
        ("Play_", False),
    ],
)
def test_is_event_name_valid(name: str, valid: bool):
    assert is_event_name_valid(name) == valid


@dataclass
class _Inner:
    value: int = 0


@dataclass
class _Outer:
    name: str = ""
    inner: _Inner = field(default_factory=_Inner)
    items: list[_Inner] = field(default_factory=list)


def test_deepmerge():
    base = _Outer()
    inner = base.inner
    updates = _Outer("updated", _Inner(5), [_Inner(1), _Inner(2)])

    deepmerge(base, updates)

    assert base.name == "updated"
    # Nested dataclasses are updated in place
    assert base.inner is inner
    assert base.inner.value == 5
    assert [i.value for i in base.items] == [1, 2]
    assert base.items[0] is not updates.items[0]


def test_deepmerge_exclude():
    base = _Outer()
    deepmerge(base, _Outer("updated", items=[_Inner(1)]), exclude={"items"})

    assert base.name == "updated"
    assert base.items == []


def test_deepmerge_type_mismatch():
    with pytest.raises(ValueError):
        deepmerge(_Outer(), _Inner())


def _documented(a: int, b: str = "x", c=1.5) -> None:
    """Does things.

    Parameters
    ----------
    a : int
        The a.
    b : str
        The b.
    """


def test_get_function_spec():
    spec = get_function_spec(_documented, None)

    assert spec["a"].type is int
    assert spec["a"].default is None
    assert spec["a"].doc == "The a."
    assert spec["b"].type is str
    assert spec["b"].default == "x"
    assert spec["c"].type is float


def test_resolve_typehint_from_module_name():
    assert resolve_typehint("Soundbank", "yonder.types.soundbank") is Soundbank


@pytest.mark.xfail(
    strict=True,
    reason="BUG: resolve_typehint only handles module names, passing a module "
    "object leaves `module` unbound",
)
def test_resolve_typehint_from_module():
    import yonder.types.soundbank as mod

    assert resolve_typehint("Soundbank", mod) is Soundbank


def test_format_hierarchy(empty_bank: Soundbank):
    g = nx.DiGraph()
    g.add_edges_from([(1, 2), (1, 3), (3, 4)])
    symbols = {}

    def to_line(prefix: str, symbol: str, node) -> str:
        symbols[node] = symbol
        return f"{len(prefix)}|{node}"

    text = format_hierarchy(empty_bank, g, to_line=to_line)

    # Unknown nodes are shown as raw hashes, indented below their parent
    assert text.splitlines() == ["0|#2", "0|#3", "4|#4"]
    # Last children use a different branch symbol
    assert symbols["#2"] != symbols["#3"] == symbols["#4"]
    assert format_hierarchy(empty_bank, nx.DiGraph()) == ""


@pytest.mark.parametrize("interp", list(CurveInterpolation), ids=lambda c: c.name)
def test_interpolation_endpoints(interp: CurveInterpolation):
    assert interpolate(interp, 0.0, 2.0, 4.0) == pytest.approx(2.0)

    end = 2.0 if interp == CurveInterpolation.Constant else 4.0
    assert interpolate(interp, 1.0, 2.0, 4.0) == pytest.approx(end)


@pytest.mark.parametrize("interp", list(CurveInterpolation), ids=lambda c: c.name)
def test_interpolation_monotonic(interp: CurveInterpolation):
    values = [interpolate(interp, t / 20) for t in range(21)]
    assert all(b >= a for a, b in zip(values, values[1:]))


@pytest.fixture
def temp_dir(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(util, "_tmp_dir", tmp_path)
    monkeypatch.setattr(util, "_max_tmp_size_mb", 1)
    return tmp_path


@pytest.mark.xfail(
    strict=True,
    reason="BUG: get_temp_dir sorts the cached wavs oldest first but pops from the "
    "end, deleting the newest files",
)
def test_temp_dir_prunes_oldest_files(temp_dir: Path):
    files = []
    for i in range(3):
        f = temp_dir / f"{i}.wav"
        f.write_bytes(b"\0" * 600 * 1024)
        files.append(f)
        # Make sure the creation times differ
        time.sleep(0.05)

    util.get_temp_dir()

    assert [f.exists() for f in files] == [False, False, True]


@pytest.mark.xfail(
    strict=True,
    reason="BUG: repack_soundbank checks for 'sounbank.json' (typo), so passing the "
    "json path repacks the wrong folder",
)
def test_repack_soundbank_accepts_json_path(tmp_path: Path, monkeypatch):
    calls = []

    def fake_check_call(args):
        calls.append(args)
        raise RuntimeError("stop here")

    monkeypatch.setattr(util.subprocess, "check_call", fake_check_call)
    bnk_dir = tmp_path / "cs_test"

    with pytest.raises(RuntimeError):
        util.repack_soundbank(Path("bnk2json"), bnk_dir / "soundbank.json")

    assert calls[0][1] == str(bnk_dir)
