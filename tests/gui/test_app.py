"""The main application window, driven through its own methods and menus."""

from __future__ import annotations
import json
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.types import Action, Event, Sound, Soundbank

from dpg_helpers import click, find_dialog, flush_frames, new_windows, trigger
from helpers import write_test_wem
from yonder.gui.widgets import is_row_visible


@pytest.fixture
def loaded(app, demo_bank_path: Path):
    app._load_soundbank(demo_bank_path)
    flush_frames()
    return app


def test_boot(app):
    assert app.bnk is None
    flush_frames()


def test_load_soundbank(loaded, demo_bank_path: Path):
    app = loaded
    assert isinstance(app.bnk, Soundbank)
    assert app.bnk.json_path == demo_bank_path
    assert app.config.recent_files[0] == str(demo_bank_path.absolute())
    # All events are listed, the actor mixer is a global
    assert set(app.event_map) == {e.id for e in app.bnk.query(node_type=Event)}
    amx = next(app.bnk.query(node_type="ActorMixer"))
    assert amx.id in app.globals_map


def test_load_missing_soundbank(app, tmp_path: Path, logged_errors):
    app._load_soundbank(tmp_path / "missing" / "soundbank.json")
    assert app.bnk is None
    assert len(logged_errors) == 1
    logged_errors.clear()


def test_select_every_node(loaded):
    app = loaded
    for node in list(app.bnk):
        app._on_node_selected(None, True, node)
        flush_frames()

        assert app._selected_node is node
        assert json.loads(dpg.get_value(app._t("json"))) == json.loads(node.json())


def test_select_every_section(loaded):
    app = loaded
    for name in list(app.bnk.sections):
        app.select_section(name)
        flush_frames()
        assert app._selected_section is app.bnk.sections[name]


def test_jump_to_node(loaded):
    app = loaded
    snd = app.bnk[1002]
    app.jump_to_node(snd)
    flush_frames()
    assert app._selected_node is snd


def test_jump_to_node_below_global(loaded, logged_errors):
    app = loaded
    # No event plays the layer container, it is only listed below the actor mixer
    lc = app.bnk[1020]
    app.jump_to_node(lc)
    flush_frames()

    assert app._selected_node is lc
    assert not logged_errors
    table = app._t("globals_table")
    assert dpg.get_value(app._t("bank_tabs")) == app._t("tab_globals")
    rows = [
        r
        for r in dpg.get_item_children(table, slot=1)
        if dpg.get_item_alias(r).startswith(app._t("node_1020"))
    ]
    assert any(is_row_visible(table, r) for r in rows)


def test_jump_to_missing_node(loaded, logged_errors):
    loaded.jump_to_node(987654321)
    assert len(logged_errors) == 1
    logged_errors.clear()


def test_apply_json(loaded):
    app = loaded
    snd: Sound = app.bnk[1002]
    app.jump_to_node(snd)
    write_test_wem(app.bnk.bnk_dir / "424242.wem")

    data = json.loads(dpg.get_value(app._t("json")))
    data["body"]["Sound"]["bank_source_data"]["media_information"]["source_id"] = 424242
    dpg.set_value(app._t("json"), json.dumps(data))
    app.apply_json()

    assert app.bnk[1002].bank_source_data.source_id == 424242


def test_reset_from_json(loaded):
    app = loaded
    snd: Sound = app.bnk[1002]
    app.jump_to_node(snd)
    snd.bank_source_data.source_id = 424242

    app.reset_from_json()
    assert snd.bank_source_data.source_id == 1002 + 100000


def test_apply_section_json(loaded):
    app = loaded
    app.select_section("BKHD")

    data = json.loads(dpg.get_value(app._t("json")))
    data["body"]["BKHD"]["project_id"] = 4242
    dpg.set_value(app._t("json"), json.dumps(data))
    app.apply_json()

    assert app.bnk.sections["BKHD"].project_id == 4242


def test_apply_hirc_section_json_keeps_nodes(loaded):
    app = loaded
    num_nodes = len(app.bnk)
    app.select_section("HIRC")

    dpg.set_value(app._t("json"), dpg.get_value(app._t("json")))
    app.apply_json()
    assert len(app.bnk) == num_nodes


