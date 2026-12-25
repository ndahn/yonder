"""Fixtures for testing the GUI without showing it.

Dear PyGui works without a visible window as long as a viewport exists, it is just
never shown. Nothing is rendered, so:

- ``dpg.split_frame`` is replaced by a no-op, it would raise without a render loop
- tasks queued with ``call_in_frames`` only run when calling ``flush_frames``
- user interaction is simulated by calling an item's callback with ``trigger``
"""

from __future__ import annotations
import gc
import logging
import sys
from pathlib import Path

import pyperclip
import pytest
from dearpygui import dearpygui as dpg

from yonder import util
from yonder.util import logger
from yonder.gui import config as config_module
from yonder.gui import frame_tasks, style
from yonder.gui.designer import graph_designer_node
from yonder.gui.icons import load_icons
from yonder.gui.localization import set_active_language
from yonder.gui.widgets.notifications import global_notification_man

from dpg_helpers import flush_frames
from helpers import (
    build_demo_bank,
    empty_bank_data,
    write_fake_vgmstream,
    write_test_wem,
)


class _ErrorCollector(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def gui_config(tmp_path: Path, monkeypatch) -> config_module.Config:
    """A fresh config that is saved to a temporary folder."""
    cfg_path = tmp_path / "config.yaml"
    monkeypatch.setattr(config_module, "get_default_config_path", lambda: str(cfg_path))
    cfg = config_module.Config()
    cfg.vgmstream_exe = str(write_fake_vgmstream(tmp_path / "tools"))
    monkeypatch.setattr(config_module, "_config", cfg)
    monkeypatch.setattr(config_module, "_loaded_hash_dicts", set())

    # Converted sounds are cached in the temp dir
    monkeypatch.setattr(util, "_tmp_dir", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    return cfg


@pytest.fixture
def logged_errors() -> list[logging.LogRecord]:
    """Errors logged during the test. Tests fail if any are left at the end, so
    tests expecting errors should clear the list after checking it."""
    handler = _ErrorCollector()
    logger.addHandler(handler)
    yield handler.records
    logger.removeHandler(handler)

    msgs = [r.getMessage() for r in handler.records]
    assert not msgs, f"Errors were logged: {msgs}"


@pytest.fixture
def dpg_ctx(gui_config, logged_errors, monkeypatch):
    """A dpg context with themes and icons, and a window to add widgets to."""
    dpg.create_context()
    dpg.create_viewport(width=1300, height=800)
    monkeypatch.setattr(dpg, "split_frame", lambda *args, **kwargs: None)
    # The main app installs its own exception hook
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    set_active_language("en")
    # Notifications keep the items they created between uses
    monkeypatch.setattr(global_notification_man, "_window_cache", [])
    monkeypatch.setattr(global_notification_man, "_active_notifications", {})
    monkeypatch.setattr(global_notification_man, "_handler_registry", None)
    style.init_themes()
    load_icons()
    frame_tasks.clear()
    # Cached for the app's lifetime, but each test has its own context
    graph_designer_node._node_theme.cache_clear()

    with dpg.window(tag="test_window") as window:
        pass

    dpg.push_container_stack(window)
    yield window

    # Destroying the context with a pushed container segfaults
    while dpg.top_container_stack() is not None:
        dpg.pop_container_stack()

    frame_tasks.clear()
    _teardown_dpg()


def _teardown_dpg() -> None:
    from yonder.gui.widgets import DpgItem
    from yonder.gui.widgets.hirc_player_widget import set_global_player

    set_global_player(None)

    # Widgets clean up after themselves on garbage collection, which must not
    # happen after the context is gone
    for window in dpg.get_windows():
        DpgItem.destroy_container(window)

    # Widgets only clean up while they are registered, so anything collected
    # later leaves the next context alone
    DpgItem._DpgItem__instance_store.clear()
    gc.collect()

    # Themes are cached by value, but belong to the context
    for attr in vars(style.themes).values():
        func = getattr(attr, "__func__", attr)
        if hasattr(func, "cache_clear"):
            func.cache_clear()

    dpg.destroy_context()


@pytest.fixture
def clipboard(monkeypatch) -> list[str]:
    """Replaces the system clipboard, the last entry is the current content."""
    content = [""]
    monkeypatch.setattr(pyperclip, "copy", lambda text: content.append(text))
    monkeypatch.setattr(pyperclip, "paste", lambda: content[-1])
    return content


class _SyncThread:
    """Runs a thread's target right away, so tests don't race against it."""

    def __init__(self, target=None, args=(), kwargs=None, daemon=None, **_):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self) -> None:
        if self._target:
            self._target(*self._args, **self._kwargs)

    def join(self, timeout: float = None) -> None:
        pass

    def is_alive(self) -> bool:
        return False


@pytest.fixture
def sync_threads(monkeypatch):
    """Run threads started by the main app synchronously."""
    from yonder.gui import yonder as app_module
    from yonder.gui.panels import hirc_player_panel

    monkeypatch.setattr(app_module, "Thread", _SyncThread)
    monkeypatch.setattr(hirc_player_panel, "Thread", _SyncThread)


@pytest.fixture
def demo_bank_path(tmp_path: Path) -> Path:
    """A saved soundbank with every node type, see helpers.build_demo_bank."""
    from yonder.types import Soundbank

    bnk = Soundbank.from_dict(tmp_path / "demo" / "soundbank.json", empty_bank_data())
    bnk.json_path.parent.mkdir(parents=True)
    build_demo_bank(bnk)
    bnk.save()

    # The fake vgmstream "converts" wems by copying them
    for source_id, _ in bnk.sound_sources():
        write_test_wem(bnk.bnk_dir / f"{source_id}.wem", duration=2.0)

    return bnk.json_path


@pytest.fixture
def app(dpg_ctx, pyo_server, sync_threads, clipboard, monkeypatch):
    """The main application, without any soundbank loaded."""
    from yonder.gui.yonder import BanksOfYonder

    handlers = list(logger.handlers)
    # The app forwards log messages to its notifications
    monkeypatch.setattr(logger, "handlers", handlers)

    with dpg.window(tag="main_window"):
        app = BanksOfYonder()

    # A user can't do anything before the first frames are rendered
    flush_frames()
    yield app

    # Players stay alive until exit and would keep the shared server busy
    if app._hirc_player:
        app._hirc_player.release_current_player()


class FileDialogs:
    """Answers native file dialogs in order. Tests fail on unexpected dialogs."""

    def __init__(self):
        self.answers: list = []
        self.calls: list[tuple[str, dict]] = []

    def answer(self, *answers) -> None:
        self.answers.extend(answers)

    def _respond(self, kind: str, **kwargs):
        self.calls.append((kind, kwargs))
        assert self.answers, f"Unexpected {kind} dialog: {kwargs}"
        ret = self.answers.pop(0)
        if isinstance(ret, Path):
            ret = str(ret)
        elif isinstance(ret, list):
            ret = [str(r) for r in ret]
        return ret


@pytest.fixture
def file_dialogs(monkeypatch) -> FileDialogs:
    import crossfiledialog

    dialogs = FileDialogs()
    for kind in ("open_file", "open_multiple", "save_file", "choose_folder"):

        def respond(*args, _kind=kind, **kwargs):
            return dialogs._respond(_kind, **kwargs)

        monkeypatch.setattr(crossfiledialog, kind, respond)

    yield dialogs
    assert not dialogs.answers, f"Unused file dialog answers: {dialogs.answers}"
