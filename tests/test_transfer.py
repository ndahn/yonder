from __future__ import annotations
from pathlib import Path

import pytest

from yonder.types import ActorMixer, Sound, Soundbank
from yonder.transfer import copy_event, copy_wwise_events
from yonder.export import collect_sources, export_wems

from helpers import build_demo_bank, empty_bank_data, write_test_wem


def new_bank(path: Path) -> Soundbank:
    bnk = Soundbank.from_dict(path / "soundbank.json", empty_bank_data())
    path.mkdir(parents=True)
    return bnk


@pytest.fixture
def src(tmp_path: Path) -> Soundbank:
    bnk = new_bank(tmp_path / "src")
    nodes = build_demo_bank(bnk)
    # Like in vanilla banks, play actions name their own bank
    nodes["play"].params.bank_id = bnk.bank_id
    bnk.save()

    for source_id, _ in bnk.sound_sources():
        write_test_wem(bnk.bnk_dir / f"{source_id}.wem", 0.2)

    return bnk


@pytest.fixture
def dst(tmp_path: Path) -> Soundbank:
    bnk = new_bank(tmp_path / "dst")
    bnk.bank_id = 424242
    return bnk


def test_copy_event(src: Soundbank, dst: Soundbank):
    evt = copy_event(src, dst, src["Play_s123456789"], "Play_s999999999")
    assert evt.name == "Play_s999999999"
    assert evt.id in dst
    (action,) = [dst[a] for a in evt.actions]
    # References to the source bank now point to the destination
    assert action.params.bank_id == dst.bank_id
    # The source is untouched
    assert src[1030].params.bank_id == src.bank_id


@pytest.mark.xfail(
    strict=True,
    reason="BUG: actions naming their own bank are treated as external when copying",
)
def test_copy_wwise_events(src: Soundbank, dst: Soundbank):
    copy_wwise_events(src, dst, {"Play_s123456789": "Play_s999999999"})

    assert "Play_s999999999" in dst
    for nid in (1001, 1002, 1003):
        assert nid in dst
    # The parent chain up to the actor mixer is copied as well
    rsc = dst[1001]
    assert rsc.parent in dst
    assert (dst.bnk_dir / "101002.wem").is_file()

    dst.solve()
    assert dst.verify() <= 1


@pytest.mark.xfail(
    strict=True,
    reason="BUG: the actor mixer override is applied to the source node",
)
def test_copy_wwise_events_amx_override(src: Soundbank, dst: Soundbank):
    amx = ActorMixer.new(5000, parent=next(dst.query(node_type=ActorMixer)).id)
    dst.add_nodes(amx)
    src_parent = src[1001].parent

    # Not relying on the bank id translation, see above
    src[1030].params.bank_id = 0
    copy_wwise_events(
        src, dst, {"Play_s123456789": "Play_s999999999"}, amx_override=amx
    )

    assert src[1001].parent == src_parent
    assert dst[1001].parent == amx.id
    assert 1001 in amx.children
    dst.solve()
    assert dst.verify() <= 1


def test_copy_wwise_events_skips_existing(src: Soundbank, dst: Soundbank):
    copy_event(src, dst, src["Play_s123456789"])
    count = len(list(dst))
    copy_wwise_events(src, dst, {"Play_s123456789": "Play_s123456789"})
    assert len(list(dst)) == count


def test_copy_wwise_events_requires_event(src: Soundbank, dst: Soundbank):
    with pytest.raises(TypeError):
        copy_wwise_events(src, dst, {1001: "Play_s1"})


def test_collect_sources(src: Soundbank):
    sources = collect_sources(src, ["Play_s123456789", "Stop_s123456789", "missing"])
    assert set(sources) == {"Play_s123456789"}
    assert {s.source_id for s in sources["Play_s123456789"]} == {101002, 101003}


def test_export_wems(src: Soundbank, tmp_path: Path):
    copied, missing = export_wems(
        src, ["Play_s123456789"], tmp_path / "export", prefix="x_"
    )
    assert not missing
    assert sorted(Path(p).name for p in copied) == [
        "x_s123456789_101002.wem",
        "x_s123456789_101003.wem",
    ]


def test_import_wems(empty_bank: Soundbank, tmp_path: Path):
    from yonder.wem import import_wems

    empty_bank.save()
    wem = write_test_wem(tmp_path / "in" / "555000111.wem", 0.2)
    import_wems(empty_bank, [wem])
    assert (empty_bank.bnk_dir / "555000111.wem").is_file()


def test_sound_sources_are_sounds(src: Soundbank):
    # Guards the assumptions of the tests above
    assert isinstance(src[1002], Sound)
    assert src[1002].source_id == 101002