def test_copy_paste_hierarchy(loaded, clipboard):
    app = loaded
    rsc = app.bnk[1001]
    num_nodes = len(app.bnk)

    app.jump_to_node(rsc)
    app.node_copy_hierarchy()
    assert "yonder_nodes" in json.loads(clipboard[-1])

    amx = next(app.bnk.query(node_type="ActorMixer"))
    app.jump_to_node(amx)
    app.node_paste()

    # The rsc and its two sounds were duplicated with new IDs
    assert len(app.bnk) == num_nodes + 3
    new_rsc = next(n for n in amx.children.items if n not in (1001, 1010, 1020))
    new_rsc = app.bnk[new_rsc]
    assert new_rsc.parent == amx.id
    assert len(new_rsc.children.items) == 2
    for cid in new_rsc.children.items:
        assert cid not in (1002, 1003)
        assert app.bnk[cid].parent == new_rsc.id


def test_paste_into_bank(loaded, clipboard):
    app = loaded
    num_nodes = len(app.bnk)
    num_pinned = len(app.get_pinned_objects())

    app.jump_to_node(app.bnk[1001])
    app.node_copy_hierarchy()
    app._on_node_selected(None, True, None)
    trigger(app._t("menu/paste_clipboard"), set_value=False)

    # No events, no questions
    assert not dpg.does_item_exist(app._t("paste_events_dialog"))
    new = app.bnk.hirc.objects[num_nodes:]
    assert len(new) == 3
    root = new[0]
    assert root.id != 1001
    # Not attached anywhere, but easy to find
    assert all(root.id not in getattr(n, "children", []) for n in app.bnk)
    assert len(app.get_pinned_objects()) == num_pinned + len(new)
    assert root.parent == 0
    assert sorted(root.children) == sorted(n.id for n in new[1:])


def test_paste_events(loaded, clipboard):
    from yonder.hash import calc_hash

    app = loaded
    num_nodes = len(app.bnk)
    app.jump_to_node(app.bnk["Play_s123456789"])
    app.node_copy_hierarchy()
    app._bank_paste_clipboard()

    # The names have to be changed first
    dlg = app._t("paste_events_dialog")
    assert dpg.does_item_exist(dlg)
    assert dpg.get_item_alias(find_dialog("Taken")) == dlg
    click(dlg, "Paste")
    assert len(app.bnk) == num_nodes
    assert "1 conflicts need to be resolved" in dpg.get_value(f"{dlg}/notification")

    dpg.set_value(f"{dlg}/find", "s123")
    dpg.set_value(f"{dlg}/replace", "s987")
    click(dlg, "Replace in all names")
    click(dlg, "Paste")
    assert not dpg.does_item_exist(dlg)

    # The event comes with its action and the structure it plays
    new = app.bnk.hirc.objects[num_nodes:]
    assert len(new) == 5
    event = app.bnk["Play_s987456789"]
    assert event.id == calc_hash("Play_s987456789")
    action = app.bnk[event.actions[0]]
    assert action in new
    assert app.bnk[action.external_id] in new


def test_paste_events_dialog(dpg_ctx, demo_bank_path: Path):
    from yonder.gui.dialogs.paste_events_dialog import paste_events_dialog

    bnk = Soundbank.load(demo_bank_path)
    chosen = []
    events = [Event.new("Play_a"), Event.new("Play_b"), Event(4242)]
    dlg = paste_events_dialog(bnk, events, chosen.append)

    # Names that are free can stay, unnamed events keep their IDs
    assert not dpg.get_item_configuration(dlg._t("notification"))["show"]
    trigger(dlg._t(f"name_{events[1].id}"), "Play_a")
    assert dpg.get_value(dlg._t(f"status_{events[1].id}")) == "Duplicate"
    click(dlg.tag, "Paste")
    assert not chosen

    trigger(dlg._t(f"name_{events[1].id}"), "Play_s123456789")
    assert dpg.get_value(dlg._t(f"status_{events[1].id}")) == "Taken"
    trigger(dlg._t(f"name_{events[1].id}"), " Play_c ")
    click(dlg.tag, "Paste")
    assert chosen == [{events[0].id: "Play_a", events[1].id: "Play_c", 4242: "#4242"}]


