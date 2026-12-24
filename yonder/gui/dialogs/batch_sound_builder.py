from typing import Any, Callable
import re
from pathlib import Path
from dataclasses import dataclass, field
import webbrowser
from dearpygui import dearpygui as dpg

from yonder import Soundbank, Hash
from yonder.convenience import create_simple_sound_rsc
from yonder.types import Event, ActorMixer
from yonder.enums import PropID, RandomMode, PlaybackMode, SoundType
from yonder.util import logger
from yonder.wem import wav2wem
from yonder.gui import style
from yonder.gui.helpers import dpg_section
from yonder.gui.localization import µ
from yonder.gui.config import get_config
from yonder.gui.widgets import (
    DpgItem,
    add_widget_table,
    add_properties_table,
    add_player_table_compact,
    add_select_actormixer,
    add_paragraphs,
    loading_indicator,
    yay,
)
from .file_dialog import open_multiple_dialog


@dataclass
class BatchGroup:
    name: str = None
    actormixer: int = 0
    layers: list[int] = field(default_factory=list)
    soundtype: SoundType = SoundType.Sfx
    playback_mode: PlaybackMode = PlaybackMode.Random
    random_mode: RandomMode = RandomMode.Standard
    properties: dict[PropID, float] = field(default_factory=dict)
    soundfiles: list[Path] = field(default_factory=list)


