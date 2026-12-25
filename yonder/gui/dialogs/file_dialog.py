import sys
import os
from contextlib import contextmanager
import crossfiledialog


_dialog_open = False


@contextmanager
def _single_dialog():
    global _dialog_open
    if _dialog_open:
        yield False
        return

    _dialog_open = True
    try:
        yield True
    finally:
        # Native dialogs may raise (e.g. no backend available), which must not
        # block all future dialogs
        _dialog_open = False


def open_file_dialog(
    *,
    title: str = None,
    default_dir: str = None,
    filetypes: dict[str, str] = None,
) -> str:
    with _single_dialog() as ok:
        if not ok:
            return None

        # dpg file dialog sucks, so we use the native one instead
        return crossfiledialog.open_file(
            title=title,
            start_dir=default_dir,
            filter=filetypes,
        )


def open_multiple_dialog(
    *,
    title: str = None,
    default_dir: str = None,
    filetypes: dict[str, str] = None,
) -> list[str]:
    with _single_dialog() as ok:
        if not ok:
            return None

        # dpg file dialog sucks, so we use the native one instead
        return crossfiledialog.open_multiple(
            title=title,
            start_dir=default_dir,
            filter=filetypes,
        )


def save_file_dialog(
    *,
    title: str = None,
    default_dir: str = None,
    default_file: str = None,
    filetypes: dict[str, str] = None,
) -> str:
    with _single_dialog() as ok:
        if not ok:
            return None

        if not title:
            title = "Select file to load"

        if not default_dir:
            default_dir = os.path.dirname(sys.argv[0])

        return crossfiledialog.save_file(
            title=title,
            start_dir=default_dir,
            filter=filetypes,
            default_name=default_file,
        )


def choose_folder(title: str = "Select folder", start_dir: str = None) -> str:
    with _single_dialog() as ok:
        if not ok:
            return None

        # dpg file dialog sucks, so we use the native one instead
        return crossfiledialog.choose_folder(
            title=title,
            start_dir=start_dir,
        )
