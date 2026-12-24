from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import Game
from yonder.game import get_game_objects
from yonder.gui.dialogs.select_nodes_dialog import (
    select_actormixer,
    select_nodes_dialog,
)

from dpg_helpers import click, find_items, trigger


@pytest.fixture
def amx_dialog(dpg_ctx):
    selected = []
    dlg = select_actormixer(
        lambda s, amx, u: selected.append(amx),
        default_summary_key=Game.EldenRing.name,
    )
    dlg.selected = selected
    return dlg


def listed_ids(dlg) -> set[int]:
    return set(dlg._row_tags)


def id_prefixes() -> tuple[str, str]:
    """A short id prefix and a longer one that matches fewer actor mixers."""
    amx = get_game_objects(Game.EldenRing).amx_summary.actormixers
    ids = sorted(str(a.nid) for a in amx.values() if a.bank)
    short = ids[0][:2]
    long = ids[0][:6]
    assert len([i for i in ids if i.startswith(short)]) > len(
        [i for i in ids if i.startswith(long)]
    )
    return short, long


def test_select_actormixer(amx_dialog):
    dlg = amx_dialog
    amx_id = next(iter(listed_ids(dlg)))
    row = dlg._row_tags[amx_id]
    trigger(row.selectable, True)
    click(dlg.tag, "Okay")

    (amx,) = dlg.selected
    assert amx.nid == amx_id
    assert not dpg.does_item_exist(dlg.tag)


def test_select_actormixer_filter_widens(amx_dialog):
    dlg = amx_dialog
    short, long = id_prefixes()

    trigger(dlg._t("filter"), short)
    short_ids = listed_ids(dlg)
    trigger(dlg._t("filter"), long)
    assert listed_ids(dlg) < short_ids

    trigger(dlg._t("filter"), short)
    assert listed_ids(dlg) == short_ids


def test_select_actormixer_filter_no_match(amx_dialog):
    dlg = amx_dialog
    trigger(dlg._t("filter"), "yonder_nothing_matches_this")
    assert listed_ids(dlg) == set()


def test_select_nodes_dialog(dpg_ctx):
    items = ["alpha", "beta", "alphabet"]
    selected = []
    dlg = select_nodes_dialog(
        lambda filt: [i for i in items if filt in i],
        lambda s, result, u: selected.append(result),
        get_node_label=str,
        multiple=True,
    )
    trigger(dlg._t("filter"), "alpha")
    rows = find_items(dlg._t("table"), type="mvSelectable")
    assert sorted(dpg.get_item_label(r) for r in rows) == ["alpha", "alphabet"]

    for row in rows:
        trigger(row, True)
    click(dlg.tag, "Okay")
    assert sorted(selected[0]) == ["alpha", "alphabet"]


@pytest.mark.parametrize(
    "text, expected", [("1002", "node"), ("#1002", "node"), ("4242", 4242), ("", 0)]
)
def test_select_node_text_entry(demo_bank_path, dpg_ctx, text, expected):
    from yonder import Soundbank
    from yonder.gui.widgets import add_select_node

    bnk = Soundbank.load(demo_bank_path)
    picked = []
    with dpg.window():
        selector = add_select_node(bnk, None, lambda s, n, u: picked.append(n))

    trigger(f"{selector.tag}/text_input", text)
    # Nodes in the bank are passed on as nodes, unknown ids as ints
    assert picked == [bnk[1002] if expected == "node" else expected]
