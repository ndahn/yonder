from __future__ import annotations
import shutil
from pathlib import Path

import pytest

from yonder.convenience import BgmTrack, BossBgm, create_boss_bgm
from yonder.enums import GroupType
from yonder.hash import calc_hash
from yonder.types import MusicSwitchContainer, Soundbank
from yonder.types.serialization import verify_values


@pytest.fixture
def wem(sample_wem: Path, bank_dir: Path) -> Path:
    wem = bank_dir / "123456.wem"
    shutil.copy(sample_wem, wem)
    return wem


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
