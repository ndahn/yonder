from typing import Callable
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.hash import fnv_1a
from yonder.types import Event
from yonder.gui import style
from yonder.gui.localization import µ
from yonder.gui.widgets import DpgItem


def _event_id(name: str) -> int:
    # Like calc_hash, which also records the name and shouldn't while typing
    if name.startswith("#") and name[1:].isdigit():
        return int(name[1:])

    return fnv_1a(name)


class paste_events_dialog(DpgItem):
    """Pick the names of pasted events before they are added to a soundbank.

    Events are posted by name and their IDs are the hashes of their names, so
    unlike other nodes they can't simply get a new ID. Every name has to be
    free before the events can be pasted.

    Parameters
    ----------
    bnk : Soundbank
        The soundbank the events are pasted into.
    events : list[Event]
        The pasted events, with the names they were copied with.
    callback : callable
        Called as ``callback(names)`` with the new name of each event, keyed by
        the event's original ID. Unnamed events may also get an ID like "#123".
    """

    def __init__(
        self,
        bnk: Soundbank,
        events: list[Event],
        callback: Callable[[dict[int, str]], None],
        *,
        title: str = "Paste Events",
        tag: str = None,
    ) -> None:
        super().__init__(tag)

        self._bnk = bnk
        self._callback = callback
        self._names: dict[int, str] = {e.id: e.get_name(f"#{e.id}") for e in events}

        self._build(title)
        self._check_names()

    def _build(self, title: str) -> None:
        with dpg.window(
            label=title,
            width=560,
            height=400,
            no_saved_settings=True,
            tag=self.tag,
            on_close=lambda: dpg.delete_item(self.tag),
        ):
            dpg.add_text(µ("Events are posted by name, so each one needs a free name."))

            with dpg.group(horizontal=True):
                dpg.add_input_text(hint=µ("Replace"), width=150, tag=self._t("find"))
                dpg.add_input_text(hint=µ("With"), width=150, tag=self._t("replace"))
                dpg.add_button(
                    label=µ("Replace in all names", "button"),
                    callback=self._on_replace,
                )

            with dpg.table(
                header_row=True,
                borders_innerH=True,
                policy=dpg.mvTable_SizingStretchProp,
                scrollY=True,
                height=-60,
            ):
                dpg.add_table_column(label=µ("Copied"))
                dpg.add_table_column(label=µ("New name"))
                dpg.add_table_column(label=µ("Status"), width_fixed=True)

                for eid, name in self._names.items():
                    with dpg.table_row():
                        dpg.add_text(name)
                        dpg.add_input_text(
                            default_value=name,
                            width=-1,
                            callback=self._on_name_changed,
                            user_data=eid,
                            tag=self._t(f"name_{eid}"),
                        )
                        dpg.add_text(tag=self._t(f"status_{eid}"))

            dpg.add_text(show=False, tag=self._t("notification"), color=style.red)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=µ("Paste", "button"),
                    callback=self._on_okay,
                    tag=self._t("button_okay"),
                )
                dpg.add_button(
                    label=µ("Cancel", "button"),
                    callback=lambda: dpg.delete_item(self.tag),
                )

    # === Helpers =======================================================

    def _check_names(self) -> int:
        """Show the status of every name, returns how many are not usable."""
        ids = [_event_id(name.strip()) for name in self._names.values()]
        problems = 0

        for (eid, name), new_id in zip(self._names.items(), ids):
            if not name.strip():
                status = µ("Not set")
            elif new_id in self._bnk:
                status = µ("Taken")
            elif ids.count(new_id) > 1:
                status = µ("Used twice")
            else:
                status = None

            problems += status is not None
            dpg.configure_item(
                self._t(f"status_{eid}"),
                default_value=status or µ("OK"),
                color=style.red if status else style.green,
            )

        if problems:
            dpg.configure_item(
                self._t("notification"),
                default_value=µ("{num} names still have to be changed", "msg").format(
                    num=problems
                ),
                show=True,
            )
        else:
            dpg.hide_item(self._t("notification"))

        return problems

    # === DPG callbacks =================================================

    def _on_name_changed(self, sender: str, name: str, eid: int) -> None:
        self._names[eid] = name
        self._check_names()

    def _on_replace(self) -> None:
        find = dpg.get_value(self._t("find"))
        if not find:
            return

        replace = dpg.get_value(self._t("replace"))
        for eid, name in self._names.items():
            self._names[eid] = name.replace(find, replace)
            dpg.set_value(self._t(f"name_{eid}"), self._names[eid])

        self._check_names()

    def _on_okay(self) -> None:
        if self._check_names():
            return

        names = {eid: name.strip() for eid, name in self._names.items()}
        dpg.delete_item(self.tag)
        self._callback(names)
