from __future__ import annotations
from typing import Any, Iterable
import sys
import os
import logging
import json
import time
from pathlib import Path
from threading import Thread
import subprocess
import pyperclip
import networkx as nx
import shutil
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode, Game
from yonder.types import (
    Action,
    ActorMixer,
    AuxiliaryBus,
    Bus,
    Event,
    Section,
    HIRCSection,
    DataNode,
)
from yonder.types.serialization import serialize
from yonder.hash import (
    load_lookup_table,
    unload_lookup_table,
    get_bank_lookup_table_path,
    get_active_lookup_table,
    add_lookup_name,
    calc_hash,
)
from yonder.util import logger, unpack_soundbank, repack_soundbank, get_temp_dir
from yonder.query import query_nodes
from yonder.game import set_game, guess_game, get_selected_game
from .config import Config, get_config
from .frame_tasks import call_in_frames
from .helpers import center_window, shorten_path
from .widgets import (
    DpgItem,
    loading_indicator,
    table_tree_node,
    add_lazy_table_tree_node,
    set_foldable_row_status,
    get_foldable_row_descriptor,
    is_row_visible,
    add_graph_widget,
    add_paragraphs,
)
from . import style
from .style import themes
from .icons import Icons, load_icons
from .localization import (
    set_active_language,
    get_active_language,
    translate_dpg_item,
    get_available_languages,
    µ,
)
from .dialogs.about_dialog import about_dialog
from .dialogs.licenses_dialog import licenses_dialog
from .dialogs.choice_dialog import simple_choice_dialog
from .dialogs.create_node_dialog import create_node_dialog
from .dialogs.file_dialog import (
    open_file_dialog,
    save_file_dialog,
)
from .dialogs.create_simple_sound_dialog import create_simple_sound_dialog
from .dialogs.batch_sound_builder import create_batch_sound_builder_dialog
from .dialogs.calc_hash_dialog import calc_hash_dialog
from .dialogs.graph_designer import graph_designer_dialog
from .dialogs.mass_transfer_dialog import mass_transfer_dialog
from .dialogs.new_soundbank_dialog import new_soundbank_dialog
from .dialogs.convert_wav_dialog import convert_wavs_dialog
from .dialogs.settings_dialog import settings_dialog
from .dialogs.create_boss_track_dialog import create_boss_track_dialog
from .dialogs.create_area_bgm_dialog import create_area_bgm_dialog
from .dialogs.replace_music_dialog import replace_music_dialog
from .dialogs.export_sounds_dialog import export_sounds_dialog
from .dialogs.paste_events_dialog import paste_events_dialog
from .dialogs.rename_bank_dialog import rename_bank_dialog
from .dialogs.compare_nodes_dialog import compare_nodes_dialog
from .dialogs.unmangle_soundbanks_dialog import unmangle_soundbanks_dialog
from .panels.hirc_player_panel import add_hirc_player_panel
from .panels.node_widgets import create_node_widgets
from .panels.section_widgets import create_section_widgets
from .widgets.splash import add_splash
from .widgets.kofi import add_kofi_button
from .widgets.hirc_player_widget import add_hirc_player, set_global_player
from .widgets.notifications import global_notification_man


