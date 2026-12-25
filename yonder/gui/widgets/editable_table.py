from typing import Any, Callable, TypeVar
from pathlib import Path
from dearpygui import dearpygui as dpg

from yonder import Soundbank, HIRCNode
from yonder.enums import CurveInterpolation
from yonder.types.base_types import RTPCGraphPoint
from yonder.gui import style
from yonder.gui.icons import Icons
from yonder.gui.helpers import shorten_path, GraphCurve
from yonder.gui.localization import µ
from yonder.gui.dialogs.file_dialog import open_multiple_dialog, choose_folder
from .dpg_item import DpgItem


_T = TypeVar("_T")


class add_widget_table(DpgItem):
    """A generic editable table widget for Dear PyGui.

    Renders a list of items as table rows via a caller-supplied ``create_row``
    function. Optionally supports adding, removing, selecting, and clearing
    items. If ``new_item`` is not set, add/remove controls are hidden.

    Row selection is implemented with a narrow dedicated button column rather
    than a span_columns selectable, so the remove button remains clickable.

    Parameters
    ----------
    initial_values : list
        Items to populate the table with on construction.
    create_row : callable
        Called as ``create_row(value, index)`` to build each row's DPG items.
    new_item : callable, optional
        Called as ``new_item(done_callback)`` when the add button is clicked.
        ``done_callback`` accepts the new item to append.
    on_add : callable, optional
        Fired as ``on_add(tag, (index, item, all_items), user_data)``.
    on_remove : callable, optional
        Fired as ``on_remove(tag, (index, item, all_items), user_data)``.
    on_select : callable, optional
        Fired as ``on_select(tag, (index, item, all_items), user_data)``.
    header_row : bool
        Show column headers.
    columns : list of str
        Column header labels.
    column_weights : list[str]

    column_policy : int

    label : str, optional
        Text label rendered above the table.
    add_item_label : str
        Label for the add button.
    show_clear : bool
        Show a clear-all button next to the add button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0 or None.
    user_data : any
        Passed through to all callbacks.
    """

    def __init__(
        self,
        initial_values: list[_T],
        create_row: Callable[[_T, int], None],
        *,
        new_item: Callable[[Callable[[_T], None]], None] = None,
        on_add: Callable[[str, tuple[int, _T, list[_T]], Any], None] = None,
        on_remove: Callable[[str, tuple[int, _T, list[_T]], Any], None] = None,
        on_select: Callable[[str, tuple[int, _T, list[_T]], Any], None] = None,
        can_remove: Callable[[str, tuple[_T, int], Any], bool] = None,
        header_row: bool = False,
        columns: list[str] = ("Value",),
        column_weights: list[int] = None,
        column_policy: int = dpg.mvTable_SizingFixedFit,
        selected_row_color: style.RGBA = style.muted_purple,
        label: str = None,
        add_item_label: str = "+",
        show_clear: bool = False,
        width: int = 0,
        height: int = 0,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
        compact: bool = False,
    ) -> None:
        super().__init__(tag)

        self._values: list[_T] = list(initial_values)
        self._create_row = create_row
        self._new_item = new_item
        self._on_add = on_add
        self._on_remove = on_remove
        self._on_select = on_select
        self._can_remove = can_remove
        self._selected_row_color = selected_row_color
        self._add_item_label = add_item_label
        self._show_clear = show_clear
        self._user_data = user_data
        self._selected_idx: int = -1
        # Maps row index -> tag of its select-indicator button
        self._sel_buttons: dict[int, int] = {}

        self._build(
            header_row,
            columns,
            column_weights,
            column_policy,
            label,
            parent,
            width,
            height,
            compact,
        )
        self.refresh()

    # === Build =========================================================

    def _build(
        self,
        header_row: bool,
        columns: list[str],
        column_weights: list[float],
        column_policy: int,
        label: str,
        parent: str | int,
        width: int,
        height: int,
        compact: bool,
    ) -> None:
        if label:
            dpg.add_text(label, parent=parent, tag=self.tag)

        if not column_weights:
            column_weights = [100] * len(columns)

        with dpg.child_window(
            border=False,
            autosize_x=not compact,
            auto_resize_x=compact,
            auto_resize_y=True,
            parent=parent,
        ):
            with dpg.table(
                header_row=header_row,
                policy=column_policy,
                resizable=not compact,
                width=width,
                height=height,
                scrollX=(width != 0),
                scrollY=(height != 0),
                tag=self._t("table"),
                borders_outerH=not compact,
                borders_outerV=not compact,
                no_host_extendX=compact,
                no_pad_innerX=False,
                no_pad_outerX=compact,
            ):
                if self._on_select:
                    # Narrow indicator column; never spans other columns
                    dpg.add_table_column(
                        label="", width_fixed=True, init_width_or_weight=14
                    )
                for col, weight in zip(columns, column_weights):
                    dpg.add_table_column(
                        label=col,
                        width_stretch=not compact,
                        init_width_or_weight=weight,
                    )
                if self._new_item:
                    dpg.add_table_column(
                        label="", width_fixed=True, init_width_or_weight=20
                    )

            dpg.add_group(tag=self._t("footer"))
            dpg.add_spacer(height=3)

    # === Internal row management =======================================

    def refresh(self) -> None:
        self._sel_buttons.clear()
        dpg.delete_item(self._t("table"), children_only=True, slot=1)
        for i, val in enumerate(self._values):
            self._add_row(val, i)
        self._add_footer()

        if self._on_select and self._selected_idx >= 0:
            dpg.highlight_table_row(
                self._t("table"), self._selected_idx, self._selected_row_color
            )

    def _add_row(self, val: _T, idx: int) -> None:
        with dpg.table_row(parent=self._t("table")) as row:
            if self._on_select:
                btn = dpg.add_button(
                    label=" ",
                    callback=self._on_select_clicked,
                    user_data=idx,
                )
                self._sel_buttons[idx] = btn

            self._create_row(val, idx)

            remove_btn = None
            if self._new_item:
                if not self._can_remove or self._can_remove(val, idx):
                    remove_btn = dpg.add_image_button(
                        Icons.trash,
                        callback=self._on_remove_clicked,
                        user_data=idx,
                    )

        # Bind a clicked handler to every content child (not the indicator or
        # remove button) so clicking text, inputs, etc. also triggers selection.
        # One registry per row; clicked_handler fires for both static text and
        # input widgets. idx is captured via closure since the handler has no
        # user_data forwarding.
        if self._on_select:
            registry = self._t(f"select_handler_{idx}")
            if not dpg.does_item_exist(registry):
                dpg.add_item_handler_registry(tag=registry)

            # DPG calls handlers as (sender, app_data, user_data) even when no
            # user_data is set, passing None — which overrides a default argument.
            def _make_handler(i: int) -> Callable:
                return lambda s, a, u: self._on_select_clicked(s, True, i)

            dpg.add_item_clicked_handler(
                parent=registry,
                callback=_make_handler(idx),
            )

            for child in dpg.get_item_children(row, slot=1):
                if child in (remove_btn, self._sel_buttons.get(idx)):
                    continue
                try:
                    dpg.bind_item_handler_registry(child, registry)
                except Exception:
                    pass  # item types that don't support handlers; skip silently

    def _add_footer(self) -> None:
        if not self._new_item:
            return
        with dpg.table_row(parent=self._t("table")):
            # When a selector column exists we must advance past it so the
            # add/clear buttons land in a cell that spans the content columns.
            if self._on_select:
                dpg.add_table_cell()
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=self._add_item_label, callback=self._on_add_clicked
                )
                if self._show_clear:
                    dpg.add_button(
                        label=µ("Clear", "button"), callback=self._on_clear_clicked
                    )

    def _update_indicators(self) -> None:
        """Refresh all row indicator labels to reflect the current selection."""
        for idx, btn in self._sel_buttons.items():
            if dpg.does_item_exist(btn):
                dpg.set_item_label(btn, "*" if idx == self._selected_idx else " ")

    # === DPG callbacks =================================================

    def _on_remove_clicked(self, sender: int, app_data: Any, idx: int) -> None:
        prev = self._values.pop(idx)
        if idx == self._selected_idx:
            self._selected_idx = -1
        elif idx < self._selected_idx:
            self._selected_idx -= 1

        # Refresh first in case an outside caller needs the updated table state
        self.refresh()
        if self._on_remove:
            self._on_remove(self.tag, (idx, prev, self.items), self._user_data)

    def _on_add_item_done(self, result: _T) -> None:
        if result is None:
            return

        pos = len(self._values)
        self._values.append(result)

        self.refresh()
        if self._on_add:
            self._on_add(self.tag, (pos, result, self.items), self._user_data)

    def _on_add_clicked(self) -> None:
        self._new_item(self._on_add_item_done)

    def _on_clear_clicked(self) -> None:
        self._values.clear()
        self._selected_idx = -1

        self.refresh()
        if self._on_remove:
            self._on_remove(self.tag, (0, None, self.items), self._user_data)

    def _on_select_clicked(self, sender: int, app_data: Any, idx: int) -> None:
        if self._selected_idx >= 0:
            dpg.unhighlight_table_row(self._t("table"), self._selected_idx)

        dpg.highlight_table_row(self._t("table"), idx, self._selected_row_color)

        self._selected_idx = idx
        self._update_indicators()
        if self._on_select:
            self._on_select(
                self.tag, (idx, self._values[idx], self._values), self._user_data
            )

    # === Public ========================================================

    @property
    def items(self) -> list[_T]:
        """Current item list (read-only copy)."""
        return list(self._values)

    @items.setter
    def items(self, items: list[_T]) -> None:
        self._selected_idx = -1
        self._values = list(items)
        self.refresh()

    def select(self, index: int) -> None:
        if index is None:
            index = -1
        self._selected_idx = index
        self.refresh()

    def set_item(self, idx: int, item: _T, *, refresh: bool = False) -> None:
        """Replace the item at ``idx``, e.g. after it was edited within its row."""
        self._values[idx] = item
        if refresh:
            self.refresh()

    def append(self, item: _T, *, fire_callbacks: bool = False) -> None:
        """Append an item and refresh the table."""
        pos = len(self._values)
        self._values.append(item)
        if fire_callbacks and self._on_add:
            self._on_add(self.tag, (pos, item, self.items), self._user_data)
        self.refresh()

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        """Remove the item at ``idx`` and refresh the table."""
        prev = self._values.pop(idx)
        if idx == self._selected_idx:
            self._selected_idx = -1
        elif idx < self._selected_idx:
            self._selected_idx -= 1
        if fire_callbacks and self._on_remove:
            self._on_remove(self.tag, (idx, prev, self.items), self._user_data)
        self.refresh()

    def clear(self, *, fire_callbacks: bool = False) -> None:
        """Remove all items and refresh the table."""
        self._selected_idx = -1
        self._values.clear()
        if fire_callbacks and self._on_remove:
            self._on_remove(self.tag, (0, None, self.items), self._user_data)
        self.refresh()