def test_paste_into_bank_keeps_external_parent(loaded, clipboard):
    app = loaded
    rsc = app.bnk[1001]
    rsc.parent = 123  # e.g. an actor mixer in the game's main bank
    app.jump_to_node(rsc)
    app.node_copy_hierarchy()
    app._bank_paste_clipboard()

    assert app.bnk.hirc.objects[-3].parent == 123


def test_clear_events(loaded):
    app = loaded
    bnk = app.bnk
    amx = next(bnk.query(node_type="ActorMixer"))
    # Actions may target actor mixers and busses, these stay
    bnk.add_nodes(Action.new_stop(1040, amx), Action.new_stop(1041, bnk[2000]))
    bnk.add_nodes(Event.new("Stop_all", [1040, 1041]))
    app.jump_to_node(bnk[1002])

    trigger(app._t("menu/clear_events"), set_value=False)

    assert not list(bnk.query(node_type=Event))
    for nid in (1001, 1002, 1003, 1030, 1031, 1040, 1041, 2010, 2011, 2012, 2013):
        assert nid not in bnk
    # Nodes not played by any event are kept
    for nid in (amx.id, 1010, 1011, 1020, 1021, 2000, 2001):
        assert nid in bnk
    assert app._selected_node is None
    assert not app.event_map


def test_move_node(loaded, clipboard):
    app = loaded
    snd = app.bnk[1002]
    rsc = app.bnk[1001]
    lc = app.bnk[1020]

    app.jump_to_node(snd)
    app.node_copy()
    app.jump_to_node(lc)
    app.node_move()

    assert snd.id in lc.children
    assert snd.id not in rsc.children
    assert snd.parent == lc.id


def test_delete_node(loaded):
    app = loaded
    snd = app.bnk[1002]
    app.jump_to_node(snd)
    app.node_delete()

    assert 1002 not in app.bnk
    assert 1002 not in app.bnk[1001].children


def test_tree_tab_follows_structure_changes(loaded):
    from yonder.types import Sound

    app = loaded
    rsc = app.bnk[1001]
    app.jump_to_node(rsc)

    # As the node panel does when a child is added
    snd = Sound.new(app.bnk.new_id())
    app.bnk.add_nodes(snd)
    rsc.attach(snd)
    app._on_structure_changed()
    flush_frames()

    assert app._selected_node is rsc
    assert snd.id in app._graph_widget._g


def test_delete_tree(loaded):
    app = loaded
    app.jump_to_node(app.bnk[1001])
    app.node_delete_tree()

    for nid in (1001, 1002, 1003):
        assert nid not in app.bnk


@pytest.mark.parametrize("choice, deleted", [("Yes", True), ("No", False)])
def test_delete_event_with_related(loaded, choice: str, deleted: bool, caplog):
    app = loaded
    play_evt = next(
        e for e in app.bnk.query(node_type=Event) if e.name.startswith("Play_s")
    )
    stop_evt = next(
        e for e in app.bnk.query(node_type=Event) if e.name.startswith("Stop_s")
    )

    app.jump_to_node(play_evt)
    app.node_delete()
    # Nothing happened yet
    assert play_evt.id in app.bnk
    assert "Deleted" not in caplog.text

    dialog = find_dialog("Delete related play/stop events?")
    click(dialog, choice)
    assert f"Deleted {play_evt}" in caplog.text
    assert (f"Deleted {stop_evt}" in caplog.text) == deleted

    assert play_evt.id not in app.bnk
    assert (stop_evt.id not in app.bnk) == deleted
    # The lists show the result
    assert play_evt.id not in app.event_map
    assert (stop_evt.id not in app.event_map) == deleted