class BanksOfYonder(DpgItem):
    def __init__(self, tag: str = None):
        super().__init__(tag)

        self.nodes_per_page = 500
        self.bnk: Soundbank = None
        self.event_map: dict[int, str] = {}
        self.globals_map: dict[int, str] = {}
        self._graph_widget: add_graph_widget = None
        self._hirc_player: add_hirc_player = None
        self._hirc_player_panel: add_hirc_player_panel = None
        self._selected_root: str = None
        # Guards the attributes panel against overlapping rebuilds, see
        # _on_node_selected
        self._attributes_epoch = 0
        self._selected_node: HIRCNode = None
        self._selected_section: Section = None
        self._backup: DataNode = None
        self._events_page = 0
        self._globals_page = 0

        self.config: Config = get_config()
        set_active_language(self.config.language)
        load_icons()

        self._setup_menu()
        self._setup_content()
        self._setup_context_menus()
        self._setup_splash()
        self._set_bnk_menus_enabled(False)

        # Doesn't seem to work when using the windows exit button?
        dpg.set_exit_callback(self._on_close)

        class LogHandler(logging.Handler):
            def emit(this, record: logging.LogRecord):
                this.format(record)
                global_notification_man.add_notification(record.message, record.levelno)

        sys.excepthook = self._handle_exception
        logger.addHandler(LogHandler())

        logger.info(f"Temporary files will be stored in {get_temp_dir()}")

    def _on_close(self) -> None:
        if self._hirc_player:
            player = self._hirc_player.player
            if player:
                player.close()

        if self.bnk:
            lookup_table = get_active_lookup_table()
            if lookup_table:
                lookup_table.prune(self.bnk.json_path.read_text("utf-8"))
                lookup_table.save()

    def _handle_exception(
        self, exc_type: type[Exception], exc_value: Exception, exc_traceback
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            dpg.stop_dearpygui()
            return

        logger.error(str(exc_value))
        raise exc_value

    def _change_language(self, lang: str) -> None:
        languages = get_available_languages()
        if lang not in languages:
            for key, val in languages.items():
                if val == lang:
                    lang = key
                    break
            else:
                raise ValueError(f"Unknown language {lang}")

        set_active_language(lang)
        for win in dpg.get_windows():
            translate_dpg_item(win)

        # Only save if changing the language didn't cause any issues
        self.config.language = lang
        self.config.save()

    # def _save_reference_dict(self) -> None:
    #     ret = save_file_dialog(
    #         title=µ("Generate i18n Template"),
    #         filetypes={µ("Localization Templates (.pot)"): "*.pot"},
    #     )
    #     if ret:
    #         save_language_dict(Path(ret))

    def _setup_menu(self) -> None:
        with dpg.menu_bar():
            with dpg.menu(
                label=µ("File", "menu"),
                tag=self._t("menu/file"),
            ):
                dpg.add_menu_item(
                    label=µ("Open...", "menu"),
                    shortcut="ctrl-o",
                    callback=self._open_soundbank_file,
                    tag=self._t("menu/open"),
                )
                dpg.add_menu(
                    label=µ("Recent files", "menu"),
                    tag=self._t("menu/recent_files"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Save", "menu"),
                    shortcut="ctrl-s",
                    callback=self._save_soundbank,
                    tag=self._t("menu/file_save"),
                )
                dpg.add_menu_item(
                    label=µ("Save As...", "menu"),
                    shortcut="ctrl-shift-s",
                    callback=self._save_soundbank_as,
                    tag=self._t("menu/file_save_as"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Repack", "menu"),
                    shortcut="f4",
                    callback=self._repack_soundbank,
                    tag=self._t("menu/file_repack"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Open Bank Dir...", "menu"),
                    callback=lambda s, a, u: os.startfile(str(self.bnk.bnk_dir)),
                    tag=self._t("menu/open_bank_dir"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("New Soundbank...", "menu"),
                    shortcut="ctrl-n",
                    callback=self._open_new_soundbank_dialog,
                    tag=self._t("menu/new_soundbank"),
                )

            dpg.add_separator()

            with dpg.menu(label=µ("Bank", "menu"), tag=self._t("menu/bank")):
                dpg.add_menu_item(
                    label=µ("Paste Clipboard"),
                    callback=self._bank_paste_clipboard,
                    tag=self._t("menu/paste_clipboard"),
                )
                dpg.add_menu_item(
                    label=µ("Rename"),
                    callback=self._open_bank_rename_dialog,
                    tag=self._t("menu/rename_bank"),
                )
                dpg.add_menu_item(
                    label=µ("Verify", "menu"),
                    callback=self._bank_verify,
                    tag=self._t("menu/verify"),
                )
                dpg.add_menu_item(
                    label=µ("Solve HIRC", "menu"),
                    callback=self._bank_solve_hirc,
                    tag=self._t("menu/solve_hirc"),
                )

                dpg.add_separator()

                with dpg.menu(
                    label=µ("Advanced", "menu"),
                    tag=self._t("menu/advanced"),
                ):
                    dpg.add_menu_item(
                        label=µ("Pin Orphans", "menu"),
                        callback=self.pin_lost_objects,
                        tag=self._t("menu/pin_orphans"),
                    )
                    dpg.add_menu_item(
                        label=µ("Clear Events", "menu"),
                        callback=self._bank_clear_events,
                        tag=self._t("menu/clear_events"),
                    )
                    dpg.add_menu_item(
                        label=µ("Delete unused wems", "menu"),
                        callback=self._bank_remove_unused_wems,
                        tag=self._t("menu/remove_unused_wems"),
                    )

            with dpg.menu(label=µ("Create", "menu"), tag=self._t("menu/create")):
                dpg.add_menu_item(
                    label=µ("Simple Sound", "menu"),
                    callback=self._open_simple_sound_dialog,
                    tag=self._t("menu/create_simple_sound"),
                )
                dpg.add_menu_item(
                    label=µ("Boss BGM", "menu"),
                    callback=self._open_boss_track_dialog,
                    tag=self._t("menu/create_boss_track"),
                )
                dpg.add_menu_item(
                    label=µ("Area BGM", "menu"),
                    callback=self._open_area_bgm_dialog,
                    tag=self._t("menu/create_area_bgm"),
                )
                dpg.add_menu_item(
                    label=µ("Ambience", "menu"),
                    # callback=self._open_ambience_dialog,
                    enabled=False,  # TODO
                    tag=self._t("menu/create_ambience"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Isolated Node", "menu"),
                    callback=self._open_create_node_dialog,
                    tag=self._t("menu/create_node"),
                )
                dpg.add_menu_item(
                    label=µ("Replace Music", "menu"),
                    callback=self._open_replace_music_dialog,
                    tag=self._t("menu/replace_music"),
                )
                dpg.add_menu_item(
                    label=µ("Graph Designer", "menu"),
                    callback=self._open_graph_designer_dialog,
                    tag=self._t("menu/graph_designer"),
                )
                dpg.add_menu_item(
                    label=µ("Batch Sound Builder", "menu"),
                    callback=self._open_batch_sound_builder_dialog,
                    tag=self._t("menu/batch_sound_builder"),
                )

            dpg.add_separator()

            with dpg.menu(label=µ("Tools", "menu")):
                dpg.add_menu_item(
                    label=µ("Calc Hash", "menu"),
                    callback=self._open_calc_hash_dialog,
                    tag=self._t("menu/calc_hash"),
                )
                dpg.add_menu_item(
                    label=µ("Mass Transfer", "menu"),
                    callback=self._open_mass_transfer_dialog,
                    tag=self._t("menu/mass_transfer"),
                )
                dpg.add_menu_item(
                    label=µ("Export Sounds", "menu"),
                    callback=self._open_export_sounds_dialog,
                    tag=self._t("menu/export_sounds"),
                )
                dpg.add_menu_item(
                    label=µ("Waves to Wems", "menu"),
                    callback=self._open_convert_wavs_dialog,
                    tag=self._t("menu/waves_to_wems"),
                )
                dpg.add_menu_item(
                    label=µ("Unmangle Banks", "menu"),
                    callback=self._open_unmangle_soundbanks_dialog,
                    tag=self._t("menu/unmangle_soundbanks"),
                )

            dpg.add_separator()
            with dpg.menu(label=µ("Yonder", "menu")):
                dpg.add_menu_item(
                    label=µ("Settings", "menu"),
                    callback=self._open_settings_dialog,
                    tag=self._t("menu/settings"),
                )

                dpg.add_separator()

                with dpg.menu(label=µ("Presets", "menu")):
                    dpg.add_radio_button(
                        [g.name for g in Game],
                        default_value=Game.EldenRing.name,
                        callback=lambda s, a, u: set_game(Game[a]),
                        tag=self._t("menu/selected_game"),
                    )

                with dpg.menu(
                    label=µ("Language", "menu"),
                    tag=self._t("menu/language"),
                ):
                    dpg.add_radio_button(
                        list(get_available_languages().values()),
                        default_value=get_active_language(True),
                        callback=lambda s, a, u: self._change_language(a),
                    )

                with dpg.menu(label=µ("Debug", "menu")):
                    dpg.add_menu_item(
                        label=µ("Open Temp Dir", "menu"),
                        callback=lambda s, a, u: os.startfile(str(get_temp_dir())),
                        tag=self._t("menu/open_temp"),
                    )
                    dpg.add_menu_item(
                        label=(µ("Force Refresh", "menu")),
                        callback=self.regenerate,
                        tag=self._t("menu/force_refresh"),
                    )
                    dpg.add_menu_item(
                        label=(µ("Save Unsolved Bnk", "menu")),
                        callback=self._save_soundbank_unsolved,
                        tag=self._t("menu/save_unsolved"),
                    )

                    with dpg.menu(label=µ("dearpygui", "menu")):
                        dpg.add_menu_item(
                            label=µ("About", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_About),
                        )
                        dpg.add_menu_item(
                            label=µ("Metrics", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Metrics),
                        )
                        dpg.add_menu_item(
                            label=µ("Documentation", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Doc),
                        )
                        dpg.add_menu_item(
                            label=µ("Debug", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Debug),
                        )
                        dpg.add_menu_item(
                            label=µ("Style Editor", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Style),
                        )
                        dpg.add_menu_item(
                            label=µ("Font Manager", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Font),
                        )
                        dpg.add_menu_item(
                            label=µ("Item Registry", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_ItemRegistry),
                        )
                        dpg.add_menu_item(
                            label=µ("Stack Tool", "menu"),
                            callback=lambda: dpg.show_tool(dpg.mvTool_Stack),
                        )

                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Licenses", "menu"),
                    callback=self._open_licenses_dialog,
                    tag=self._t("menu/licenses"),
                )
                dpg.add_menu_item(
                    label=µ("About", "menu"),
                    callback=self._open_about_dialog,
                    tag=self._t("menu/about"),
                )

        with dpg.handler_registry(tag=self._t("shortcut_handler")):
            dpg.add_key_press_handler(dpg.mvKey_None, callback=self._on_key_press)

        self._regenerate_recent_files_menu()

    def _set_bnk_menus_enabled(self, enabled: bool) -> None:
        for subtag in [
            "menu/file_save",
            "menu/file_save_as",
            "menu/file_repack",
            "menu/open_bank_dir",
            "menu/bank",
            "menu/create",
        ]:
            if enabled:
                dpg.enable_item(self._t(subtag))
            else:
                dpg.disable_item(self._t(subtag))

    def _setup_content(self) -> None:
        with dpg.group(horizontal=True):
            with dpg.child_window(
                horizontal_scrollbar=False,
                width=300,
                resizable_x=True,
                autosize_y=True,
                border=False,
                tag=self._t("events_window"),
            ):
                with dpg.child_window(border=True, resizable_y=True, height=500):
                    with dpg.tab_bar(tag=self._t("bank_tabs")):
                        with dpg.tab(label=µ("Events"), tag=self._t("tab_events")):
                            self._build_tab_events()

                        with dpg.tab(label=µ("Globals"), tag=self._t("tab_globals")):
                            self._build_tab_globals()

                        with dpg.tab(label=µ("Sections"), tag=self._t("tab_sections")):
                            self._build_tab_sections()

                with dpg.child_window(autosize_y=True, border=True):
                    dpg.add_text("Pinned Nodes", tag=self._t("pinned_nodes"))
                    dpg.add_separator()
                    with dpg.table(
                        no_host_extendX=True,
                        header_row=False,
                        resizable=True,
                        policy=dpg.mvTable_SizingFixedFit,
                        scrollY=True,
                        tag=self._t("pinned_objects_table"),
                    ) as self.pinned_objects_table:
                        dpg.add_table_column(
                            label=µ("Pinned Nodes"),
                            width_stretch=True,
                            tag=self._t("pinned_nodes_col_nodes"),
                        )

            with dpg.child_window(
                width=600,
                autosize_y=True,
                resizable_x=True,
                border=False,
            ):
                dpg.add_child_window(
                    autosize_x=True,
                    height=-40,
                    border=True,
                    tag=self._t("attributes"),
                )
                dpg.add_spacer(height=1)
                self._hirc_player = add_hirc_player(tag=self._t("hirc_player"))
                set_global_player(self._hirc_player)

            with dpg.child_window(
                width=400,
                autosize_x=True,
                autosize_y=True,
                border=False,
            ):
                with dpg.tab_bar(tag=self._t("info_tabs")):
                    with dpg.tab(label=µ("Tree"), tag=self._t("graph_tab")):
                        self._graph_widget = add_graph_widget(
                            self.bnk,
                            None,
                            lambda s, a, u: self.jump_to_node(a),
                            width=-1,
                            height=-1,
                        )

                    with dpg.tab(label=µ("Player"), tag=self._t("player_tab")):
                        self._hirc_player_panel = add_hirc_player_panel(
                            self._hirc_player,
                            self.jump_to_node,
                            on_player_settings_changed=lambda: self._prepare_playback(
                                self._selected_node
                            ),
                            tag=self._t("hirc_player_panel"),
                        )

                    with dpg.tab(label=µ("Json"), tag=self._t("json_tab")):
                        self._build_tab_json()

    def _build_tab_events(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                hint=µ("Search on enter"),
                width=-30,
                on_enter=True,
                callback=self._regenerate_events_list,
                tag=self._t("events_filter"),
            )
            dpg.add_button(
                label="?",
                small=True,
            )
            with dpg.tooltip(dpg.last_item()):
                add_paragraphs(
                    # See https://lucene.apache.org/core/2_9_4/queryparsersyntax.html
                    µ(
                        """\
                        Supports Lucene-style search queries (<field>=<value>). 

                        - Use '*' value to search for nodes that have the field
                        - Or '+' for fields where the value is not 0/False/empty
                        - Field names are searched anywhere in a node unless quoted
                        - Use [X..Y] to specify a value range
                        - Precede your value with tilde ~ to do a fuzzy search
                        - Terms may be combined using grouping, OR, NOT.
                        - Terms separated by a space are assumed to be AND

                        You may run queries over the following fields:
                        - id (same as hash), type, name
                        - any field name
                        - any field path separated by slashes /
                        - has=[children / states / rtpcs]

                        Examples:
                        - id=*588 OR type=RandomSequenceContainer
                        - source_id=123456789
                        - NOT "node_base_params/parent_id"=[100000..200000]
                        - name=~Play_s*""",
                        "tips",
                    ),
                    color=style.light_blue,
                )

        with dpg.group(horizontal=True, horizontal_spacing=0):
            dpg.add_image_button(
                Icons.previous,
                callback=self._prev_events_page,
            )
            dpg.add_spacer(width=4)
            dpg.add_image_button(
                Icons.next,
                callback=self._next_events_page,
            )
            dpg.add_spacer(width=10)
            dpg.add_text("No soundbank loaded", tag=self._t("events_count"))
            dpg.add_spacer(width=10)
            with dpg.group():
                dpg.add_spacer(height=1)
                dpg.add_loading_indicator(
                    radius=0.8,
                    style=1,
                    color=style.light_blue,
                    show=False,
                    tag=self._t("events_filter_loading"),
                )

        dpg.add_spacer(height=3)

        with dpg.child_window(autosize_x=True, autosize_y=True, border=False):
            with dpg.table(
                no_host_extendX=True,
                resizable=True,
                borders_innerV=True,
                policy=dpg.mvTable_SizingFixedFit,
                header_row=False,
                tag=self._t("events_table"),
            ):
                dpg.add_table_column(
                    label=µ("Node"),
                    width_stretch=True,
                    tag=self._t("events_col_nodes"),
                )

    def _build_tab_globals(self) -> None:
        dpg.add_input_text(
            hint="Search on enter",
            width=-1,
            on_enter=True,
            callback=self._regenerate_globals_list,
            tag=self._t("globals_filter"),
        )

        with dpg.group(horizontal=True, horizontal_spacing=0):
            dpg.add_button(
                arrow=True,
                direction=dpg.mvDir_Left,
                callback=self._prev_globals_page,
            )
            dpg.add_spacer(width=4)
            dpg.add_button(
                arrow=True,
                direction=dpg.mvDir_Right,
                callback=self._next_globals_page,
            )
            dpg.add_spacer(width=10)
            dpg.add_text("No soundbank loaded", tag=self._t("globals_count"))
            dpg.add_spacer(width=10)
            with dpg.group():
                dpg.add_spacer(height=1)
                dpg.add_loading_indicator(
                    radius=0.8,
                    style=1,
                    color=style.light_blue,
                    show=False,
                    tag=self._t("gloabls_filter_loading"),
                )

        dpg.add_spacer(height=3)

        with dpg.child_window(autosize_x=True, autosize_y=True, border=False):
            with dpg.table(
                no_host_extendX=True,
                resizable=True,
                borders_innerV=True,
                policy=dpg.mvTable_SizingFixedFit,
                header_row=False,
                tag=self._t("globals_table"),
            ):
                dpg.add_table_column(
                    label=µ("Node"),
                    width_stretch=True,
                    tag=self._t("globals_col_nodes"),
                )

    def _build_tab_sections(self) -> None:
        with dpg.table(
            no_host_extendX=True,
            resizable=True,
            borders_innerV=True,
            policy=dpg.mvTable_SizingFixedFit,
            header_row=False,
            tag=self._t("sections_table"),
        ):
            dpg.add_table_column(
                label=µ("Section"),
                width_stretch=True,
                tag=self._t("sections_col_nodes"),
            )

    def _build_tab_json(self) -> None:
        dpg.add_input_text(
            multiline=True,
            width=-1,
            height=-30,
            callback=lambda s, a, u: self._set_json_highlight(True),
            tag=self._t("json"),
        )
        with dpg.group(horizontal=True):
            dpg.add_button(
                label=µ("Apply", "button"),
                callback=self.apply_json,
                tag=self._t("json_apply"),
            )
            dpg.add_button(
                label=µ("Reload Json", "button"),
                callback=self.update_json_panel,
                tag=self._t("json_reload"),
            )
            dpg.add_button(
                label=µ("Reset Node", "button"),
                callback=self.reset_from_json,
                tag=self._t("json_reset"),
            )

    def _setup_context_menus(self) -> None:
        with dpg.window(
            popup=True,
            show=False,
            min_size=(50, 20),
            no_saved_settings=True,
            tag=self._t("context_menu"),
        ):
            dpg.add_menu_item(
                label=µ("Pin", "menu"),
                callback=lambda s, a, u: self.add_pinned_objects(self._selected_node),
                tag=self._t("context/pin"),
            )
            with dpg.menu(label=µ("Compare", "compare")):
                dpg.add_menu_item(
                    label=µ("As left side"),
                    callback=self.set_comparison_left,
                    tag=self._t("context/compare_left"),
                )
                dpg.add_menu_item(
                    label=µ("As right side"),
                    callback=self.set_comparison_right,
                    tag=self._t("context/compare_right"),
                )

            dpg.add_menu_item(
                label=µ("Edit Graph", "menu"),
                callback=self.node_open_in_designer,
                tag=self._t("context/designer"),
            )

            dpg.add_separator()

            with dpg.menu(label=µ("Copy", "menu"), tag=self._t("context/copy")):
                dpg.add_menu_item(
                    label=µ("Node", "menu"),
                    callback=self.node_copy,
                    tag=self._t("context/copy_node"),
                )
                dpg.add_menu_item(
                    label=µ("Hierarchy", "menu"),
                    callback=self.node_copy_hierarchy,
                    tag=self._t("context/copy_hierarchy"),
                )

            with dpg.menu(label=µ("Attach", "menu"), tag=self._t("context/attach")):
                dpg.add_menu_item(
                    label=µ("Paste", "menu"),
                    callback=self.node_paste,
                    tag=self._t("context/paste_node"),
                )
                dpg.add_menu_item(
                    label=µ("Move", "menu"),
                    callback=self.node_move,
                    tag=self._t("context/paste_move"),
                )
                dpg.add_separator()
                dpg.add_menu_item(
                    label=µ("Create new", "menu"),
                    callback=self.node_new_object,
                    tag=self._t("context/paste_new"),
                )

            dpg.add_separator()
            with dpg.menu(label=µ("Delete", "menu"), tag=self._t("context/delete")):
                dpg.add_menu_item(
                    label=µ("Node", "menu"),
                    callback=self.node_delete,
                    tag=self._t("context/delete_node"),
                )
                dpg.add_menu_item(
                    label=µ("Tree", "menu"),
                    callback=self.node_delete_tree,
                    tag=self._t("context/delete_node_tree"),
                )

        with dpg.item_handler_registry(tag=self._t("pin_registry")):
            dpg.add_item_clicked_handler(
                button=dpg.mvMouseButton_Left, callback=self.on_pin_selected
            )
            dpg.add_item_clicked_handler(
                button=dpg.mvMouseButton_Right, callback=self.open_pin_menu
            )

    def _setup_splash(self) -> None:
        add_splash(tag=self._t("splash"))
        call_in_frames(lambda: center_window(self._t("splash")), 1)

        with dpg.window(
            pos=(dpg.get_viewport_width() - 65, -10),
            no_saved_settings=True,
            on_close=lambda: dpg.delete_item(kofi),
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            no_resize=True,
            no_background=True,
            no_title_bar=True,
            min_size=(30, 30),
            tag=self._t("kofi"),
        ) as kofi:
            add_kofi_button()

    def _on_key_press(self, sender, key: int) -> None:
        if dpg.is_key_down(dpg.mvKey_ModShift) and dpg.is_key_down(dpg.mvKey_ModCtrl):
            if key == dpg.mvKey_S:
                self._save_soundbank_as()

        elif dpg.is_key_down(dpg.mvKey_ModCtrl):
            if key == dpg.mvKey_O:
                self._open_soundbank_file()
            elif key == dpg.mvKey_S:
                self._save_soundbank()
            elif key == dpg.mvKey_N:
                self._open_new_soundbank_dialog()
            elif key == dpg.mvKey_F:
                # Focus the search bar
                tab = dpg.get_item_alias(dpg.get_value(self._t("bank_tabs")))
                if tab == self._t("tab_globals"):
                    dpg.focus_item(self._t("globals_filter"))
                else:
                    dpg.set_value(self._t("bank_tabs"), self._t("tab_events"))
                    dpg.focus_item(self._t("events_filter"))

            # elif key == dpg.mvKey_Q:
            #     self._exit_app()
            # elif key == dpg.mvKey_Z:
            #     self.undo()
            # elif key == dpg.mvKey_Y:
            #     self.redo()
            # elif key == dpg.mvKey_F:
            #     self.open_search_dialog()

        elif dpg.is_key_down(dpg.mvKey_ModShift):
            pass

        elif dpg.is_key_down(dpg.mvKey_ModSuper):
            pass

        else:
            if key == dpg.mvKey_F4:
                self._repack_soundbank()
            elif key == dpg.mvKey_Spacebar:
                self._hirc_player.toggle_play_pause()

    def _regenerate_recent_files_menu(self) -> None:
        dpg.delete_item(self._t("menu/recent_files"), slot=1, children_only=True)
        # dpg.split_frame()

        removed = []
        added = 0
        idx = 0

        while added < 10:
            if idx < len(self.config.recent_files):
                path = Path(self.config.recent_files[idx])

                if path.is_file():
                    short = shorten_path(path, maxlen=70)

                    dpg.add_menu_item(
                        label=str(short),
                        parent=self._t("menu/recent_files"),
                        callback=lambda s, a, u: self._load_soundbank_confirm(u),
                        user_data=path,
                    )
                    added += 1
                else:
                    removed.append(idx)
            else:
                # We need to add menu item stubs, otherwise the additional items will
                # mess up the dearpygui layout
                dpg.add_menu_item(
                    parent=self._t("menu/recent_files"),
                    show=False,
                )
                added += 1

            idx += 1

        for idx in reversed(removed):
            del self.config.recent_files[idx]

    def get_pinned_objects(self) -> list[int]:
        ret = []

        for row in dpg.get_item_children(self._t("pinned_objects_table"), slot=1):
            ret.append(dpg.get_item_user_data(row))

        return ret

    def regenerate_pinned_object(self) -> None:
        deleted = []
        for row in dpg.get_item_children(self._t("pinned_objects_table"), slot=1):
            nid: int = dpg.get_item_user_data(row)
            if nid not in self.bnk:
                deleted.append(row)

        for row in deleted:
            dpg.delete_item(row)

    def add_pinned_objects(self, nodes: HIRCNode | int | list[HIRCNode | int]) -> None:
        if not isinstance(nodes, Iterable):
            nodes = [nodes]

        for node in nodes:
            if node is None:
                continue

            if not isinstance(node, HIRCNode):
                node = self.bnk[node]

            if dpg.does_item_exist(self._t(f"pin_{node.id}")):
                # Already pinned
                continue

            def on_select(sender: str):
                # No selection
                dpg.set_value(sender, False)

            with dpg.table_row(
                # For some reason self.pinned_objects_table doesn't work?
                parent=self._t("pinned_objects_table"),
                tag=self._t(f"pin_{node.id}"),
                user_data=node.id,
            ):
                dpg.add_selectable(
                    label=str(node),
                    span_columns=True,
                    callback=on_select,
                    user_data=node.id,
                )
                dpg.bind_item_handler_registry(dpg.last_item(), self._t("pin_registry"))

    def remove_pinned_object(self, node: int | HIRCNode) -> None:
        if isinstance(node, HIRCNode):
            node = node.id

        for row in dpg.get_item_children(self._t("pinned_objects_table"), slot=1):
            if dpg.get_item_user_data(row) == node:
                dpg.delete_item(row)
                break

    def remove_all_pinned_objects(self) -> None:
        dpg.delete_item(self._t("pinned_objects_table"), children_only=True, slot=1)

    def pin_lost_objects(self) -> None:
        orphans = self.bnk.find_orphans()
        logger.info(µ("Found {num} orphaned nodes").format(num=len(orphans)))
        for node in orphans:
            self.add_pinned_objects(node)

    def on_pin_selected(self, sender: str, app_data: str, user_data: Any) -> None:
        _, selectable = app_data
        node_id = dpg.get_item_user_data(selectable)
        node = self.bnk.get(node_id)
        if not node:
            logger.error(µ("Node {node} no longer exists", "log").format(node=node_id))
            return

        # Select, but don't jump
        self.select_node(node)

    def open_pin_menu(self, sender: str, app_data: str, user_data: Any) -> None:
        _, selectable = app_data
        node_id = dpg.get_item_user_data(selectable)

        # Pin context menu
        with dpg.window(
            popup=True,
            min_size=(100, 20),
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_saved_settings=True,
            autosize=True,
            on_close=lambda: dpg.delete_item(popup),
        ) as popup:
            dpg.add_selectable(
                label=µ("Jump To"),
                callback=lambda s, a, u: self.jump_to_node(u),
                user_data=node_id,
                tag=self._t("pin/jump_to"),
            )

            dpg.add_separator()

            dpg.add_selectable(
                label=µ("Unpin"),
                callback=lambda s, a, u: self.remove_pinned_object(u),
                user_data=node_id,
                tag=self._t("pin/unpin"),
            )
            dpg.add_selectable(
                label=µ("Unpin All"),
                callback=self.remove_all_pinned_objects,
                tag=self._t("pin/unpin_all"),
            )

            dpg.add_separator()

            with dpg.menu(label=µ("Compare", "compare")):
                dpg.add_menu_item(
                    label=µ("As left side"),
                    callback=self.set_comparison_left,
                    tag=self._t("pin/compare_left"),
                )
                dpg.add_menu_item(
                    label=µ("As right side"),
                    callback=self.set_comparison_right,
                    tag=self._t("pin/compare_right"),
                )

            with dpg.menu(label=µ("Copy", "menu"), tag=self._t("pin/copy")):
                dpg.add_menu_item(
                    label=µ("Node", "menu"),
                    callback=self.node_copy,
                    tag=self._t("pin/copy_node"),
                )
                dpg.add_menu_item(
                    label=µ("Hierarchy", "menu"),
                    callback=self.node_copy_hierarchy,
                    tag=self._t("pin/copy_hierarchy"),
                )

            with dpg.menu(label=µ("Delete", "menu"), tag=self._t("pin/delete")):
                dpg.add_menu_item(
                    label=µ("Node", "menu"),
                    callback=self.node_delete,
                    tag=self._t("pin/delete_node"),
                )
                dpg.add_menu_item(
                    label=µ("Tree", "menu"),
                    callback=self.node_delete_tree,
                    tag=self._t("pin/delete_node_tree"),
                )

        dpg.set_item_pos(popup, dpg.get_mouse_pos(local=False))

    def _set_component_highlight(self, widget: str, highlight: bool) -> None:
        if highlight:
            dpg.bind_item_theme(widget, themes.item_highlight)
        else:
            dpg.bind_item_theme(widget, themes.item_default)

    def _save_bank_lookup_table(self) -> None:
        if not self.bnk:
            return

        hash_table = get_active_lookup_table()
        if hash_table:
            # Reduce to the hashes that are actually used
            if self.config.prune_hash_tables:
                hash_table.prune(self.bnk.json_path.read_text("utf-8"))

            hash_table.save()

    def _save_soundbank(self) -> None:
        if not self.bnk:
            return

        with loading_indicator(µ("Saving soundbank...", "loading")):
            logger.info(
                µ("Saving soundbank to {path}", "log").format(path=self.bnk.json_path)
            )
            self.bnk.save()
            self._save_bank_lookup_table()

    def _save_soundbank_as(self) -> bool:
        if not self.bnk:
            return False

        path = save_file_dialog(
            title=µ("Save Soundbank"),
            default_dir=str(self.bnk.bnk_dir),
            filetypes={µ("JSON (.json)", "filetypes"): "*.json"},
            default_file="soundbank.json",
        )
        if path:
            path = Path(path)
            with loading_indicator(µ("Saving soundbank...", "loading")):
                logger.info(µ("Saving soundbank to {path}", "log").format(path=path))
                self.bnk.save(path)

                # Move the hash dict to the new location
                dst = get_bank_lookup_table_path(self.bnk)
                table = get_active_lookup_table()

                if table.file != dst:
                    if dst.is_file():
                        logger.warning(
                            "A lookup table already exists in the new bank location, original table was not moved"
                        )
                    elif table.file and table.file.is_file():
                        shutil.move(table.file, dst)
                        table.file = dst
                        logger.info(f"Moved lookup table to {dst}")
                    else:
                        # Nothing recorded yet, so there is no file to move
                        table.file = dst

                self._save_bank_lookup_table()

                logger.info(µ("Don't forget to repack!", "log"))
                return True

        return False

    def _save_soundbank_unsolved(self) -> None:
        if not self.bnk:
            return

        with loading_indicator(µ("Saving soundbank...", "loading")):
            logger.warning(µ("Saving soundbank without solving!", "log"))
            self.bnk.save(solve=False)

    def _repack_soundbank(self) -> None:
        if not self.bnk:
            return

        with loading_indicator(µ("Repacking...", "loading")):
            try:
                logger.info(µ("Repacking soundbank", "log"))
                bnk2json = self.config.locate_bnk2json()
                repack_soundbank(bnk2json, self.bnk.bnk_dir)
                logger.info(µ("Done!", "log"))
            except subprocess.CalledProcessError as e:
                error_msg = f"(E{e.returncode})\n{e.output}"
                logger.error(µ("Repack failed: {error}", "log").format(error=error_msg))

    def _open_soundbank_file(self) -> None:
        default = None

        if self.bnk:
            default = str(self.bnk.bnk_dir.parent)
        elif self.config.recent_files:
            recent = Path(self.config.recent_files[0])
            if recent.is_file():
                default = str(recent.parent.parent)
            else:
                default = str(recent.parent)

        path = open_file_dialog(
            title=µ("Open"),
            default_dir=default,
            filetypes={
                µ("Supported files", "filetypes"): ["*.bnk", "*.json"],
                µ("JSON (.json)", "filetypes"): "*.json",
                µ("Soundbanks (.bnk)", "filetypes"): "*.bnk",
            },
        )

        if path:
            self._load_soundbank_check_unpacked(Path(path))

    def _load_soundbank_confirm(self, path: Path) -> None:
        def on_choice(sender: str, choice: int, path: Path) -> None:
            if choice == 0:
                self._save_soundbank()
                self._load_soundbank_check_unpacked(path)
            elif choice == 1:
                if self._save_soundbank_as():
                    self._load_soundbank_check_unpacked(path)
            elif choice == 2:
                self._load_soundbank_check_unpacked(path)

        if self.bnk:
            # A soundbank is loaded, save before exiting?
            simple_choice_dialog(
                µ("Save soundbank first?"),
                [
                    µ("Save"),
                    µ("Save as"),
                    "|",
                    µ("Just do it"),
                ],
                on_choice,
                title=µ("Continue?"),
                user_data=path,
            )
            return
        else:
            self._load_soundbank_check_unpacked(path)

    def _load_soundbank_check_unpacked(self, path: Path) -> None:
        if path.name.endswith(".bnk"):
            unpacked_json = path.parent / path.stem / "soundbank.json"

            def on_unpack_choice(sender: str, choice: int, bnk_path: Path):
                if choice == 0:
                    target = bnk_path.parent / bnk_path.stem / "soundbank.json"
                else:
                    target = bnk_path

                self._load_soundbank(target)

            if unpacked_json.is_file():
                # Soundbank was already unpacked, ask if we should open the json instead
                simple_choice_dialog(
                    µ(
                        "Soundbank {soundbank} was already unpacked. Open the json instead?"
                    ).format(soundbank=path.stem),
                    [µ("Open json"), µ("Unpack again")],
                    on_unpack_choice,
                    user_data=path,
                    title=µ("Bnk or json?"),
                )
                return

        self._load_soundbank(path)

    def _load_soundbank(self, path: Path) -> None:
        self._selected_root = None
        self._selected_node = None
        self._selected_section = None

        if dpg.does_item_exist(self._t("splash")):
            dpg.delete_item(self._t("splash"))

        if dpg.does_item_exist(self._t("kofi")):
            dpg.delete_item(self._t("kofi"))

        if path.is_dir():
            path = path / "soundbank.json"

        if not path.is_file():
            logger.error(µ("File not found: {name}", "log").format(name=path))
            self.config.remove_recent_file(path)
            self.config.save()

            self._regenerate_recent_files_menu()
            return

        if path.name.endswith(".bnk"):
            logger.info(µ("Unpacking soundbank {name}", "log").format(name=path))
            with loading_indicator(µ("Unpacking...", "loading")):
                bnk2json = self.config.locate_bnk2json()
                unpack_soundbank(bnk2json, path)

        logger.info(µ("Loading soundbank {name}", "log").format(name=path))
        with loading_indicator(µ("Loading soundbank...", "loading")):
            self.remove_all_pinned_objects()
            self._graph_widget.clear()
            dpg.set_value(self._t("events_filter"), "")
            dpg.set_value(self._t("globals_filter"), "")

            if self.bnk:
                table = get_active_lookup_table()
                if table:
                    table.prune(self.bnk.json_path.read_text("utf-8"))
                    table.save()

                unload_lookup_table(get_bank_lookup_table_path(self.bnk))

            now = time.time()
            self.bnk = Soundbank.load(path)
            diff = time.time() - now

            logger.info(
                µ(
                    "Loaded soundbank {name} with {num_nodes} nodes ({time:.3f}s)"
                ).format(name=self.bnk.name, num_nodes=len(self.bnk), time=diff)
            )

            load_lookup_table(get_bank_lookup_table_path(self.bnk), True)

            guessed_game = guess_game(self.bnk.bnk_dir)
            if guessed_game is not None:
                logger.info(f"Guessed game: {guessed_game.name}")
                set_game(guessed_game)
                dpg.set_value(self._t("menu/selected_game"), guessed_game.name)
            else:

                def on_game_choice(sender: str, choice: int, user_data: Any) -> None:
                    set_game(list(Game)[choice])

                simple_choice_dialog(
                    µ("Choose presets for {bnk}").format(bnk=self.bnk.name),
                    [g.name for g in Game],
                    on_game_choice,
                )

            self._update_window_title()
            self.config.add_recent_file(path)
            self.config.save()
            self._regenerate_recent_files_menu()

            self.regenerate()
            self._set_bnk_menus_enabled(True)

    def _update_window_title(self) -> None:
        # NOTE: don't translate to avoid bakemoji on some windows configurations
        if self.bnk:
            dpg.set_viewport_title(f"Banks of Yonder - {self.bnk.name}")
        else:
            dpg.set_viewport_title("Banks of Yonder")

    def _create_root_entry(self, node: HIRCNode, table: str) -> str:
        bnk = self.bnk

        def register_context_menu(tag: str, node: HIRCNode) -> None:
            registry = self._t(f"ctx_handler_{node.id}")

            if not dpg.does_item_exist(registry):
                dpg.add_item_handler_registry(tag=registry)

            dpg.add_item_clicked_handler(
                dpg.mvMouseButton_Right,
                callback=self._open_context_menu,
                user_data=(tag, node),
                parent=registry,
            )
            dpg.bind_item_handler_registry(tag, registry)

        def lazy_load_event_structure(
            sender: str, anchor: str, entrypoint: HIRCNode
        ) -> None:
            filt: str = dpg.get_value(self._t("events_filter")).strip()
            valid_nodes = set()

            if filt:
                valid_nodes.add(entrypoint.id)
                g = bnk.get_subtree(entrypoint)
                selected = query_nodes([bnk[n] for n in g], filt)
                # TODO some globals like AMX might have MANY children
                for n in selected:
                    valid_nodes.add(n.id)
                    valid_nodes.update(nx.ancestors(g, n.id))
                    valid_nodes.update(nx.descendants(g, n.id))

            def delve(node: HIRCNode) -> None:
                references = []
                seen = set()

                if hasattr(node, "children"):
                    references = node.children.items
                elif isinstance(node, Event):
                    references = node.actions
                elif isinstance(node, Action):
                    references = [node.external_id]
                elif isinstance(node, ActorMixer):
                    references = [node.node_base_params.override_bus_id]

                for ref_id in references:
                    if ref_id in seen:
                        continue

                    if valid_nodes and ref_id not in valid_nodes:
                        continue

                    sub_tag = self._t(f"node_{ref_id}")
                    while dpg.does_item_exist(sub_tag):
                        sub_tag += "_1"

                    seen.add(ref_id)
                    child = bnk.get(ref_id)
                    if child:
                        with table_tree_node(
                            str(child),
                            on_click_callback=self._on_node_selected,
                            table=table,
                            tag=sub_tag,
                            before=anchor,
                            user_data=child,
                        ) as row:
                            register_context_menu(row.selectable, child)
                            delve(child)
                    else:
                        # reference placeholder?
                        pass

            delve(entrypoint)

        root_row = add_lazy_table_tree_node(
            str(node),
            lazy_load_event_structure,
            on_click_callback=self._on_node_selected,
            table=table,
            tag=self._t(f"node_{node.id}"),
            user_data=node,
        )
        register_context_menu(root_row.selectable, node)

        return root_row.row

    def is_node_row_visible(self, node: int | HIRCNode) -> bool:
        if isinstance(node, HIRCNode):
            node = node.id

        tag = self._t(f"node_{node}")
        if not dpg.does_item_exist(tag):
            return False

        try:
            if is_row_visible(self._t("events_table"), tag):
                return True
        except ValueError:
            # not in list
            pass

        try:
            if is_row_visible(self._t("globals_table"), tag):
                return True
        except ValueError:
            pass

        return False

    def _next_events_page(self) -> None:
        if not self.bnk:
            return

        self._events_page += 1
        self._regenerate_events_list()

    def _prev_events_page(self) -> None:
        if not self.bnk:
            return

        self._events_page -= 1
        self._regenerate_events_list()

    def _next_globals_page(self) -> None:
        if not self.bnk:
            return

        self._globals_page += 1
        self._regenerate_globals_list()

    def _prev_globals_page(self) -> None:
        if not self.bnk:
            return

        self._globals_page -= 1
        self._regenerate_globals_list()

    def regenerate(self) -> None:
        self._clear_attributes_panel()
        self.update_json_panel()

        if not self.bnk:
            return

        self._regenerate_events_list()
        self._regenerate_globals_list()
        self._regenerate_sections_list()
        self.regenerate_pinned_object()

        dpg.split_frame()

        if self._selected_node:
            self.jump_to_node(self._selected_node)
        elif self._selected_section:
            self.select_section(self._selected_section)

    def _regenerate_events_list(self) -> None:
        dpg.delete_item(self._t("events_table"), children_only=True, slot=1)
        self.event_map.clear()

        all_events: list[Event] = list(self.bnk.query(node_type=Event))

        filt: str = dpg.get_value(self._t("events_filter")).strip()
        if filt:
            dpg.set_value(self._t("events_count"), "...")
            dpg.show_item(self._t("events_filter_loading"))

            # Find the events associated with visible nodes
            g = self.bnk.tree
            selected = self.bnk.query(filt)
            events = set()

            for node in selected:
                if isinstance(node, Event):
                    events.add(node)
                else:
                    for pid in nx.ancestors(g, node.id):
                        parent = self.bnk.get(pid)
                        if isinstance(parent, Event):
                            events.add(parent)
            events = list(events)
        else:
            events = all_events

        def evt_sort_key(evt: Event) -> str:
            name = evt.name
            if not name:
                return f"zzz{evt.id}"

            if name.startswith("Play"):
                return f"00_{name}"
            elif name.startswith("Stop"):
                return f"01_{name}"
            return f"99_{name}"

        events.sort(key=evt_sort_key)
        max_page = len(events) // self.nodes_per_page
        self._events_page = max(0, min(self._events_page, max_page))
        skip = self._events_page * self.nodes_per_page

        for node in events[skip:]:
            node_tag = self._create_root_entry(node, self._t("events_table"))
            self.event_map[node.id] = node_tag
            if len(self.event_map) >= self.nodes_per_page:
                break

        last = min(len(events), skip + self.nodes_per_page)
        dpg.set_value(
            self._t("events_count"),
            µ("Events {first}-{last} ({total} total)").format(
                first=skip, last=last, total=len(events)
            ),
        )
        dpg.hide_item(self._t("events_filter_loading"))

    def _regenerate_globals_list(self) -> None:
        dpg.delete_item(self._t("globals_table"), children_only=True, slot=1)
        self.globals_map.clear()

        global_nodes = [
            n
            for n in self.bnk
            if (
                getattr(n, "parent", None) is None
                and not isinstance(n, (Event, Action))
            )
            or isinstance(n, ActorMixer)
        ]

        type_map: dict[str, list[HIRCNode]] = {}
        for node in global_nodes:
            type_map.setdefault(node.type_name, []).append(node)

        filt: str = dpg.get_value(self._t("globals_filter"))
        if filt:
            dpg.set_value(self._t("globals_count"), "...")
            dpg.show_item(self._t("gloabls_filter_loading"))
            for node_type, nodes in type_map.items():
                type_map[node_type] = list(query_nodes(nodes, filt))

        # Sort the keys
        type_map = {k: sorted(type_map[k]) for k in sorted(type_map.keys())}
        num_nodes = sum(len(v) for v in type_map.values())
        max_page = num_nodes // self.nodes_per_page
        self._globals_page = max(0, min(self._globals_page, max_page))
        skip = self._globals_page * self.nodes_per_page
        i = 0

        for node_type, nodes in type_map.items():
            if not nodes:
                continue

            if i + len(nodes) < skip:
                i += len(nodes)
                continue

            with table_tree_node(
                node_type,
                table=self._t("globals_table"),
                tag=self._t(f"globals_{node_type}"),
                # Callback will deselect since no node will be passed in user_data
                on_click_callback=self._on_node_selected,
            ):
                for node in nodes:
                    if i < skip:
                        i += 1
                        continue

                    node_tag = self._create_root_entry(node, self._t("globals_table"))
                    self.globals_map[node.id] = node_tag

                    if len(self.globals_map) >= self.nodes_per_page:
                        break

        last = min(num_nodes, skip + self.nodes_per_page)
        dpg.set_value(
            self._t("globals_count"),
            µ("Globals {first}-{last} ({total} total)").format(
                first=skip, last=last, total=num_nodes
            ),
        )
        dpg.hide_item(self._t("gloabls_filter_loading"))

    def _regenerate_sections_list(self) -> None:
        dpg.delete_item(self._t("sections_table"), children_only=True, slot=1)

        for sec in self.bnk.sections.values():
            with dpg.table_row(parent=self._t("sections_table")):
                dpg.add_selectable(
                    label=sec.name,
                    span_columns=True,
                    callback=self._on_section_selected,
                    user_data=sec.name,
                    tag=self._t(f"sections_{sec.name}"),
                )

    def select_section(self, section: str | Section) -> None:
        sender = None
        if section:
            # Jump to sections tab
            dpg.set_value(self._t("bank_tabs"), self._t("tab_sections"))
            sec_name = section if isinstance(section, str) else section.name
            sender = self._t(f"sections_{sec_name}")

        self._on_section_selected(sender, True, sec_name)

    def _on_section_selected(self, sender: str, selected: bool, sec_name: str) -> None:
        # Deselect all other sections
        for sec in self.bnk.sections.values():
            dpg.set_value(self._t(f"sections_{sec.name}"), False)
        dpg.set_value(self._t(f"sections_{sec_name}"), True)

        section = self.bnk.sections.get(sec_name)
        self._selected_section = section
        self._selected_node = None

        self.update_json_panel()
        self._clear_attributes_panel()

        if section:
            # Don't copy the HIRC section!
            if isinstance(section, HIRCSection):
                self._backup = section.copy_partial()
            else:
                self._backup = section.copy()

            create_section_widgets(
                self.bnk,
                section,
                lambda s, a, u: self.update_json_panel(),
                tag=self._t("attributes_"),
                parent=self._t("attributes"),
            )

    def _open_context_menu(
        self, sender: str, app_data: Any, user_data: tuple[str, HIRCNode]
    ) -> None:
        item, node = user_data

        if item != self._selected_root:
            # Don't regenerate when the node is already selected
            self._on_node_selected(item, app_data, node)
        
        # Make sure the selectable is highlighted (i.e. on a direct right click)
        dpg.set_value(item, True)

        # Hide or show context menu items depending on what is selected
        has_attach = hasattr(self._selected_node, "attach")
        dpg.configure_item(self._t("context/attach"), show=has_attach)
        dpg.configure_item(
            self._t("context/designer"),
            show=graph_designer_dialog.can_load(self._selected_node),
        )

        dpg.set_item_pos(self._t("context_menu"), dpg.get_mouse_pos())
        dpg.show_item(self._t("context_menu"))

    def select_node(self, node: int | HIRCNode) -> None:
        sender = None
        if node:
            node_id = node.id if isinstance(node, HIRCNode) else node
            row = self._get_node_row(node_id)

            if not row:
                # Try to catch any pending structural updates
                dpg.split_frame()
                row = self._get_node_row(node_id)

            desc = get_foldable_row_descriptor(row) if row else None
            if desc:
                sender = desc.selectable
            else:
                logger.error(
                    µ("Could not locate selectable for node {node}").format(
                        node=node_id
                    )
                )

        self._on_node_selected(sender, True, node)

    def _on_node_selected(
        self, sender: str, app_data: Any, node: int | HIRCNode
    ) -> None:
        # Deselect previous selectable
        if self._selected_root and dpg.does_item_exist(self._selected_root):
            dpg.set_value(self._selected_root, False)

        self._selected_root = sender

        if isinstance(node, int):
            node: HIRCNode = self.bnk[node]

        if isinstance(node, HIRCNode):
            self._backup = node.copy()
            dpg.set_value(self._t("json"), node.json())
            self._prepare_playback(node)
        else:
            self._backup = None
            dpg.set_value(self._t("json"), "")

        self._selected_node = node
        self._selected_section = None
        self._set_json_highlight(False)

        # TODO this would be nicer, but it's difficult to decide which action/event
        # to include in the graph and jump to when selected
        # events = self.bnk.find_events_for(node)
        # for evt in events:
        #     if self.is_node_row_visible(evt):
        #         root = evt.id
        #         break
        root = self.bnk.get_branch_root(node)
        self._graph_widget.regenerate(self.bnk, root, node)
        self._clear_attributes_panel()

        if node:
            # The panel is rebuilt under fixed tags, so it has to be deleted
            # before it is created again - and dpg only applies the deletion on
            # a frame boundary. Anything that can select a node runs during
            # that frame (pin clicks come from an item handler registry), so a
            # second selection can start and finish inside this split_frame.
            # The newest one owns the panel; older ones bow out rather than
            # creating a second set of widgets under the same tags.
            self._attributes_epoch += 1
            epoch = self._attributes_epoch

            dpg.split_frame()
            if epoch != self._attributes_epoch:
                return

            create_node_widgets(
                self.bnk,
                node,
                lambda s, a, u: self._on_node_changed(a),
                lambda s, a, u: self.jump_to_node(a),
                self._on_structure_changed,
                self.add_pinned_objects,
                tag=self._t("attributes_"),
                parent=self._t("attributes"),
            )

    def _clear_attributes_panel(self) -> None:
        # TODO regrettably, this can take a while for e.g. the main music switch
        # container
        with loading_indicator("loading..."):
            DpgItem.destroy_container(self._t("attributes"))
            dpg.delete_item(self._t("attributes"), children_only=True, slot=1)

    def _on_node_changed(self, node: HIRCNode) -> None:
        self._hirc_player.update_context()
        self.update_json_panel()

    def _on_structure_changed(self) -> None:
        self._hirc_player.stop()
        self.regenerate()
        self._prepare_playback(self._selected_node)

    def jump_to_node(self, node: int | HIRCNode) -> None:
        self._hirc_player.stop()

        if node in (0, "", None):
            return

        if not isinstance(node, HIRCNode):
            # A pin or a graph link can outlive the node it points at
            resolved = self.bnk.get(node)
            if not resolved:
                logger.error(µ("Node {node} no longer exists", "log").format(node=node))
                return

            node = resolved

        node_id = node.id

        table: str = None
        if node_id in self.globals_map:
            table = self._t("globals_table")

            # Switch to globals tab
            dpg.set_value(self._t("bank_tabs"), self._t("tab_globals"))

            # Unfold the category
            # FIXME: make sure the node row actually exists despite count limits!
            row = self._t(f"globals_{node.type_name}")
            set_foldable_row_status(row, True)

        else:
            table = self._t("events_table")

            # Switch to events tab
            dpg.set_value(self._t("bank_tabs"), self._t("tab_events"))

            if not isinstance(node, Event):
                evt = None
                selected_graph = None

                if self._selected_node:
                    # Try to find the node in the tree with the current selection if
                    # possible
                    evt = next(self.bnk.find_events_for(self._selected_node), None)
                    if evt:
                        current_graph = self.bnk.get_subtree(evt, False)
                        if node.id in current_graph:
                            selected_graph = current_graph

                if not selected_graph:
                    # Find the first tree containing the node to select
                    evt = next(self.bnk.find_events_for(node), None)
                    if evt:
                        selected_graph = self.bnk.get_subtree(evt, False)

                # Globals and orphans have no event above them, and a filtered
                # or paged-out global never made it into globals_map, so it
                # lands here. get_subtree(None) used to raise before the branch
                # below could report it
                path = None
                if evt and selected_graph:
                    try:
                        path = nx.shortest_path(selected_graph, evt.id, node_id)
                    except nx.NetworkXException:
                        # The subtree reaches the node, but not from this event
                        path = None

                if not path:
                    # Not every node below a global (e.g. an actor mixer) is played
                    # by an event
                    path = self._find_path_from_globals(node_id)
                    if path:
                        table = self._t("globals_table")
                        dpg.set_value(self._t("bank_tabs"), self._t("tab_globals"))
                        root = self.bnk[path[0]]
                        set_foldable_row_status(
                            self._t(f"globals_{root.type_name}"), True
                        )

                if path:
                    # Unfold the structure
                    for n in path:
                        if n == node_id:
                            break

                        row = self._get_node_row(n)
                        if row:
                            set_foldable_row_status(row, True)

                    dpg.split_frame()
                else:
                    logger.error(
                        µ(
                            "Could not find an event subgraph containing node {node}"
                        ).format(node=node),
                    )
                    self._on_node_selected(None, True, node)
                    return

        self.select_node(node)
        if table:
            self._scroll_to_item(table, node)

    def _find_path_from_globals(self, node_id: int) -> list[int]:
        best = None
        for root_id in self.globals_map:
            graph = self.bnk.get_subtree(root_id)
            if node_id in graph:
                # Globals can contain other globals, e.g. actor mixers
                path = nx.shortest_path(graph, root_id, node_id)
                if not best or len(path) < len(best):
                    best = path

        return best

    def _get_node_row(self, node_id: int) -> str:
        """The row showing a node, preferring visible ones. A node can have several
        rows, e.g. when used by two events, and only the first has the plain tag."""
        tag = self._t(f"node_{node_id}")
        first = tag if dpg.does_item_exist(tag) else None

        while dpg.does_item_exist(tag):
            if is_row_visible(dpg.get_item_parent(tag), tag):
                return tag
            tag += "_1"

        return first

    def _scroll_to_item(self, table: str, node: int | HIRCNode) -> None:
        node_id = node.id if isinstance(node, HIRCNode) else node
        node_row = self._get_node_row(node_id)
        num_visible = 0

        for row in dpg.get_item_children(table, slot=1):
            if not is_row_visible(table, row):
                continue

            num_visible += 1
            if dpg.get_item_alias(row) == node_row:
                desc = get_foldable_row_descriptor(row)
                _, row_height = dpg.get_item_rect_size(desc.selectable)
                dpg.set_y_scroll(table, row_height * num_visible)
                break
        else:
            logger.error(
                µ("Could not locate root item row for node {node} in {table}").format(
                    node=node, table=table
                )
            )

    def _regenerate_attributes(self) -> None:
        self._on_node_selected(self._selected_root, True, self._selected_node)

    def _prepare_playback(self, entrypoint: HIRCNode) -> None:
        def run() -> None:
            nonlocal entrypoint

            try:
                # Find the hierarchy head (directly under the AMX)
                play_full = self._hirc_player_panel.play_full_hierarchy
                apply_amx = self._hirc_player_panel.apply_amx
                properties = None

                # Find the hierarchy head if needed
                if play_full or apply_amx:
                    tree = self.bnk.tree
                    head = entrypoint

                    while True:
                        pid = next(tree.predecessors(head.id), 0)
                        parent = self.bnk.get(pid)

                        if not parent or isinstance(parent, ActorMixer):
                            break
                        else:
                            head = parent

                    if play_full:
                        # Always start playing from the head
                        entrypoint = head

                    if apply_amx and isinstance(parent, ActorMixer):
                        # Apply additional info from the AMX for playback
                        summary = get_selected_game().amx_summary.merge_bank_data(
                            self.bnk
                        )
                        _, amx_info = summary.get_effective_values(parent.id)
                        properties = dict(amx_info.properties)
                        # TODO find a way to take RTPCS and states into account, too

                self._hirc_player.set_entrypoint(self.bnk, entrypoint)
                self._hirc_player_panel.regenerate()

                if properties:
                    self._hirc_player.update_context(properties=properties)
            except Exception as e:
                logger.error(f"HIRC player failed to load: {e}")
                self._hirc_player.set_enabled(False)

        Thread(target=run, daemon=True).start()

    def _bank_solve_hirc(self) -> None:
        with loading_indicator(µ("Solving...", "loading")):
            self.bnk.solve()

    def _bank_verify(self) -> None:
        with loading_indicator(µ("Verifying...", "loading")):
            self.bnk.verify()

    def _bank_paste_clipboard(self) -> None:
        # The pasted nodes are pinned so they can be found again
        self._paste_node_from_clipboard()

    def _bank_clear_events(self) -> None:
        with loading_indicator(µ("Working...")):
            # Actions also target actor mixers and busses, which other nodes still need
            keep = (ActorMixer, Bus, AuxiliaryBus)
            nodes = set()

            for evt in self.bnk.query(node_type=Event):
                g = self.bnk.get_subtree(evt)
                g.remove_nodes_from([n for n in g if isinstance(self.bnk[n], keep)])
                nodes.update(nx.descendants(g, evt.id), [evt.id])

            self._hirc_player.release_current_player()
            self.bnk.delete_nodes(*nodes)

        logger.info(µ("Deleted {num} nodes", "log").format(num=len(nodes)))
        if self._selected_node and self._selected_node.id not in self.bnk:
            self._on_node_selected(None, True, None)

        self.regenerate()

    def _bank_remove_unused_wems(self) -> None:
        with loading_indicator(µ("Working...")):
            self.bnk.delete_unused_wems()
            self.regenerate()

    def node_copy(self) -> None:
        data = {"yonder_nodes": [self._selected_node]}
        pyperclip.copy(json.dumps(serialize(data), indent=2))
        logger.info(
            µ("Copied node {node} to clipboard").format(node=self._selected_node)
        )

    def node_copy_hierarchy(self) -> None:
        g = self.bnk.get_subtree(self._selected_node, True, include_external=False)
        nodes = []

        for nid in g:
            node = self.bnk.get(nid)
            if not node:
                logger.warning(
                    µ("Subtree has reference to unknown node {node}", "log").format(
                        node=nid
                    )
                )
                continue

            nodes.append(node)

        data = {"yonder_nodes": nodes}
        pyperclip.copy(json.dumps(serialize(data), indent=2))
        logger.info(
            µ("Copied {node} and {num} descendants to clipboard").format(
                node=self._selected_node, num=len(nodes) - 1
            )
        )

    def node_new_object(self) -> None:
        tag = self._t(f"add_child_to_{self._selected_node.id}")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_node_created(node: HIRCNode) -> None:
            self.add_pinned_objects(node)
            self._selected_node.attach(node)
            logger.info(
                µ("Attached new node {node} to {parent}").format(
                    node=node, parent=self._selected_node
                )
            )
            self.regenerate()

        create_node_dialog(self.bnk, on_node_created, tag=tag)
        center_window(tag)

    def node_paste(self) -> None:
        if not self._selected_node:
            return

        self._paste_node_from_clipboard(self._selected_node)

    def _paste_node_from_clipboard(self, parent: HIRCNode = None) -> None:
        try:
            data = json.loads(pyperclip.paste())
        except json.JSONDecodeError:
            raise ValueError("Clipboard does not contain a valid hierarchy")

        if not isinstance(data, dict) or "yonder_nodes" not in data:
            raise ValueError("Clipboard does not contain a valid hierarchy")

        nodes = [HIRCNode.from_dict(n) for n in data["yonder_nodes"]]
        events = [n for n in nodes if isinstance(n, Event)]
        if not events:
            self._paste_nodes(nodes, {}, parent)
            return

        def on_names_chosen(names: dict[int, str]) -> None:
            self._paste_nodes(nodes, names, parent)

        tag = self._t("paste_events_dialog")
        paste_events_dialog(self.bnk, events, on_names_chosen, tag=tag)
        center_window(tag)

    def _paste_nodes(
        self, nodes: list[HIRCNode], event_names: dict[int, str], parent: HIRCNode
    ) -> None:
        """Add copies of the nodes to the bank. Events get the given names, all
        other nodes new IDs."""
        with loading_indicator(µ("Working...")):
            id_map = {}

            # Create the ID mappings first
            for n in reversed(nodes):
                old_id = n.id
                name = event_names.get(old_id)
                if name and not name.startswith("#"):
                    n.name = name
                else:
                    n.id = calc_hash(name) if name else self.bnk.new_id()

                id_map[old_id] = n.id

            # Then update all references, including parent IDs
            for n in nodes:
                for path, ref in n.get_references():
                    if ref in id_map:
                        n.set_value(path, id_map[ref])

                if hasattr(n, "parent") and n.parent in id_map:
                    n.parent = id_map[n.parent]

            self.bnk.add_nodes(*nodes)
            for n in nodes:
                self.add_pinned_objects(n)

            if parent:
                nodes[0].parent = parent
                parent.attach(nodes[0])
                msg = µ("Attached {node} and {num} descendants to {parent}")
            else:
                # Parents in other banks are fine, but one in this bank would not
                # list the copy as its child
                if hasattr(nodes[0], "parent") and nodes[0].parent in self.bnk:
                    nodes[0].parent = 0
                msg = µ("Pasted {node} and {num} descendants")

        logger.info(msg.format(node=nodes[0], num=len(nodes) - 1, parent=parent))
        self.regenerate()

    def node_move(self) -> None:
        if not self._selected_node:
            return

        with loading_indicator(µ("Working...")):
            try:
                data = json.loads(pyperclip.paste())
            except json.JSONDecodeError:
                raise ValueError("Clipboard does not contain a valid hierarchy")

            if not isinstance(data, dict) or "yonder_nodes" not in data:
                raise ValueError("Clipboard does not contain a valid hierarchy")

            root_id: HIRCNode = HIRCNode.from_dict(data["yonder_nodes"][0]).id
            node = self.bnk.get(root_id)
            if not node:
                raise ValueError("Copied node does not exist in soundbank")

            self.bnk.move_node(node, self._selected_node)

        logger.info(
            µ("Moved {node} to new parent {parent}").format(
                node=node, parent=self._selected_node
            )
        )
        self.regenerate()

    def _do_delete_node(self, node: HIRCNode, cascade: bool) -> None:
        def do_delete(nodes: list[HIRCNode]):
            self._hirc_player.release_current_player()

            if cascade:
                for n in nodes:
                    self.bnk.delete_subtree(n)
                    logger.info(
                        µ("Deleted {node} and exclusive children").format(node=n)
                    )
            else:
                # Deleting all in one will be faster
                self.bnk.delete_nodes(*nodes)
                for n in nodes:
                    logger.info(µ("Deleted {node}", "log").format(node=n))

        def on_delete_related_choice(
            sender: str, choice: int, related: list[Event]
        ) -> None:
            if choice == 0:
                do_delete([node] + related)
            else:
                do_delete([node])

            self.regenerate()

        if isinstance(node, Event):
            related_events = self.bnk.find_related_events(node)

            if related_events:
                simple_choice_dialog(
                    µ("Delete related play/stop events?"),
                    [µ("Yes"), µ("No")],
                    on_delete_related_choice,
                    user_data=related_events,
                )
                return

        do_delete([node])

    def node_delete(self) -> None:
        if not self._selected_node:
            return

        parent = self.bnk.get_parent(self._selected_node)
        self._do_delete_node(self._selected_node, False)

        self._on_node_selected(None, True, parent)
        self.regenerate()

    def node_delete_tree(self) -> None:
        if not self._selected_node:
            return

        with loading_indicator(µ("Working...")):
            parent = self.bnk.get_parent(self._selected_node)
            self._do_delete_node(self._selected_node, True)

        self._on_node_selected(None, True, parent)
        self.regenerate()

    def update_json_panel(self) -> None:
        value = ""
        if self._selected_node:
            value = self._selected_node.json()
        elif self._selected_section:
            if isinstance(self._selected_section, HIRCSection):
                data = self._selected_section.copy_partial().to_dict()
                data["body"]["HIRC"]["objects"] = ["..."]
                value = json.dumps(data, indent=2)
            else:
                value = self._selected_section.json()

        dpg.set_value(self._t("json"), value)
        self._set_json_highlight(False)

    def reset_from_json(self) -> None:
        if self._selected_node:
            self._selected_node.merge(self._backup)
            self.select_node(self._selected_node)
        elif self._selected_section:
            if isinstance(self._selected_section, HIRCSection):
                self._selected_section.merge_partial(self._backup)
            else:
                self._selected_section.merge(self._backup)

            self.select_section(self._selected_section)

    def apply_json(self) -> None:
        item = self._selected_node or self._selected_section
        if not item:
            return

        data_str = dpg.get_value(self._t("json"))
        try:
            data = json.loads(data_str)
        except json.JSONDecodeError as e:
            raise ValueError("Failed to parse json") from e

        if isinstance(item, HIRCSection):
            # The panel only shows a placeholder for the nodes, keep the real ones
            data["body"]["HIRC"]["objects"] = []
            item.merge_partial(item.from_dict(data))
        else:
            # Parsing also verifies that the data makes sense
            item.merge(item.from_dict(data))

        self.regenerate()

    def _set_json_highlight(self, highlight: bool) -> None:
        self._set_component_highlight(self._t("json"), highlight)
        self._set_component_highlight(self._t("json_apply"), highlight)

    def _get_comparison_dialog(self, focus: bool = True) -> compare_nodes_dialog:
        tag = self._t("compare_nodes_dialog")

        if not dpg.does_item_exist(tag):
            dlg = compare_nodes_dialog(
                pin_callback=self.add_pinned_objects,
                jump_callback=self.jump_to_node,
                tag=tag,
            )
            dpg.set_item_user_data(tag, dlg)
        else:
            dlg = dpg.get_item_user_data(tag)

        if focus:
            dpg.show_item(dlg.tag)
            dpg.focus_item(dlg.tag)

        return dlg

    def set_comparison_left(self) -> None:
        dlg = self._get_comparison_dialog()
        dlg.node_a = self._selected_node

    def set_comparison_right(self) -> None:
        dlg = self._get_comparison_dialog()
        dlg.node_b = self._selected_node

    def _open_new_soundbank_dialog(self) -> None:
        tag = self._t("new_soundbank_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_soundbank_created(bnk: Soundbank) -> None:
            # If the soundbank name's hash is unknown add an entry to its (new)
            # lookup table
            if not bnk.name:
                add_lookup_name(get_bank_lookup_table_path(bnk), bnk.bnk_dir.name)

            self._load_soundbank_confirm(bnk.json_path)

        new_soundbank_dialog(on_soundbank_created, tag=tag)
        center_window(tag)

    def _open_create_node_dialog(self) -> None:
        tag = self._t("create_node_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_node_created(node: HIRCNode) -> None:
            self.add_pinned_objects(node)
            logger.info(µ("Created node {node}", "log").format(node=node))
            self.regenerate()

        create_node_dialog(self.bnk, on_node_created, tag=tag)
        center_window(tag)

    def _open_graph_designer_dialog(
        self, *, add_default_nodes: bool = True
    ) -> graph_designer_dialog:
        tag = self._t("graph_designer_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return DpgItem.get_instance(tag)

        def on_graph_applied(created: list[HIRCNode], released: list[HIRCNode]) -> None:
            # Released nodes are no longer part of any hierarchy, but still there
            self.add_pinned_objects(created + released)
            self.regenerate()

        dlg = graph_designer_dialog(
            self.bnk, on_graph_applied, add_default_nodes=add_default_nodes, tag=tag
        )
        center_window(tag)
        return dlg

    def node_open_in_designer(self) -> None:
        if not self._selected_node:
            return

        dlg = self._open_graph_designer_dialog(add_default_nodes=False)
        dlg.load_hierarchy(self._selected_node)

    def _open_settings_dialog(self) -> None:
        tag = self._t("settings_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        settings_dialog(tag=tag)
        center_window(tag)

    def _open_bank_rename_dialog(self) -> None:
        tag = self._t("rename_bank_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_bank_renamed(bnk: Soundbank) -> None:
            # TODO copy streamed wems to new location
            self._update_window_title()
            self.regenerate()

        rename_bank_dialog(self.bnk, on_bank_renamed, tag=tag)
        center_window(tag)

    def _open_simple_sound_dialog(self) -> None:
        tag = self._t("create_simple_sound_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_sound_created(play_evt: Event, stop_evt: Event) -> None:
            self.add_pinned_objects(play_evt)
            self.add_pinned_objects(stop_evt)

            logger.info(
                µ("Created new simple sound {name}").format(
                    name=play_evt.get_wwise_name(play_evt)
                )
            )

            self.regenerate()
            self.jump_to_node(play_evt)

        create_simple_sound_dialog(self.bnk, on_sound_created, tag=tag)
        center_window(tag)

    def _open_batch_sound_builder_dialog(self) -> None:
        tag = self._t("batch_sound_builder_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_batch_created(groups: list[tuple[Event, Event]]) -> None:
            for g in groups:
                self.add_pinned_objects(g[0])
                self.add_pinned_objects(g[1])

            logger.info(µ("Created {num} simple sounds").format(num=len(groups)))

            self.regenerate()
            self.jump_to_node(groups[0][0])

        create_batch_sound_builder_dialog(self.bnk, on_batch_created, tag=tag)
        center_window(tag)

    def _open_boss_track_dialog(self) -> None:
        tag = self._t("create_boss_track_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_boss_track_created(bgm_enemy_type: str, nodes: list[HIRCNode]) -> None:
            self.add_pinned_objects(nodes[0])
            logger.info(
                µ("Added boss bgm for {bgm_enemy_type}").format(
                    bgm_enemy_type=bgm_enemy_type
                )
            )
            self.regenerate()
            self.jump_to_node(nodes[0])

        create_boss_track_dialog(self.bnk, on_boss_track_created, tag=tag)
        center_window(tag)

    def _open_area_bgm_dialog(self) -> None:
        tag = self._t("create_area_track_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        def on_area_track_created(nodes: list[HIRCNode]) -> None:
            self.add_pinned_objects(nodes[0])
            logger.info(µ("Added area track {name}", "log").format(name=nodes[0]))
            self.regenerate()
            self.jump_to_node(nodes[0])

        create_area_bgm_dialog(self.bnk, on_area_track_created, tag=tag)
        center_window(tag)

    def _open_replace_music_dialog(self) -> None:
        tag = self._t("create_area_track_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        replace_music_dialog(self.bnk, tag=tag)
        center_window(tag)

    def _open_calc_hash_dialog(self) -> None:
        tag = self._t("calc_hash_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        calc_hash_dialog(tag=tag)
        center_window(tag)

    def _open_mass_transfer_dialog(self) -> None:
        tag = self._t("transfer_events_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        mass_transfer_dialog(dst_bnk=self.bnk, tag=tag)
        center_window(tag)

    def _open_export_sounds_dialog(self) -> None:
        tag = self._t("convert_wavs_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        export_sounds_dialog(tag=tag)
        center_window(tag)

    def _open_convert_wavs_dialog(self) -> None:
        tag = self._t("convert_wavs_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        convert_wavs_dialog(None, tag=tag)
        center_window(tag)

    def _open_unmangle_soundbanks_dialog(self) -> None:
        tag = self._t("unmangle_soundbanks_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        unmangle_soundbanks_dialog(tag=tag)
        center_window(tag)

    def _open_licenses_dialog(self) -> None:
        tag = "licenses_dialog"
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        licenses_dialog(tag=tag)
        center_window(tag, 0.2, 0.2)

    def _open_about_dialog(self) -> None:
        tag = self._t("about_dialog")
        if dpg.does_item_exist(tag):
            dpg.show_item(tag)
            dpg.focus_item(tag)
            return

        about_dialog(tag=tag)
        center_window(tag)

    def _exit_app(self):
        self._on_close()
        dpg.stop_dearpygui()
        dpg.destroy_context()
        sys.exit(0)
