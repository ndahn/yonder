from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import MusicRandomSequenceContainer, Soundbank
from yonder.gui.widgets.decision_tree_editor import add_decision_tree_editor


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


@pytest.fixture
def editor(demo: Soundbank, dpg_ctx):
    changes = []
    with dpg.window():
        widget = add_decision_tree_editor(
            demo[2010], lambda s, owner, u: changes.append(owner), bnk=demo
        )
    widget.changes = changes
    return widget


def test_editor_lists_branches(editor):
    paths = [path for path, _ in editor.branches()]
    assert (calc_hash("yonder_music_a"),) in paths


def test_editor_add_branch_sets_parent(demo: Soundbank, editor):
    mrsc = MusicRandomSequenceContainer.new(2030)
    demo.add_nodes(mrsc)

    # As called by the state path dialog
    editor._on_state_path_created(None, ["yonder_music_b"], mrsc.id)
    msc = demo[2010]
    assert msc.get_flat_tree(string_keys=False)[(calc_hash("yonder_music_b"),)] == 2030
    assert editor.changes
    assert mrsc.parent == msc.id

    demo.solve()
    assert demo.verify() <= 1


def test_editor_add_branch_moves_node(demo: Soundbank, editor):
    msc, mrsc, seg = demo[2010], demo[2011], demo[2012]

    editor._on_state_path_created(None, ["yonder_music_b"], seg.id)
    assert seg.parent == msc.id
    assert seg.id not in mrsc.children

    demo.solve()
    assert demo.verify() <= 1


def test_editor_delete_branch(demo: Soundbank, editor):
    msc = demo[2010]
    ((path, branch),) = [
        (p, b) for p, b in editor.branches() if p == (calc_hash("yonder_music_a"),)
    ]
    editor._on_delete_branch(None, None, (branch, len(path) - 1))
    assert (calc_hash("yonder_music_a"),) not in msc.get_flat_tree(string_keys=False)
