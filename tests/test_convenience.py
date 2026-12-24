from __future__ import annotations
from pathlib import Path

import pytest

from helpers import write_test_wem

from yonder.convenience import (
    AreaBgm,
    BgmTrack,
    BossBgm,
    DecisionNode,
    create_area_bgm,
    create_boss_bgm,
)
from yonder.enums import GroupType, PropID
from yonder.hash import calc_hash
from yonder.types import MusicSwitchContainer, Soundbank
from yonder.types.serialization import verify_values


@pytest.fixture
def wem(bank_dir: Path) -> Path:
    return write_test_wem(bank_dir / "123456.wem")


@pytest.mark.parametrize("master_branch", ["BossA", ["BossA"]])
def test_create_boss_bgm(empty_bank: Soundbank, wem: Path, master_branch):
    master = MusicSwitchContainer.new(
        empty_bank.new_id(), [("BgmEnemyType", GroupType.State)]
    )
    empty_bank.add_nodes(master)

    nodes = create_boss_bgm(
        empty_bank, master, master_branch, [BossBgm(BgmTrack(wem))] * 2
    )

    boss = next(
        n
        for n in nodes
        if isinstance(n, MusicSwitchContainer) and n.has_argument("BossBattleState")
    )
    flat = boss.get_flat_tree(string_keys=False)
    default = flat[(0,)]
    heatup = flat[(calc_hash("HU1"),)]
    assert flat[(calc_hash("NoBattle"),)] == 0
    assert default > 0 and heatup > 0 and default != heatup
    assert sorted(boss.children.items) == sorted([default, heatup])

    assert master.get_flat_tree(string_keys=False) == {(calc_hash("BossA"),): boss.id}

    for node in nodes:
        verify_values(node, True)


def _location_tree(wem: Path) -> DecisionNode[AreaBgm]:
    leaf = DecisionNode(leaf_value=AreaBgm(regular=BgmTrack(wem)))
    return DecisionNode(
        children=[
            DecisionNode(arg="BgmPlaceType", value="Bgm_000_Green", children=[leaf])
        ]
    )


@pytest.mark.parametrize("master_branch", ["AreaA", ["*", "AreaA"]])
def test_create_area_bgm(empty_bank: Soundbank, wem: Path, master_branch):
    master = MusicSwitchContainer.new(
        empty_bank.new_id(),
        [("BgmPlaceType", GroupType.State), ("CommonPlaceType", GroupType.State)],
        [(["*", "*"], 0)],
    )
    empty_bank.add_nodes(master)

    nodes = create_area_bgm(empty_bank, master, master_branch, _location_tree(wem))

    # A single name is the CommonPlaceType value
    flat = master.get_flat_tree(string_keys=False)
    assert flat[(0, calc_hash("AreaA"))] == nodes[0].id
    for node in nodes:
        verify_values(node, True)


def test_create_area_bgm_properties(empty_bank: Soundbank, wem: Path):
    master = MusicSwitchContainer.new(
        empty_bank.new_id(), [("CommonPlaceType", GroupType.State)]
    )
    empty_bank.add_nodes(master)

    nodes = create_area_bgm(
        empty_bank,
        master,
        ["AreaA"],
        _location_tree(wem),
        properties={PropID.Priority: 50.0, PropID.Volume: -3.0},
    )

    # User properties take precedence over the defaults
    assert nodes[0].get_property(PropID.Priority) == 50.0
    assert nodes[0].get_property(PropID.Volume) == -3.0
