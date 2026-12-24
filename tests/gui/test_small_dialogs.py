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


def xfail_create(node_type: str):
    return pytest.param(
        node_type,
        marks=pytest.mark.xfail(
            strict=True,
            reason="BUG: switch containers cannot be created without arguments",
        ),
    )


@pytest.mark.parametrize(
    "node_type",
    [
        xfail_create(t) if t in ("SwitchContainer", "MusicSwitchContainer") else t
        for t in CREATE_TYPES
    ],
)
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


@pytest.mark.xfail(
    strict=True, reason="BUG: keeping the name of a node in the rename dialog fails"
)
def test_rename_node_unchanged(demo: Soundbank, dpg_ctx):
    from yonder.gui.dialogs.rename_node_dialog import rename_node_dialog

    rename_node_dialog(demo, demo[1002])
    window = rename_window()
    click(window, "Commence")
    assert 1002 in demo
    assert not dpg.does_item_exist(window)


@pytest.mark.xfail(
    strict=True, reason="BUG: renaming a node to an existing id fails without a message"
)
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
