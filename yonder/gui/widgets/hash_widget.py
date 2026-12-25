from typing import Any, Callable
from dearpygui import dearpygui as dpg

from yonder.hash import calc_hash, lookup_name, Hash
from yonder.gui.helpers import estimate_drawn_text_size
from .dpg_item import DpgItem


class add_hash_widget(DpgItem):
    """A paired hash/string input widget for Dear PyGui.

    Displays an integer hash field and a human-readable name field side by
    side (horizontal) or stacked (vertical). Edits to either field are
    reflected in the other via ``calc_hash`` / ``lookup_name``.

    Parameters
    ----------
    default_value : int
        Initial hash value shown in the hash field.
    on_hash_changed : callable, optional
        Called as ``on_hash_changed(tag, (hash_int, name_str), user_data)``
        whenever either field changes.
    initial_string : str, optional
        If given, pre-fills the string field and skips the initial
        ``lookup_name`` call.
    horizontal : bool
        Layout fields side-by-side when True, stacked when False.
    allow_edit_hash : bool
        Whether the hash input field is editable.
    allow_edit_name : bool
        Whether the string input field is editable.
    string_label : str
        DPG label for the string field. Not shown in horizontal mode.
    hash_label : str
        DPG label for the hash field.
    width : int
        Total pixel width allocated to the widget.
    parent : int or str
        DPG parent item.
    tag : int or str
        Explicit tag; auto-generated if 0.
    user_data : any
        Passed through to ``on_hash_changed``.
    """

    def __init__(
        self,
        default_value: Hash | str = 0,
        on_hash_changed: Callable[[str, tuple[Hash, str], Any], None] = None,
        *,
        initial_string: str = None,
        overrides: dict[int, str] = None,
        horizontal: bool = True,
        allow_edit_hash: bool = True,
        allow_edit_name: bool = True,
        string_label: str = "String",
        hash_label: str = "Hash",
        hex: bool = False,
        width: int = 280,
        parent: str = 0,
        tag: str = 0,
        user_data: Any = None,
    ) -> None:
        super().__init__(tag)

        self._on_hash_changed = on_hash_changed
        self._user_data = user_data
        self._overrides = overrides or {}

        if not isinstance(default_value, int):
            default_value = calc_hash(default_value)

        self._build(
            default_value,
            initial_string,
            horizontal,
            allow_edit_hash,
            allow_edit_name,
            string_label or "",
            hash_label or "",
            width,
            parent,
        )
        self.set_hex(hex)

        if initial_string is None:
            self._update_string(default_value)

    # === Build =================

    def _build(
        self,
        default_value: Hash,
        initial_string: str,
        horizontal: bool,
        allow_edit_hash: bool,
        allow_edit_name: bool,
        string_label: str,
        hash_label: str,
        width: int,
        parent: str,
    ) -> None:
        tag = self._tag

        if horizontal:
            half = abs(width) / 2 if width not in (0, -1) else 100
            with dpg.group(horizontal=True, parent=parent, tag=tag):
                dpg.add_input_text(
                    default_value=str(default_value),
                    decimal=True,
                    no_spaces=True,
                    readonly=not allow_edit_hash,
                    enabled=allow_edit_hash,
                    width=half,
                    callback=self._on_hash_update,
                    tag=self._t("hash"),
                )
                dpg.add_input_text(
                    default_value=initial_string,
                    label=hash_label,
                    readonly=not allow_edit_name,
                    enabled=allow_edit_name,
                    width=half,
                    callback=self._on_string_update,
                    tag=self._t("string"),
                )
        else:
            field_w = width
            if width == -1:
                txt_w, _ = estimate_drawn_text_size(
                    max(len(string_label), len(hash_label))
                )
                field_w = 300 - txt_w

            with dpg.group(tag=tag, parent=parent, width=field_w):
                dpg.add_input_text(
                    default_value=initial_string,
                    label=string_label,
                    readonly=not allow_edit_name,
                    enabled=allow_edit_name,
                    width=field_w,
                    callback=self._on_string_update,
                    tag=self._t("string"),
                )
                dpg.add_input_text(
                    default_value=str(default_value),
                    decimal=True,
                    label=hash_label,
                    readonly=not allow_edit_hash,
                    enabled=allow_edit_hash,
                    width=field_w,
                    callback=self._on_hash_update,
                    tag=self._t("hash"),
                )

    # === DPG callbacks =================

    def _on_hash_update(self, sender: str, new_value: str, cb_user_data: Any) -> None:
        if not new_value:
            return

        try:
            hash_val = int(new_value, 16) if self.is_hex() else int(new_value)
        except ValueError:
            return

        label = self._update_string(hash_val)
        if self._on_hash_changed:
            self._on_hash_changed(self._tag, (hash_val, label), self._user_data)

    def _update_string(self, hash_val: Hash) -> str:
        if hash_val in self._overrides:
            label = self._overrides[hash_val]
        else:
            label = lookup_name(hash_val, None)

        dpg.set_value(self._t("string"), label or "<?>")
        return label

    def _on_string_update(self, sender: str, label: str, cb_user_data: Any) -> None:
        for key, val in self._overrides.items():
            if label == val:
                h = key
                break
        else:
            h = calc_hash(label)

        hash_val = hex(h)[2:] if self.is_hex() else str(h)
        dpg.set_value(self._t("hash"), hash_val)

        if self._on_hash_changed:
            self._on_hash_changed(self._tag, (h, label), self._user_data)

    # === Public accessors =================

    def set_hex(self, enabled: bool) -> None:
        hash_val = hex(self.hash_value)[2:] if enabled else str(self.hash_value)
        dpg.configure_item(self._t("hash"), decimal=not enabled, hexadecimal=enabled)
        dpg.set_value(self._t("hash"), hash_val)

    def is_hex(self) -> bool:
        return dpg.get_item_configuration(self._t("hash"))["hexadecimal"]

    @property
    def hash_value(self) -> Hash:
        val = dpg.get_value(self._t("hash"))
        return int(val, 16) if self.is_hex() else int(val)

    @hash_value.setter
    def hash_value(self, value: Hash) -> None:
        val = hex(value)[2:] if self.is_hex() else str(value)
        dpg.set_value(self._t("hash"), val)
        self._on_hash_update(None, val, None)

    @property
    def string_value(self) -> str:
        return dpg.get_value(self._t("string"))

    @string_value.setter
    def string_value(self, value: str) -> None:
        dpg.set_value(self._t("string"), value)
        self._on_string_update(None, value, None)

    @property
    def known_value(self) -> str | int:
        s = self.string_value
        if s != "<?>":
            return s

        return self.hash_value