# ===========================================================================


class add_filepaths_table(DpgItem):
    """A file/folder path list widget built on ``add_widget_table``.

    Provides an add-files (or add-folders) button that opens a native dialog.
    Each path is shown as a read-only shortened text field.

    Parameters
    ----------
    initial_paths : list of Path
        Paths to pre-populate the table with.
    on_value_changed : callable, optional
        Fired as ``on_value_changed(tag, all_paths, user_data)`` after any add
        or remove.
    folders : bool
        Use folder-picker dialog instead of file-picker.
    label : str
        Text label rendered above the table.
    filetypes : dict, optional
        Passed to ``open_multiple_dialog`` when ``folders`` is False.
    on_select : callable, optional
        Fired as ``on_select(tag, path, user_data)`` when a row is clicked.
    show_clear : bool
        Show a clear-all button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to callbacks.
    """

    def __init__(
        self,
        initial_paths: list[Path],
        on_value_changed: Callable[[str, list[Path], Any], None] = None,
        *,
        folders: bool = False,
        label: str = "Files",
        filetypes: dict[str, str] = None,
        on_select: Callable[[str, Path, Any], None] = None,
        selected_row_color: style.RGBA = style.muted_purple,
        show_clear: bool = False,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        self._on_value_changed = on_value_changed
        self._on_select_cb = on_select
        self._folders = folders
        self._label = label
        self._filetypes = filetypes
        self._user_data = user_data

        self._table = add_widget_table(
            initial_paths,
            self._create_row,
            new_item=self._add_item,
            on_add=self._on_add,
            on_remove=self._on_remove,
            on_select=self._on_select if on_select else None,
            add_item_label=µ("+ Add Paths") if folders else µ("+ Add Files"),
            selected_row_color=selected_row_color,
            show_clear=show_clear,
            label=label,
            parent=parent,
            tag=self.tag,
            user_data=user_data,
        )

    # === Callbacks =====================================================

    def _add_item(self, done: Callable[[Path], None]) -> None:
        if self._folders:
            res = choose_folder(title=self._label)
        else:
            res = open_multiple_dialog(title=self._label, filetypes=self._filetypes)

        if res:
            if isinstance(res, list):
                for p in res:
                    done(Path(p))
            else:
                done(Path(res))

    def _create_row(self, path: Path, idx: int) -> None:
        dpg.add_input_text(
            default_value=shorten_path(path, maxlen=40),
            enabled=False,
            readonly=True,
            width=-1,
        )

    def _on_add(
        self, sender: str, info: tuple[int, Path, list[Path]], cb_user_data: Any
    ) -> None:
        if self._on_value_changed:
            self._on_value_changed(self.tag, info[2], self._user_data)

    def _on_remove(
        self, sender: str, info: tuple[int, Path, list[Path]], cb_user_data: Any
    ) -> None:
        if self._on_value_changed:
            self._on_value_changed(self.tag, info[2], self._user_data)

    def _on_select(
        self, sender: str, info: tuple[int, Path, list[Path]], cb_user_data: Any
    ) -> None:
        if self._on_select_cb:
            self._on_select_cb(self.tag, info[1], self._user_data)

    # === Public ========================================================

    @property
    def paths(self) -> list[Path]:
        return self._table.items

    @paths.setter
    def paths(self, items: list[Path]) -> None:
        self._table.items = items

    def select(self, index: int) -> None:
        self._table.select(index)

    def append(self, path: Path, *, fire_callbacks: bool = False) -> None:
        self._table.append(path, fire_callbacks=fire_callbacks)

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        self._table.remove(idx, fire_callbacks=fire_callbacks)

    def clear(self, *, fire_callbacks: bool = False) -> None:
        self._table.clear(fire_callbacks=fire_callbacks)


# ===========================================================================


class add_player_table(DpgItem):
    """A track list widget where each row embeds an ``add_signal_preview``.

    Supports per-track loop markers, trim markers, and user markers. Each of
    them is only shown if its callback is set. All positions are reported in
    milliseconds. Preview instances are accessible via ``players``.

    Parameters
    ----------
    initial_tracks : list of Path, optional
        Audio files to pre-populate the table with.
    label : str
        Text label rendered above the table.
    add_item_label : str
        Label for the add button.
    get_row_label : callable, optional
        Called as ``get_row_label(index)`` to produce a display name per row.
    add_row_extras : callable, optional
        Called as ``add_row_extras(index, path)`` while a row is being built,
        to put extra widgets next to the file. Rows are rebuilt whenever the
        track list changes, so whatever it adds has to be driven from state
        the caller keeps itself.
    on_track_added : callable, optional
        Fired as ``on_track_added(tag, path, user_data)``.
    on_track_removed : callable, optional
        Fired as ``on_track_removed(tag, index, user_data)``.
    on_track_changed : callable, optional
        Fired as ``on_track_changed(tag, (index, path), user_data)``.
    on_loop_changed : callable, optional
        Fired as ``on_loop_changed(tag, (index, (start, end)), user_data)``.
    on_trims_changed : callable, optional
        Fired as ``on_trims_changed(tag, (index, (begin, end)), user_data)``.
    on_usermarker_changed : callable, optional
        Fired as ``on_usermarker_changed(tag, (index, markers), user_data)``.
    initial_user_markers : list of (str, float), optional
        Markers pre-loaded into each player on track add, in milliseconds.
    show_clear : bool
        Show a clear-all button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to callbacks.
    """

    def __init__(
        self,
        initial_tracks: list[Path] = None,
        *,
        label: str = "Tracks",
        add_item_label: str = "+ Add Tracks",
        get_row_label: Callable[[int], str] = None,
        add_row_extras: Callable[[int, Path], None] = None,
        on_track_added: Callable[[str, Path, Any], None] = None,
        on_track_removed: Callable[[str, int, Any], None] = None,
        on_track_changed: Callable[[str, tuple[int, Path], Any], None] = None,
        on_loop_changed: Callable[
            [str, tuple[int, tuple[float, float]], Any], None
        ] = None,
        on_trims_changed: Callable[
            [str, tuple[int, tuple[float, float]], Any], None
        ] = None,
        on_usermarker_changed: Callable[
            [str, tuple[int, dict[int, float]], Any], None
        ] = None,
        initial_user_markers: list[tuple[str, float]] = None,
        show_clear: bool = False,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        from .signal_preview import add_signal_preview

        super().__init__(tag)

        self._on_track_added_cb = on_track_added
        self._on_track_changed_cb = on_track_changed
        self._on_track_removed_cb = on_track_removed
        self._on_loop_changed_cb = on_loop_changed
        self._on_trims_changed_cb = on_trims_changed
        self._on_usermarker_changed_cb = on_usermarker_changed
        self._initial_user_markers = dict(initial_user_markers or [])
        self._get_row_label = get_row_label or (
            lambda i: µ("Track #{idx}").format(idx=i)
        )
        self._add_row_extras = add_row_extras
        self._user_data = user_data

        self.players: list[add_signal_preview] = []

        # The table rebuilds every row on changes, so the per-row marker state
        # has to live here rather than in the players.
        initial_tracks = list(initial_tracks or [])
        self._loops: list[tuple[float, float]] = []
        self._trims: list[tuple[float, float]] = []
        self._markers: list[dict] = []
        for _ in initial_tracks:
            self._append_state()

        self._table = add_widget_table(
            initial_tracks,
            self._create_row,
            new_item=self._new_sound,
            on_add=self._on_track_added,
            on_remove=self._on_track_removed,
            add_item_label=add_item_label,
            show_clear=show_clear,
            label=label,
            parent=parent,
            tag=self.tag,
        )

    # === DPG callbacks =================================================

    def _new_sound(self, done: Callable[[Path], None]) -> None:
        from yonder.gui.dialogs.file_dialog import open_multiple_dialog

        ret = open_multiple_dialog(
            title=µ("Select Audio"),
            filetypes={µ("Audio (.wem, .wav)", "filetypes"): ["*.wem", "*.wav"]},
        )
        if ret:
            for f in ret:
                done(Path(f))

    def _on_track_added(
        self, sender: str, info: tuple[int, Path, list[Path]], cb_user_data: Any
    ) -> None:
        idx = info[0]
        # The row was already built with the defaults, see _create_row
        while len(self._loops) < len(info[2]):
            self._append_state()

        if self._on_track_added_cb:
            self._on_track_added_cb(self.tag, info[1], self._user_data)

        if self._on_loop_changed_cb:
            self._on_loop_changed_cb(self.tag, (idx, (0.0, 0.0)), self._user_data)

        if self._on_trims_changed_cb:
            self._on_trims_changed_cb(self.tag, (idx, (0.0, 0.0)), self._user_data)

    def _on_track_removed(
        self, sender: str, info: tuple[int, Path, list[Path]], cb_user_data: Any
    ) -> None:
        idx, path, items = info
        if path is None:
            # The table was cleared
            self._loops.clear()
            self._trims.clear()
            self._markers.clear()
        else:
            del self._loops[idx]
            del self._trims[idx]
            del self._markers[idx]

        # Rows were rebuilt already, drop the players that lost their row
        for player in self.players[len(items) :]:
            player.close()
        del self.players[len(items) :]

        if self._on_track_removed_cb:
            self._on_track_removed_cb(self.tag, idx, self._user_data)

    def _on_track_changed(self, sender: str, new_path: Path, idx: int) -> None:
        self.players[idx].set_signal_from_wav(new_path)

        if self._on_track_changed_cb:
            self._on_track_changed_cb(self.tag, (idx, new_path), self._user_data)

    def _on_loop_edit(self, sender: str, loop: tuple[float, float], idx: int) -> None:
        self._loops[idx] = loop
        if self._on_loop_changed_cb:
            self._on_loop_changed_cb(self.tag, (idx, loop), self._user_data)

    def _on_trim_edit(self, sender: str, trims: tuple[float, float], idx: int) -> None:
        self._trims[idx] = trims
        if self._on_trims_changed_cb:
            self._on_trims_changed_cb(self.tag, (idx, trims), self._user_data)

    def _on_user_marker_edit(
        self, sender: str, markers: dict[int, float], idx: int
    ) -> None:
        self._markers[idx] = markers
        if self._on_usermarker_changed_cb:
            self._on_usermarker_changed_cb(self.tag, (idx, markers), self._user_data)

    # === Internals =====================================================

    def _append_state(self) -> None:
        self._loops.append((0.0, 0.0))
        self._trims.append((0.0, 0.0))
        self._markers.append(dict(self._initial_user_markers))

    def _create_row(self, path: Path, idx: int) -> None:
        from .signal_preview import add_signal_preview
        from .generic_input_widget import add_generic_widget

        # Called before on_add fires for new tracks
        if idx >= len(self._loops):
            self._append_state()

        with dpg.tree_node(label=self._get_row_label(idx), span_full_width=True):
            add_generic_widget(
                Path,
                None,
                callback=self._on_track_changed,
                default=path,
                filetypes={
                    µ("Audio Files (.wav, .wem)", "filetypes"): ["*.wav", "*.wem"]
                },
                user_data=idx,
            )

            if self._add_row_extras:
                self._add_row_extras(idx, path)

            player = add_signal_preview(
                loop_points=self._loops[idx] if self._on_loop_changed_cb else None,
                on_loop_changed=self._on_loop_edit,
                trims=self._trims[idx] if self._on_trims_changed_cb else None,
                on_trims_changed=self._on_trim_edit,
                user_markers=(
                    self._markers[idx] if self._on_usermarker_changed_cb else None
                ),
                on_user_markers_changed=self._on_user_marker_edit,
                user_data=idx,
            )
            player.set_signal_from_wav(path)

        if idx < len(self.players):
            # Its row is gone already, but the player and popup are not
            self.players[idx].close()
            self.players[idx] = player
        else:
            self.players.append(player)

    # === Public ========================================================

    @property
    def audiofiles(self) -> list[Path]:
        return self._table.items

    @audiofiles.setter
    def audiofiles(self, items: list[Path]) -> None:
        self._loops.clear()
        self._trims.clear()
        self._markers.clear()
        self._table.items = items
        for player in self.players[len(items) :]:
            player.close()
        del self.players[len(items) :]

    def append(self, path: Path, *, fire_callbacks: bool = False) -> None:
        self._table.append(path, fire_callbacks=fire_callbacks)

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        if not fire_callbacks:
            # Otherwise handled in _on_track_removed
            del self._loops[idx]
            del self._trims[idx]
            del self._markers[idx]

        self._table.remove(idx, fire_callbacks=fire_callbacks)

        for player in self.players[len(self._table.items) :]:
            player.close()
        del self.players[len(self._table.items) :]

    def clear(self, *, fire_callbacks: bool = False) -> None:
        self.audiofiles = []
        if fire_callbacks and self._on_track_removed_cb:
            self._on_track_removed_cb(self.tag, 0, self._user_data)


# ===========================================================================


class add_player_table_compact(DpgItem):
    """A compact track list with a single shared ``add_signal_preview`` below.

    Selecting a row loads that track into the shared player without starting
    playback. Does not support loop markers, trims, or user markers.

    Parameters
    ----------
    initial_tracks : list of Path, optional
        Audio files to pre-populate the table with.
    on_filepaths_changed : callable, optional
        Fired as ``on_filepaths_changed(tag, paths, user_data)`` after any
        track list change.
    label : str
        Text label rendered above the table.
    add_item_label : str
        Label for the add button.
    get_row_label : callable, optional
        Called as ``get_row_label(index)`` to produce a display name per row.
    show_clear : bool
        Show a clear-all button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to callbacks.
    """

    def __init__(
        self,
        initial_tracks: list[Path] = None,
        on_filepaths_changed: Callable[[str, list[Path], Any], None] = None,
        *,
        label: str = "Tracks",
        add_item_label: str = "+ Add Tracks",
        get_row_label: Callable[[int], str] = None,
        selected_row_color: style.RGBA = style.muted_purple,
        on_add: Callable[[str, tuple[int, Path, list[Path]], Any], None] = None,
        on_remove: Callable[[str, tuple[int, Path, list[Path]], Any], None] = None,
        on_select: Callable[[str, tuple[int, Path, list[Path]], Any], None] = None,
        show_clear: bool = False,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        from .signal_preview import add_signal_preview

        super().__init__(tag)

        self._on_filepaths_changed = on_filepaths_changed
        self._get_row_label = get_row_label or (
            lambda i: µ("Track #{idx}").format(idx=i)
        )
        self._on_add = on_add
        self._on_remove = on_remove
        self._on_select = on_select
        self._user_data = user_data
        self.player: add_signal_preview = None  # single shared instance

        with dpg.group(parent=parent):
            self._table = add_widget_table(
                list(initial_tracks or []),
                self._create_row,
                new_item=self._new_sound,
                on_add=self._on_track_added,
                on_remove=self._on_track_removed,
                on_select=self._on_track_selected,
                selected_row_color=selected_row_color,
                add_item_label=add_item_label,
                show_clear=show_clear,
                label=label,
                tag=self.tag,
            )
            # Shared player — created empty, loaded on row selection
            self.player = add_signal_preview()

    # === DPG callbacks =================================================

    def _new_sound(self, done: Callable[[Path], None]) -> None:
        from yonder.gui.dialogs.file_dialog import open_multiple_dialog

        ret = open_multiple_dialog(
            title=µ("Select Audio"),
            filetypes={µ("Audio (.wem, .wav)", "filetypes"): ["*.wem", "*.wav"]},
        )
        if ret:
            for f in ret:
                done(Path(f))

    def _create_row(self, path: Path, idx: int) -> None:
        dpg.add_input_text(
            default_value=shorten_path(path, maxlen=40),
            enabled=False,
            readonly=True,
            width=-1,
        )

    def _on_track_selected(self, sender: str, info: tuple, cb_user_data: Any) -> None:
        _, path, _ = info
        self.player.set_signal_from_wav(path)
        if self._on_select:
            self._on_select(self.tag, info, self._user_data)

    def _on_track_added(self, sender: str, info: tuple, cb_user_data: Any) -> None:
        if self._on_add:
            self._on_add(self.tag, info, self._user_data)
        if self._on_filepaths_changed:
            self._on_filepaths_changed(self.tag, self._table.items, self._user_data)

    def _on_track_removed(self, sender: str, info: tuple, cb_user_data: Any) -> None:
        if self._on_remove:
            self._on_remove(self.tag, info, self._user_data)
        if self._on_filepaths_changed:
            self._on_filepaths_changed(self.tag, self._table.items, self._user_data)

    # === Public ========================================================

    @property
    def audiofiles(self) -> list[Path]:
        return self._table.items

    @audiofiles.setter
    def audiofiles(self, items: list[Path]) -> None:
        self._table.items = items

    def select(self, index: int) -> None:
        self._table.select(index)
        if index is None:
            self.player.clear()
        else:
            self.player.set_signal_from_wav(self._table.items[index])

    def append(self, path: Path, *, fire_callbacks: bool = False) -> None:
        self._table.append(path, fire_callbacks=fire_callbacks)

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        self._table.remove(idx, fire_callbacks=fire_callbacks)

    def clear(self, *, fire_callbacks: bool = False) -> None:
        self._table.clear(fire_callbacks=fire_callbacks)


# ===========================================================================


class add_curves_table(DpgItem):
    """A curve list widget where each row embeds an ``add_interpolation_curve``.

    Optionally shows a curve-type combo per row. The outer group owns the
    tag; the inner table uses a derived tag.

    Parameters
    ----------
    initial_curves : list of GraphCurve, optional
        Curves to pre-populate the table with.
    curve_types : list of str, optional
        Available type names shown in the per-row combo.
    curve_targets : list of str, optional
        Names of what a curve can apply to, shown in a second per-row combo.
        A curve's ``target`` is the index into this list.
    on_curves_changed : callable, optional
        Fired as ``on_curves_changed(tag, all_curves, user_data)``.
    label : str
        Text label rendered above the table.
    get_curve_label : Callable[[int], str], optional
        Function to retrieve a label for a curve at index x.
    add_item_label : str
        Label for the add button.
    curve_type_label : str
        DPG label for the curve-type combo.
    curve_target_label : str
        DPG label for the curve-target combo.
    show_clear : bool
        Show a clear-all button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag for the outer group; auto-generated if 0.
    user_data : any
        Passed through to callbacks.
    """

    def __init__(
        self,
        initial_curves: list[GraphCurve] = None,
        curve_types: list[str] = None,
        on_curves_changed: Callable[[str, list[GraphCurve], Any], None] = None,
        *,
        curve_targets: list[str] = None,
        label: str = "Curves",
        get_curve_label: Callable[[int], str] = None,
        get_axis_labels: Callable[[int], tuple[str, str]] = None,
        add_item_label: str = "+ Add Curve",
        curve_type_label: str = "Type",
        curve_target_label: str = "Target",
        show_clear: bool = False,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        if not get_curve_label:

            def get_curve_label(i: int) -> str:
                return f"Curve #{i}"

        if not get_axis_labels:

            def get_axis_labels(i: int) -> tuple[str, str]:
                return ("x", "y")

        self._curves: list[GraphCurve] = list(initial_curves or [])
        self._curve_types = curve_types
        self._curve_type_label = curve_type_label
        self._curve_targets = curve_targets
        self._curve_target_label = curve_target_label
        self._get_curve_label = get_curve_label
        self._get_axis_labels = get_axis_labels
        self._on_curves_changed = on_curves_changed
        self._user_data = user_data

        self._table = add_widget_table(
            self._curves,
            self._create_row,
            new_item=self._new_curve,
            on_add=self._on_add_curve,
            on_remove=self._on_remove_curve,
            add_item_label=add_item_label,
            show_clear=show_clear,
            label=label,
            tag=self.tag,
        )

    # === DPG callbacks =================================================

    def _on_curve_type_changed(self, sender: str, curve_type: str, idx: int) -> None:
        self._curves[idx].curve_type = curve_type
        if self._on_curves_changed:
            self._on_curves_changed(self.tag, self._curves, self._user_data)

    def _on_curve_target_changed(self, sender: str, target: str, idx: int) -> None:
        self._curves[idx].target = self._curve_targets.index(target)
        if self._on_curves_changed:
            self._on_curves_changed(self.tag, self._curves, self._user_data)

    def _on_curve_changed(self, sender: str, curve: GraphCurve, idx: int) -> None:
        # The editor's copy doesn't see changes made through the combos
        curve.curve_type = self._curves[idx].curve_type
        curve.target = self._curves[idx].target
        self._curves[idx] = curve
        # The curve editor works on a copy, and the table reports its own items
        # when curves are added or removed
        self._table.set_item(idx, curve)
        if self._on_curves_changed:
            self._on_curves_changed(self.tag, self._curves, self._user_data)

    def _on_add_curve(self, sender: str, info: tuple, cb_user_data: Any) -> None:
        self._curves.clear()
        self._curves.extend(info[2])
        if self._on_curves_changed:
            self._on_curves_changed(self.tag, self._curves, self._user_data)

    def _on_remove_curve(self, sender: str, info: tuple, cb_user_data: Any) -> None:
        self._curves.clear()
        self._curves.extend(info[2])
        if self._on_curves_changed:
            self._on_curves_changed(self.tag, self._curves, self._user_data)

    def _new_curve(self, done: Callable[[GraphCurve], None]) -> None:
        done(
            GraphCurve(
                self._curve_types[0] if self._curve_types else None,
                [
                    RTPCGraphPoint(0.0, 0.0, CurveInterpolation.Constant),
                    RTPCGraphPoint(1.0, 1.0, CurveInterpolation.Constant),
                ],
                0 if self._curve_targets else None,
            )
        )

    def _create_row(self, curve: GraphCurve, idx: int) -> None:
        from .interpolation_curve import add_interpolation_curve

        label = self._get_curve_label(idx)
        x_label, y_label = self._get_axis_labels(idx)
        with dpg.tree_node(label=label, span_full_width=True):
            with dpg.group(horizontal=True):
                if self._curve_types:
                    dpg.add_combo(
                        self._curve_types,
                        default_value=curve.curve_type,
                        label=self._curve_type_label,
                        callback=self._on_curve_type_changed,
                        user_data=idx,
                    )
                if self._curve_targets:
                    target = curve.target or 0
                    dpg.add_combo(
                        self._curve_targets,
                        # A target may be gone, e.g. a removed clip
                        default_value=(
                            self._curve_targets[target]
                            if target < len(self._curve_targets)
                            else ""
                        ),
                        label=self._curve_target_label,
                        callback=self._on_curve_target_changed,
                        user_data=idx,
                    )

            add_interpolation_curve(
                curve,
                self._on_curve_changed,
                x_label=x_label,
                y_label=y_label,
                user_data=idx,
            )

    # === Public ========================================================

    @property
    def curves(self) -> list[GraphCurve]:
        return list(self._curves)

    @curves.setter
    def curves(self, items: list[GraphCurve]) -> None:
        self._table.items = items

    def append(self, curve: GraphCurve, *, fire_callbacks: bool = False) -> None:
        self._table.append(curve, fire_callbacks=fire_callbacks)

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        self._table.remove(idx, fire_callbacks=fire_callbacks)

    def clear(self, *, fire_callbacks: bool = False) -> None:
        self._table.clear(fire_callbacks=fire_callbacks)


# ===========================================================================


class add_nodes_table(DpgItem):
    """A list of nodes built on ``add_select_node``.

    Parameters
    ----------
    initial_nodes : list[HIRCNode | int]
        Nodes to pre-populate the table with.
    on_value_changed : callable, optional
        Fired as ``on_value_changed(tag, nodes, user_data)`` after any add
        or remove.
    label : str
        Text label rendered above the table.
    get_node_details : Callable[[HIRCNode], list[str]]
        Provides additional details for node when choosing a new one.
    jump_to : Callable[[str, HIRCNode, Any], None]
        Enable the jump-to button and call this when it's clicked.
    create_new : Callable[[], HIRCNode]
        Callback to create an entirely new node.
    node_type : type[HIRCNode]
        Show only nodes of this type when selecting.
    node_filter : Callable[[HIRCNode], bool]
        Filter to decide whether a node is eligible.
    extra_query : str
        An extra query to use when getting the candidate nodes.
    on_select : callable, optional
        Fired as ``on_select(tag, node, user_data)`` when a row is clicked.
    show_clear : bool
        Show a clear-all button.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to callbacks.
    """

    def __init__(
        self,
        bnk: Soundbank,
        initial_nodes: list[HIRCNode | int],
        on_value_changed: Callable[[str, list[HIRCNode | int], Any], None] = None,
        *,
        label: str = "Nodes",
        get_node_details: Callable[[HIRCNode], list[str]] = None,
        jump_to: Callable[[str, HIRCNode, Any], None] = None,
        create_new: Callable[[], HIRCNode] = None,
        node_type: type[HIRCNode] = None,
        node_filter: Callable[[HIRCNode], bool] = None,
        extra_query: str = None,
        on_select: Callable[[str, Path, Any], None] = None,
        selected_row_color: style.RGBA = style.muted_purple,
        show_clear: bool = False,
        parent: str | int = 0,
        tag: str | int = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        self._bnk = bnk
        self._on_value_changed = on_value_changed
        self._on_select_cb = on_select
        self._label = label
        self._get_node_details = get_node_details
        self._jump_to = jump_to
        self._create_new = create_new
        self._node_type = node_type
        self._node_filter = node_filter
        self._extra_query = extra_query
        self._user_data = user_data

        self._table = add_widget_table(
            initial_nodes,
            self._create_row,
            new_item=self._add_item,
            on_add=self._on_add,
            on_remove=self._on_remove,
            on_select=self._on_select if on_select else None,
            add_item_label=µ("+ Add Node"),
            selected_row_color=selected_row_color,
            show_clear=show_clear,
            label=label,
            parent=parent,
            tag=self.tag,
            user_data=user_data,
        )

    # === Callbacks =====================================================

    def _add_item(self, done: Callable[[HIRCNode | int], None]) -> None:
        done(0)

    def _create_row(self, node: HIRCNode | int, idx: int) -> None:
        from .select_node import add_select_node

        add_select_node(
            self._bnk,
            None,
            self._on_node_selected,
            default=node,
            get_node_details=self._get_node_details,
            jump_to=self._jump_to,
            create_new=self._create_new,
            node_type=self._node_type,
            node_filter=self._node_filter,
            extra_query=self._extra_query,
            user_data=idx,
        )

    def _on_node_selected(self, sender: str, node: HIRCNode | int, idx: int) -> None:
        self._table._values[idx] = node
        if self._on_value_changed:
            self._on_value_changed(self.tag, self._table._values, self._user_data)

    def _on_add(
        self,
        sender: str,
        info: tuple[int, HIRCNode | int, list[HIRCNode | int]],
        cb_user_data: Any,
    ) -> None:
        if self._on_value_changed:
            self._on_value_changed(self.tag, info[2], self._user_data)

    def _on_remove(
        self,
        sender: str,
        info: tuple[int, HIRCNode | int, list[HIRCNode | int]],
        cb_user_data: Any,
    ) -> None:
        if self._on_value_changed:
            self._on_value_changed(self.tag, info[2], self._user_data)

    def _on_select(
        self,
        sender: str,
        info: tuple[int, HIRCNode | int, list[HIRCNode | int]],
        cb_user_data: Any,
    ) -> None:
        if self._on_select_cb:
            self._on_select_cb(self.tag, info[1], self._user_data)

    # === Public ========================================================

    @property
    def nodes(self) -> list[HIRCNode | int]:
        return self._table.items

    @nodes.setter
    def nodes(self, items: list[HIRCNode | int]) -> None:
        self._table.items = items

    def select(self, index: int) -> None:
        self._table.select(index)

    def append(self, node: HIRCNode | int, *, fire_callbacks: bool = False) -> None:
        self._table.append(node, fire_callbacks=fire_callbacks)

    def remove(self, idx: int, *, fire_callbacks: bool = False) -> None:
        self._table.remove(idx, fire_callbacks=fire_callbacks)

    def clear(self, *, fire_callbacks: bool = False) -> None:
        self._table.clear(fire_callbacks=fire_callbacks)