class create_batch_sound_builder_dialog(DpgItem):
    def __init__(
        self,
        bnk: Soundbank,
        callback: Callable[[list[tuple[Event, Event]]], None],
        default_value: list[BatchGroup] = None,
        *,
        title: str = "Batch Sound Builder",
        tag: str = None,
    ):
        super().__init__(tag)

        self._bnk = bnk
        self._callback = callback
        self._groups: list[BatchGroup] = []
        self._selected_group: int = 0
        self._actormixers: list[ActorMixer] = list(bnk.query(node_type=ActorMixer))
        self._title = title

        self._w_groups: add_widget_table = None
        self._w_actormixer: add_select_actormixer = None
        self._w_soundfiles: add_player_table_compact = None
        self._w_properties: add_properties_table = None

        if default_value:
            self._groups = default_value
        else:
            self._groups.append(BatchGroup(self._new_group_name()))

        self._build()
        self.select_group(0)
        self._w_groups.select(0)

    # === Helpers =====================

    def _soundtype_choice_to_enum(self, choice: str) -> SoundType:
        val = re.findall(r"\((\w)\)", choice)[0]
        return SoundType(val)

    def _bank_base_id(self, default: str = "000000000") -> str:
        if self._bnk.name:
            parts = re.split(r"c(?=\d{4})", self._bnk.name)
            if parts[0] != self._bnk.name:
                base_id = int(parts[-1]) * 10**6
                return f"{base_id:09}"

        return default

    def _new_group_name(self, group_idx: int = None) -> str:
        if group_idx is None:
            group_idx = len(self._groups)

        base_id = int(self._bank_base_id())
        step = dpg.get_value(self._t("bulk/step"))
        if not step:
            step = 10000

        gid = base_id + step * (group_idx + 1)
        return f"{gid:09}"

    def _make_name(self, prefix: str, soundtype: SoundType, name: Hash) -> str:
        ret = (prefix or "") + soundtype.value

        if isinstance(name, str) and name.isnumeric():
            name = int(name)

        if isinstance(name, int):
            name = f"{name:09d}"

        return ret + name

    def _make_setter(
        self, key: str, transformer: Callable[[Any], Any] = None
    ) -> Callable:
        def setter(sender: str, val: Any, user_data: Any) -> None:
            if transformer:
                val = transformer(val)
            setattr(self._groups[self._selected_group], key, val)

        return setter

    # === Value Updates ===============

    def _on_soundtype_changed(self, sender: str, choice: str, user_data: Any) -> None:
        g = self._groups[self._selected_group]
        g.soundtype = self._soundtype_choice_to_enum(choice)

        old_name = dpg.get_value(self._t("name"))
        if re.match(rf"[{SoundType.values()}]\d+", old_name):
            new_name = g.soundtype.value + old_name[1:]
            dpg.set_value(self._t("name"), new_name)

    def _on_name_changed(self, sender: str, name: str, user_data: Any) -> None:
        g = self._groups[self._selected_group]

        # If the name starts with a sound-type letter, parse and strip it
        if re.match(rf"[{SoundType.values()}]\d+", name):
            g.soundtype = SoundType(name[0])
            dpg.set_value(self._t("soundtype"), str(g.soundtype))
            name = name[1:]

        name = name.strip()

        if not name.isnumeric():
            self.show_message(
                µ("Name has non-standard format", "msg"),
                color=style.yellow,
            )
        else:
            self.show_message()

        g.name = name
        self._w_groups.refresh()

    def _on_group_removed(self, idx: int) -> None:
        del self._groups[idx]

        if not self._groups:
            # The editor always needs a group to work on
            group = BatchGroup(self._new_group_name())
            self._groups.append(group)
            self._w_groups.append(group)

        selected = self._selected_group
        if idx < selected or selected >= len(self._groups):
            selected -= 1

        self.select_group(selected)
        self._w_groups.select(selected)

    def _on_track_added(self, track: Path) -> None:
        g = self._groups[self._selected_group]
        g.soundfiles.append(track)
        g.layers.append(len(g.layers))
        self._w_groups.refresh()
        self._refresh_layers_table()

    def _on_track_removed(self, idx: int, path: Path) -> None:
        g = self._groups[self._selected_group]
        if path is None:
            # The table was cleared
            g.soundfiles.clear()
            g.layers.clear()
            self._w_groups.refresh()
            self._refresh_layers_table()
            return

        del g.soundfiles[idx]
        del g.layers[idx]

        # Condense the remaining layer ids to 0..n-1. Sounds may share a layer,
        # so the ids are unrelated to the index of the removed sound.
        layer_ids = {layer: i for i, layer in enumerate(sorted(set(g.layers)))}
        g.layers = [layer_ids[layer] for layer in g.layers]

        self._w_groups.refresh()
        self._refresh_layers_table()

    def _on_track_selected(self, idx: int) -> None:
        g = self._groups[self._selected_group]
        table = self._t("layers_table")

        for i in range(len(g.layers)):
            dpg.highlight_table_row(
                table, i, style.muted_purple if i == idx else (0, 0, 0, 0)
            )

    def _refresh_layers_table(self) -> None:
        table = self._t("layers_table")
        dpg.delete_item(table, children_only=True, slot=0)
        dpg.delete_item(table, children_only=True, slot=1)

        g = self._groups[self._selected_group]

        # First column
        dpg.add_table_column(init_width_or_weight=70, parent=table)

        # One column per layer
        for layer in range(len(g.soundfiles)):
            dpg.add_table_column(
                label=µ("Layer {idx}").format(idx=layer),
                angled_header=True,
                width_fixed=True,
                init_width_or_weight=30,
                parent=table,
                tag=self._t(f"layer_col_{layer}"),
            )

        # One row per soundfile
        for item_idx, layer in enumerate(g.layers):
            with dpg.table_row(parent=table, tag=self._t(f"layer_row_{item_idx}")):
                path = g.soundfiles[item_idx]
                dpg.add_text(path.stem)

                for col_idx in range(len(g.soundfiles)):
                    dpg.add_checkbox(
                        default_value=(col_idx == layer),
                        callback=self._on_layer_assignment_changed,
                        user_data=(item_idx, col_idx),
                    )

    def _on_layer_assignment_changed(
        self, sender: str, selected: bool, info: tuple[int, int]
    ) -> None:
        if not selected:
            # Disallow unselecting
            dpg.set_value(sender, True)
            return

        item_idx, selected_idx = info
        g = self._groups[self._selected_group]
        g.layers[item_idx] = selected_idx

        # Update the checkboxes
        checkboxes = dpg.get_item_children(self._t(f"layer_row_{item_idx}"), slot=1)[1:]

        for idx, item in enumerate(checkboxes):
            dpg.set_value(item, idx == selected_idx)

    # === Table Management ===============

    def _group_to_row(self, group: BatchGroup, idx: int) -> None:
        name = f"{group.soundtype.value}{group.name or '?'}"
        file_count = len(group.soundfiles)
        # Show name and a brief file count hint
        dpg.add_text(name)
        dpg.add_text(
            f"({file_count})",
            color=style.light_grey if file_count else style.red,
        )

    def select_group(self, idx: int) -> None:
        self._selected_group = idx
        g = self._groups[idx]

        dpg.set_value(
            self._t("group_label"),
            µ("Group {idx}: {name}").format(idx=idx, name=g.name),
        )
        dpg.set_value(self._t("name"), g.name or "")
        dpg.set_value(self._t("soundtype"), str(g.soundtype))
        dpg.set_value(self._t("playback_mode"), str(g.playback_mode))
        dpg.set_value(self._t("random_mode"), str(g.random_mode))

        self._w_actormixer.selected_node = g.actormixer
        self._w_properties.properties = g.properties
        self._w_soundfiles.audiofiles = g.soundfiles

        if g.soundfiles:
            self._w_soundfiles.select(0)
        else:
            self._w_soundfiles.select(None)

        self._refresh_layers_table()

    # === Batch Operations ==========

    def _batch_apply_soundtype(self) -> None:
        choice = dpg.get_value(self._t("bulk/soundtype"))
        soundtype = self._soundtype_choice_to_enum(choice)
        for g in self._groups:
            g.soundtype = soundtype

        dpg.set_value(self._t("soundtype"), str(soundtype))
        # Refresh the group list so display names update
        self._w_groups.refresh()

    def _batch_groups_from_files(self) -> None:
        start = dpg.get_value(self._t("bulk/start"))
        if not start:
            self.show_message(µ("Start must not be empty"))
            return

        step = dpg.get_value(self._t("bulk/step"))
        if step == 0:
            self.show_message(µ("Step must not be 0"))
            return

        self.show_message()

        ret = open_multiple_dialog(
            title=µ("Select Audio Files"),
            filetypes={
                µ("Audio Files (.wav, .wem)", "filetypes"): ["*.wav", "*.wem"],
                µ("Wave (.wav)", "filetypes"): "*.wav",
                µ("WEM (.wem)", "filetypes"): "*.wem",
            },
        )

        if not ret:
            return

        choice = dpg.get_value(self._t("bulk/soundtype"))
        default_soundtype = self._soundtype_choice_to_enum(choice)
        group_id = abs(int(start))
        detect_filenames = dpg.get_value(self._t("bulk/detect_filenames"))

        for path in ret:
            path = Path(path)

            if detect_filenames:
                m = re.match(rf".*([{SoundType.values()}])(\d{{6,10}}).*", path.stem)
                if m:
                    soundtype = SoundType(m.group(1))
                    name = f"{int(m.group(2)):09}"

                    for g in self._groups:
                        if g.soundtype == soundtype and g.name == name:
                            # Found a group with the same name, append to it
                            if path not in g.soundfiles:
                                g.soundfiles.append(path)
                            break
                    else:
                        # Create a new group based on the filename
                        group = BatchGroup(name, soundtype=soundtype, soundfiles=[path])
                        self._w_groups.append(group)
                        self._groups.append(group)

                    continue

            group = BatchGroup(
                f"{group_id:09}", soundtype=default_soundtype, soundfiles=[path]
            )
            self._w_groups.append(group)
            self._groups.append(group)
            group_id += step

            if group_id < 0:
                group_id = 10_000_000_000 - abs(step)

    # === User Things ===============

    def show_message(self, msg: str = None, color: style.RGBA = style.red) -> None:
        if not msg:
            dpg.hide_item(self._t("notification"))
            return

        dpg.configure_item(
            self._t("notification"),
            default_value=msg,
            color=color,
            show=True,
        )

    def _on_okay(self) -> None:
        if not self._groups:
            self.show_message(µ("No groups defined", "msg"))
            return

        if not self._groups[0].actormixer:
            self.show_message(µ("ActorMixer of first group cannot be empty", "msg"))
            return

        names_seen: set[str] = set()

        # Verify that all groups are valid
        for idx, g in enumerate(self._groups):
            if not g.soundfiles:
                self.show_message(
                    µ("Group {name} has no files", "msg").format(name=g.name)
                )
                return

            if g.name:
                event_name = self._make_name("Play_", g.soundtype, g.name)
                if event_name in self._bnk:
                    self.show_message(
                        µ("Group {name} already exists in soundbank", "msg").format(
                            name=g.name
                        )
                    )
                    return
            else:
                sound_id = int(g.soundfiles[0].stem)
                while True:
                    name = self._make_name("Play_", g.soundtype, sound_id)
                    if name not in self._bnk and name not in names_seen:
                        break
                    sound_id += 1

                g.name = str(sound_id)
                logger.info(f"Group {idx} assigned name {name}")

            if g.name in names_seen:
                self.show_message(
                    µ("Duplicate group {name}", "msg").format(name=g.name)
                )
                return

            names_seen.add(g.name)

        self.show_message()
        with loading_indicator(µ("Working")):
            # Convert wavs to wems
            all_waves = [
                f
                for g in self._groups
                for f in g.soundfiles
                if f.suffix.lower() == ".wav"
            ]
            if all_waves:
                wwise = get_config().locate_wwise()
                converted = wav2wem(wwise, all_waves)
                stem2wem = {w.stem: w for w in converted}
                for g in self._groups:
                    g.soundfiles = [stem2wem.get(f.stem, f) for f in g.soundfiles]

            # Create sound events
            created_pairs: list[tuple[Event, Event]] = []
            for g in self._groups:
                amx = g.actormixer or self._groups[0].actormixer

                (play_evt, stop_evt), _, _ = create_simple_sound_rsc(
                    self._bnk,
                    self._make_name("", g.soundtype, g.name),
                    g.soundfiles,
                    amx,
                    layers=g.layers,
                    playback_mode=g.playback_mode,
                    random_mode=g.random_mode,
                    properties=g.properties,
                )
                created_pairs.append((play_evt, stop_evt))

        if self._callback:
            self._callback(created_pairs)

        logger.info(f"Created {len(created_pairs)} events")
        # Keep the dialog open in case the user wants to have another look at what they did
        dpg.set_item_label(self._t("button_okay"), µ("Yay!"))
        dpg.set_item_callback(
            self._t("button_okay"),
            lambda s, a, u: dpg.delete_item(self.tag),
        )
        yay()

    # === GUI Content =============

    def _build(self):
        with dpg.window(
            label=self._title,
            width=1020,
            height=680,
            autosize=False,
            no_saved_settings=True,
            tag=self.tag,
            on_close=lambda: dpg.delete_item(self.tag),
        ):
            # This lets the contents scale when the window is resized
            with dpg.child_window(
                border=False,
                autosize_x=True,
                auto_resize_y=True,
                height=-130,
            ):
                with dpg.group(horizontal=True):
                    # Left panel: group list + bulk ops
                    with dpg.child_window(
                        width=260, height=510, auto_resize_x=False, autosize_y=True
                    ):
                        dpg_section(µ("Groups"), color=style.muted_teal, spacer=0)
                        self._w_groups = add_widget_table(
                            self._groups,
                            self._group_to_row,
                            new_item=lambda cb: cb(BatchGroup(self._new_group_name())),
                            on_add=lambda s, a, u: self._groups.append(a[1]),
                            on_remove=lambda s, a, u: self._on_group_removed(a[0]),
                            on_select=lambda s, a, u: self.select_group(a[0]),
                            selected_row_color=style.muted_ocean,
                            height=300,
                            add_item_label=µ("Add Group"),
                            columns=[µ("Name"), µ("Files")],
                            header_row=True,
                        )

                        dpg.add_separator()
                        dpg.add_spacer(height=2)

                        dpg.add_combo(
                            [str(st) for st in SoundType],
                            label=µ("Type"),
                            default_value=str(SoundType.Sfx),
                            tag=self._t("bulk/soundtype"),
                            width=180,
                        )
                        dpg.add_input_text(
                            label=µ("Start"),
                            default_value="000000000",
                            decimal=True,
                            width=180,
                            tag=self._t("bulk/start"),
                        )
                        dpg.add_input_int(
                            label=µ("Step"),
                            default_value=100,
                            width=180,
                            tag=self._t("bulk/step"),
                        )

                        dpg.add_checkbox(
                            label=µ("Detect group names"),
                            default_value=True,
                            tag=self._t("bulk/detect_filenames"),
                        )
                        with dpg.tooltip(dpg.last_item()):
                            dpg.add_text(µ("Recognizes filenames like s100200300_bang"))

                        dpg.add_button(
                            label=µ("Groups from Files", "button"),
                            callback=self._batch_groups_from_files,
                            tag=self._t("groups_from_files"),
                        )

                    # Right panel: per-group settings
                    with dpg.child_window(
                        width=-1,
                        height=510,
                        autosize_y=True,
                    ):
                        dpg_section(
                            "",
                            color=style.muted_purple,
                            spacer=0,
                            tag=self._t("group_label"),
                        )

                        # Name + type on one row
                        with dpg.group(horizontal=True):
                            dpg.add_combo(
                                [str(st) for st in SoundType],
                                default_value=str(SoundType.Sfx),
                                callback=self._on_soundtype_changed,
                                tag=self._t("soundtype"),
                                width=120,
                            )
                            dpg.add_input_text(
                                label=µ("Name"),
                                hint=µ("Leave empty to generate from first audio file"),
                                callback=self._on_name_changed,
                                tag=self._t("name"),
                                width=192,
                            )

                        dpg.add_spacer(height=4)

                        from yonder.gui.widgets.select_node import add_select_actormixer

                        self._w_actormixer = add_select_actormixer(
                            self._bnk,
                            "ActorMixer",
                            self._make_setter("actormixer", lambda info: info.nid),
                            tag=self._t("actormixer"),
                        )

                        dpg.add_combo(
                            [p.name for p in PlaybackMode],
                            label=µ("Playback Mode"),
                            callback=self._make_setter(
                                "playback_mode", lambda v: PlaybackMode[v]
                            ),
                            tag=self._t("playback_mode"),
                            width=160,
                        )
                        dpg.add_combo(
                            [r.name for r in RandomMode],
                            label=µ("Random Mode"),
                            callback=self._make_setter(
                                "random_mode", lambda v: RandomMode[v]
                            ),
                            tag=self._t("random_mode"),
                            width=160,
                        )

                        dpg.add_spacer(height=4)

                        with dpg.tree_node(label=µ("Properties")):
                            self._w_properties = add_properties_table(
                                {},
                                self._make_setter("properties"),
                                label=None,
                                tag=self._t("properties"),
                            )

                        with dpg.tree_node(label=µ("Layers")):
                            dpg.add_table(
                                header_row=True,
                                no_pad_innerX=True,
                                scrollX=False,
                                scrollY=False,
                                policy=dpg.mvTable_SizingFixedFit,
                                tag=self._t("layers_table"),
                            )

                        dpg.add_spacer(height=4)

                        self._w_soundfiles = add_player_table_compact(
                            [],
                            label=µ("Sound Files"),
                            on_add=lambda s, a, u: self._on_track_added(a[1]),
                            on_remove=lambda s, a, u: self._on_track_removed(
                                a[0], a[1]
                            ),
                            on_select=lambda s, a, u: self._on_track_selected(a[0]),
                            add_item_label=µ("+ Add Sounds"),
                            selected_row_color=style.muted_purple,
                            show_clear=True,
                        )

            dpg.add_separator()
            add_paragraphs(
                µ(
                    """\
                        - Quickly build many simple sounds
                        - Each group will have a play/stop event
                        - Will use ActorMixer of first group if not specified
                    """,
                    "tips",
                ),
                color=style.light_blue,
            )

            dpg.add_separator()
            dpg.add_spacer(height=2)
            dpg.add_text(show=False, tag=self._t("notification"), color=style.red)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=µ("For the Horde!", "button"),
                    callback=self._on_okay,
                    tag=self._t("button_okay"),
                )
                dpg.add_button(
                    label="?",
                    callback=lambda s, a, u: webbrowser.open(u),
                    user_data="https://ndahn.github.io/yonder/tools/batch_sound_builder/",
                )
                with dpg.tooltip(dpg.last_item()):
                    dpg.add_text(
                        "https://ndahn.github.io/yonder/tools/batch_sound_builder/"
                    )

    @property
    def groups(self) -> list[BatchGroup]:
        return self._groups

    @groups.setter
    def groups(self, value: list[BatchGroup]):
        self._groups = value
