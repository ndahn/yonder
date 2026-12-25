from __future__ import annotations

import pytest
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash
from yonder.types import Soundbank

from dpg_helpers import click, find_items, trigger


@pytest.fixture
def demo(demo_bank_path) -> Soundbank:
    return Soundbank.load(demo_bank_path)


# === Create node ===

CREATE_TYPES = [
    "ActorMixer",
    "Attenuation",
    "AudioDevice",
    "AuxiliaryBus",
    "Bus",
    "DialogueEvent",
    "EffectCustom",
    "EffectShareSet",
    "Event",
    "LFOModulator",
    "LayerContainer",
    "MusicRandomSequenceContainer",
    "MusicSegment",
    "MusicSwitchContainer",
    "MusicTrack",
    "RandomSequenceContainer",
    "Sound",
    "State",
    "SwitchContainer",
    "TimeModulator",
]


def test_create_node_types(empty_bank: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.create_node_dialog import create_node_dialog

    dlg = create_node_dialog(empty_bank, lambda node: None)
    assert sorted(dpg.get_item_configuration(dlg._t("node_type"))["items"]) == sorted(
        CREATE_TYPES
    )


@pytest.mark.parametrize("node_type", CREATE_TYPES)
def test_create_node(empty_bank: Soundbank, dpg_ctx, node_type: str):
    from yonder.gui.dialogs.create_node_dialog import create_node_dialog

    created = []
    dlg = create_node_dialog(empty_bank, created.append)
    trigger(dlg._t("node_type"), node_type)
    click(dlg.tag, "Make!")

    (node,) = created
    assert type(node).__name__ == node_type
    assert node.id in empty_bank
    assert not dpg.does_item_exist(dlg.tag)
    empty_bank.solve()
    assert empty_bank.verify() <= 1


def test_create_node_id_exists(empty_bank: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.create_node_dialog import create_node_dialog
    from yonder.types import ActorMixer

    existing = ActorMixer.new(1234)
    empty_bank.add_nodes(existing)
    created = []
    dlg = create_node_dialog(empty_bank, created.append)
    trigger(dlg._t("node_type"), "ActorMixer")
    trigger(f"{dlg._t('arg_nid')}/hash", "1234")
    click(dlg.tag, "Make!")

    assert not created
    assert dpg.get_value(dlg._t("notification")) == "ID already exists in bank"


# === Rename ===


def rename_window():
    (window,) = [
        w
        for w in dpg.get_windows()
        if dpg.get_item_label(w) in ("Rename Node", "Rename Bank")
    ]
    return window


def test_rename_node(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.rename_node_dialog import rename_node_dialog

    renamed = []
    node = demo[1002]
    rename_node_dialog(demo, node, renamed.append)
    window = rename_window()
    (string_input,) = find_items(window, label="String", type="mvInputText")
    trigger(string_input, "yonder_renamed")
    click(window, "Commence")

    assert renamed == [node]
    assert node.id == calc_hash("yonder_renamed")
    assert node.id in demo[1001].children
    assert not dpg.does_item_exist(window)


def test_rename_node_unchanged(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.rename_node_dialog import rename_node_dialog

    rename_node_dialog(demo, demo[1002])
    window = rename_window()
    click(window, "Commence")
    assert 1002 in demo
    assert not dpg.does_item_exist(window)


def test_rename_node_existing(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.rename_node_dialog import rename_node_dialog

    rename_node_dialog(demo, demo[1002])
    window = rename_window()
    (hash_input,) = find_items(window, label="Hash", type="mvInputText")
    trigger(hash_input, "1003")
    click(window, "Commence")

    assert 1002 in demo
    assert dpg.does_item_exist(window)
    assert find_items(
        window,
        predicate=lambda i: dpg.get_value(i) == "ID already exists in bank",
    )


@pytest.mark.parametrize("rename_dir", [True, False])
def test_rename_bank(demo: Soundbank, dpg_ctx, rename_dir: bool):
    from yonder.gui.dialogs.rename_bank_dialog import rename_bank_dialog

    old_dir = demo.bnk_dir
    renamed = []
    rename_bank_dialog(demo, renamed.append)
    window = rename_window()
    (string_input,) = find_items(window, label="String", type="mvInputText")
    trigger(string_input, "cs_c9999")
    (checkbox,) = find_items(window, type="mvCheckbox")
    dpg.set_value(checkbox, rename_dir)
    click(window, "Commence")

    assert renamed == [demo]
    assert demo.bank_id == calc_hash("cs_c9999")
    assert (demo.bnk_dir.name == "cs_c9999") == rename_dir
    assert old_dir.exists() != rename_dir


# === Calc hash ===


def test_calc_hash(dpg_ctx):
    from yonder.gui.dialogs.calc_hash_dialog import calc_hash_dialog

    calc_hash_dialog()
    (window,) = [w for w in dpg.get_windows() if dpg.get_item_label(w) == "Calc Hash"]
    (string_input,) = find_items(window, label="String", type="mvInputText")
    (hash_input,) = find_items(window, label="Hash", type="mvInputText")

    trigger(string_input, "Play_s123456789")
    assert dpg.get_value(hash_input) == str(calc_hash("Play_s123456789"))

    (radio,) = find_items(window, type="mvRadioButton")
    trigger(radio, "hex")
    assert dpg.get_value(hash_input) == hex(calc_hash("Play_s123456789"))[2:]

    trigger(radio, "decimal")
    assert dpg.get_value(hash_input) == str(calc_hash("Play_s123456789"))


# === New soundbank ===


@pytest.fixture
def new_bank_dialog(dpg_ctx):
    from yonder.gui.dialogs.new_soundbank_dialog import new_soundbank_dialog

    created = []
    dlg = new_soundbank_dialog(created.append)
    dlg.created = created
    return dlg


def choose_bank_folder(dlg, file_dialogs, folder) -> None:
    (button,) = find_items(dpg.get_item_parent(dlg._t("path")), type="mvImageButton")
    file_dialogs.answer(folder)
    trigger(button, set_value=False)


def test_new_soundbank(new_bank_dialog, file_dialogs, tmp_path):
    dlg = new_bank_dialog
    choose_bank_folder(dlg, file_dialogs, tmp_path)
    dpg.set_value(dlg._t("name"), "cs_c4242")
    click(dlg.tag, "Onto Eternity!")

    (bnk,) = dlg.created
    assert bnk.bank_id == calc_hash("cs_c4242")
    assert bnk.bnk_dir == tmp_path / "cs_c4242"
    assert bnk.json_path.is_file()
    assert Soundbank.load(bnk.json_path).bank_id == bnk.bank_id
    assert not dpg.does_item_exist(dlg.tag)


def test_new_soundbank_validation(new_bank_dialog, file_dialogs, tmp_path):
    dlg = new_bank_dialog
    message = lambda: dpg.get_value(dlg._t("notification"))  # noqa: E731

    dpg.set_value(dlg._t("name"), "")
    click(dlg.tag, "Onto Eternity!")
    assert message() == "Name cannot be empty"

    dpg.set_value(dlg._t("name"), "cs_c4242")
    click(dlg.tag, "Onto Eternity!")
    assert message() == "No path specified"

    (tmp_path / "cs_c4242").mkdir()
    (tmp_path / "cs_c4242" / "something.txt").write_text("")
    choose_bank_folder(dlg, file_dialogs, tmp_path)
    click(dlg.tag, "Onto Eternity!")
    assert message() == "cs_c4242 exists and is not empty"
    assert not dlg.created


# === Settings ===


@pytest.fixture
def settings(gui_config, dpg_ctx):
    from yonder.gui.dialogs.settings_dialog import settings_dialog

    return settings_dialog()


def save_settings(dlg) -> dict:
    import yaml
    from yonder.gui import config as config_module

    click(dlg.tag, "Save")
    assert not dpg.does_item_exist(dlg.tag)
    with open(config_module.get_default_config_path()) as f:
        return yaml.safe_load(f)


def test_settings_bank_folders(settings, gui_config, file_dialogs, tmp_path):
    file_dialogs.answer(tmp_path / "banks")
    click(settings._t("soundbank_dirs") + "/table", "+ Add Paths")
    assert gui_config.bankdirs == [str(tmp_path / "banks")]

    assert save_settings(settings)["bankdirs"] == [str(tmp_path / "banks")]


def test_settings_hash_dicts(settings, gui_config, file_dialogs, tmp_path):
    from yonder.hash import lookup_name

    names = tmp_path / "names.txt"
    names.write_text("yonder_settings_test\n")
    file_dialogs.answer([names])
    click(settings._t("hash_dirs") + "/table", "+ Add Files")
    assert gui_config.hash_dicts == [str(names)]

    assert save_settings(settings)["hash_dicts"] == [str(names)]
    # Dictionaries are applied when saving
    assert lookup_name(calc_hash("yonder_settings_test")) == "yonder_settings_test"


def test_settings_remove_hash_dict(gui_config, dpg_ctx, file_dialogs, tmp_path):
    from yonder.gui.dialogs.settings_dialog import settings_dialog
    from yonder.hash import lookup_name, unload_lookup_table
    from dpg_helpers import click_remove

    names = tmp_path / "names.txt"
    names.write_text("yonder_removed_test\n")
    gui_config.hash_dicts = [str(names)]
    gui_config.load_hash_dicts()
    assert lookup_name(calc_hash("yonder_removed_test")) == "yonder_removed_test"

    try:
        dlg = settings_dialog()
        click_remove(dlg._t("hash_dirs") + "/table", 0)
        save_settings(dlg)
        assert lookup_name(calc_hash("yonder_removed_test"), None) is None
    finally:
        unload_lookup_table(names)

def test_settings_cache_size(settings, gui_config, monkeypatch):
    from yonder import util
    from yonder.util import get_max_temp_size

    # Restored after the test
    monkeypatch.setattr(util, "_max_tmp_size_mb", get_max_temp_size())

    (size_input,) = find_items(settings.tag, label="Max. Cache Size (MB)")
    trigger(size_input, 123)
    assert gui_config.max_cache_size_mb == 123

    assert save_settings(settings)["max_cache_size_mb"] == 123
    assert get_max_temp_size() == 123


def test_settings_toggles(settings, gui_config):
    trigger(settings._t("prune_hash_tables"), not gui_config.prune_hash_tables)
    expected = gui_config.prune_hash_tables
    assert save_settings(settings)["prune_hash_tables"] == expected