def test_right_click_selects_the_row(loaded):
    from yonder.gui.widgets.table_tree_nodes import get_foldable_row_descriptor

    app = loaded
    first, second = list(app.bnk.query(node_type=Event))[:2]

    def selectable(node) -> int:
        return get_foldable_row_descriptor(app._get_node_row(node.id)).selectable

    # A left click highlights the selectable before the callback runs
    dpg.set_value(selectable(first), True)
    app.select_node(first)

    # Right clicking another row selects and highlights it instead
    app._open_context_menu(None, None, (selectable(second), second))
    assert app._selected_node is second
    assert dpg.get_value(selectable(second))
    assert not dpg.get_value(selectable(first))


def test_open_in_graph_designer(loaded):
    from yonder.gui.widgets import DpgItem

    app = loaded
    amx = next(app.bnk.query(node_type="ActorMixer"))

    def open_menu(node) -> bool:
        app.jump_to_node(node)
        app._open_context_menu(app._selected_root, None, (app._selected_root, node))
        return dpg.get_item_configuration(app._t("context/designer"))["show"]

    assert not open_menu(amx)
    assert open_menu(app.bnk[1001])
    trigger(app._t("context/designer"), set_value=False)

    dlg = DpgItem.get_instance(app._t("graph_designer_dialog"))
    # Only the loaded rsc, its two sounds and the actor mixer
    assert len(dlg._g) == 4

    # Loaded into the open designer
    app.jump_to_node(app.bnk[1010])
    app.node_open_in_designer()
    assert len(dlg._g) == 8


def test_comparison_and_create_node_dialogs(loaded):
    app = loaded
    app._open_create_node_dialog()
    app.jump_to_node(app.bnk[1002])
    app.set_comparison_left()
    app.jump_to_node(app.bnk[1003])
    app.set_comparison_right()

    dlg = app._get_comparison_dialog()
    assert dlg.node_a is app.bnk[1002]
    assert dlg.node_b is app.bnk[1003]
    assert dlg.tag != app._t("create_node_dialog")


def test_pin_nodes(loaded):
    app = loaded
    app.add_pinned_objects([1002, app.bnk[1003]])
    assert app.get_pinned_objects() == [1002, 1003]

    app.remove_pinned_object(1002)
    assert app.get_pinned_objects() == [1003]

    app.remove_all_pinned_objects()
    assert app.get_pinned_objects() == []


def test_filter_events(loaded):
    app = loaded
    dpg.set_value(app._t("events_filter"), "type=Sound")
    app._regenerate_events_list()
    names = {app.bnk[nid].name for nid in app.event_map}
    assert names == {"Play_s123456789", "Stop_s123456789"}


def test_save_and_reload(loaded):
    app = loaded
    app.bnk[1002].bank_source_data.source_id = 424242
    app._save_soundbank()

    app._load_soundbank(app.bnk.json_path)
    assert app.bnk[1002].bank_source_data.source_id == 424242


@pytest.mark.parametrize(
    "method",
    [
        "_open_about_dialog",
        "_open_licenses_dialog",
        "_open_settings_dialog",
        "_open_new_soundbank_dialog",
        "_open_create_node_dialog",
        "_open_calc_hash_dialog",
        "_open_convert_wavs_dialog",
        "_open_unmangle_soundbanks_dialog",
        "_open_mass_transfer_dialog",
        "_open_export_sounds_dialog",
        "_open_bank_rename_dialog",
        "_open_simple_sound_dialog",
        "_open_batch_sound_builder_dialog",
        "_open_boss_track_dialog",
        "_open_area_bgm_dialog",
        "_open_replace_music_dialog",
        "_open_graph_designer_dialog",
    ],
)
def test_open_dialog(loaded, method: str):
    before = set(dpg.get_windows())
    getattr(loaded, method)()
    flush_frames()
    assert new_windows(before)
    # Opening it again focuses the existing dialog
    num = len(dpg.get_windows())
    getattr(loaded, method)()
    flush_frames()
    assert len(dpg.get_windows()) == num


def test_change_language(app):
    app._change_language("zhcn")
    assert app.config.language == "zhcn"
    app._change_language("English")
    assert app.config.language == "en"
