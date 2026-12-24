"""Dialogs of the tools menu that work on files."""

from __future__ import annotations
from pathlib import Path

import pytest
from dearpygui import dearpygui as dpg

from yonder.types import Soundbank

from dpg_helpers import click, find_items, trigger


def message(dlg) -> str:
    if not dpg.is_item_shown(dlg._t("notification")):
        return ""
    return dpg.get_value(dlg._t("notification"))


def pick_path(root, label: str, file_dialogs, answer) -> None:
    """Use the file button of the path widget with the given label."""
    (text,) = [t for t in find_items(root, type="mvText") if dpg.get_value(t) == label]
    (button,) = find_items(dpg.get_item_parent(text), type="mvImageButton")
    file_dialogs.answer(answer)
    trigger(button, set_value=False)


# === Export sounds ===


@pytest.fixture
def export_dialog(dpg_ctx, monkeypatch):
    from yonder.gui.dialogs import export_sounds_dialog as module

    opened = []
    monkeypatch.setattr(module, "exec_file_native", opened.append)
    dlg = module.export_sounds_dialog()
    dlg.opened = opened
    return dlg


@pytest.mark.parametrize(
    "convert",
    [
        True,
        pytest.param(
            False,
            marks=pytest.mark.xfail(
                strict=True, reason="BUG: exporting sounds without converting fails"
            ),
        ),
    ],
)
def test_export_sounds(
    export_dialog, demo_bank_path: Path, file_dialogs, tmp_path: Path, convert
):
    dlg = export_dialog
    out_dir = tmp_path / "export"
    out_dir.mkdir()
    pick_path(dlg.tag, "Soundbank", file_dialogs, demo_bank_path)
    pick_path(dlg.tag, "Output folder", file_dialogs, out_dir)
    dpg.set_value(dlg._t("convert_to_wav"), convert)
    click(dlg.tag, "Yoink!")

    bnk = Soundbank.load(demo_bank_path)
    suffix = ".wav" if convert else ".wem"
    expected = {f"{sid}{suffix}" for sid, _ in bnk.sound_sources()}
    assert {p.name for p in out_dir.iterdir()} == expected
    assert dlg.opened == [out_dir]
    assert not dpg.does_item_exist(dlg.tag)


def test_export_sounds_validation(export_dialog, demo_bank_path, file_dialogs):
    dlg = export_dialog
    click(dlg.tag, "Yoink!")
    assert message(dlg) == "No soundbank loaded"

    pick_path(dlg.tag, "Soundbank", file_dialogs, demo_bank_path)
    click(dlg.tag, "Yoink!")
    assert message(dlg) == "Invalid output directory"
