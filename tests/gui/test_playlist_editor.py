"""The playlist editor of music random sequence containers."""

from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.enums import RandomMode, RandomSequenceMode
from yonder.types import PlaylistTreeItem
from yonder.gui.widgets.music_playlist_editor import add_music_playlist_editor

from dpg_helpers import find_items, trigger


@pytest.fixture
def editor(dpg_ctx):
    root = PlaylistTreeItem.new(RandomSequenceMode.ContinuousSequence)
    for segment_id in (11, 12):
        leaf = PlaylistTreeItem.new(RandomSequenceMode.Inherit, parent=root)
        leaf.item.segment_id = segment_id
        root.children.append(leaf)

    changes = []
    with dpg.window():
        widget = add_music_playlist_editor(
            root, lambda s, playlist, u: changes.append(playlist)
        )
    widget.changes = changes
    widget.original = root
    return widget


def rows(editor) -> list[int]:
    return dpg.get_item_children(editor.tag, slot=1)


def row_of(editor, node: PlaylistTreeItem) -> int:
    (row,) = [r for r in rows(editor) if dpg.get_item_user_data(r) is node]
    return row


def test_playlist_editor_rows(editor):
    playlist = editor.playlist
    assert playlist is not editor.original
    assert len(rows(editor)) == 3
    labels = [
        dpg.get_value(t)
        for r in rows(editor)[1:]
        for t in find_items(r, type="mvText")[:1]
    ]
    assert labels == ["Item 0", "Item 1"]


def test_playlist_editor_root_settings(editor):
    root_row = rows(editor)[0]
    mode_combo, shuffle_combo = find_items(root_row, type="mvCombo")
    weight, loops = find_items(root_row, type="mvDragInt")

    trigger(mode_combo, RandomSequenceMode.StepRandom.name)
    assert editor.playlist.item.ers_type == RandomSequenceMode.StepRandom
    trigger(shuffle_combo, RandomMode.Shuffle.name)
    assert editor.playlist.item.shuffle == 1
    trigger(shuffle_combo, RandomMode.Standard.name)
    assert editor.playlist.item.shuffle == 0
    trigger(loops, 3)
    assert editor.playlist.item.loop_min == 3
    assert len(editor.changes) == 4


def test_playlist_editor_context_menu(editor):
    playlist = editor.playlist
    first, second = playlist.children

    # Turning a leaf into a branch hands its segment to the new child
    editor._ctx_row = row_of(editor, first)
    editor._add_child()
    assert first.item.segment_id == 0
    assert [c.item.segment_id for c in first.children] == [11]

    editor._ctx_row = row_of(editor, second)
    editor._add_sibling()
    assert len(playlist.children) == 3

    editor._ctx_row = row_of(editor, second)
    editor._delete_node()
    assert second not in playlist.children
    assert len(rows(editor)) == 4
    assert len(editor.changes) == 3

    # The flattened wwise playlist matches the tree
    items = playlist.to_wwise_playlist()
    assert [i.child_count for i in items] == [2, 1, 0, 0]


def test_playlist_editor_drop(editor):
    playlist = editor.playlist
    first, second = playlist.children

    # Dropping a leaf on another leaf moves it behind that one
    editor._on_item_drop(
        find_items(row_of(editor, second), type="mvText")[0], first, None
    )
    assert playlist.children == [second, first]
    assert editor.changes
