from typing import Any
from pathlib import Path
import shutil
from dearpygui import dearpygui as dpg

from yonder import Soundbank
from yonder.util import logger
from yonder.enums import SourceType
from yonder.wem import wem2wav
from yonder.gui import style
from yonder.gui.helpers import exec_file_native, get_sound_path
from yonder.gui.localization import µ
from yonder.gui.config import get_config
from yonder.gui.widgets import DpgItem, add_generic_widget, loading_indicator, yay


class export_sounds_dialog(DpgItem):
    def __init__(
        self,
        *,
        title: str = "Export Soundbank Sounds",
        tag: str = None,
    ) -> str:
        super().__init__(tag)

        self._bnk: Soundbank = None
        self._output_dir: Path = None

        self._build(title)

    def _on_soundbank_selected(self, sender: str, path: Path, user_data: Any) -> None:
        try:
            self._bnk = Soundbank.load(path)
        except Exception as e:
            self.show_message(str(e))

    def _on_outputdir_selected(self, sender: str, path: Path, user_data: Any) -> None:
        self._output_dir = path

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
        if not self._bnk:
            self.show_message(µ("No soundbank loaded", "msg"))
            return

        if not self._output_dir or not self._output_dir.is_dir():
            self.show_message(µ("Invalid output directory", "msg"))
            return

        self.show_message()
        export_full = dpg.get_value(self._t("export_full"))
        convert_to_wav = dpg.get_value(self._t("convert_to_wav"))

        with loading_indicator(µ("Converting...", "loading")):
            config = get_config()
            sources = list(self._bnk.sound_sources())
            if export_full:
                wems = []
                for wid, st in sources:
                    if st == SourceType.Embedded:
                        path = self._bnk.bnk_dir / f"{wid}.wem"
                    else:
                        path = get_sound_path(self._bnk, wid, SourceType.Streaming)

                    if path and path.is_file():
                        wems.append(path)
            else:
                wems = [self._bnk.bnk_dir / f"{w}.wem" for w, _ in sources]

            if convert_to_wav:
                try:
                    vgmstream = config.locate_vgmstream()
                except ValueError as e:
                    self.show_message(str(e))
                    return

                done = wem2wav(vgmstream, wems, self._output_dir)
            else:
                done = []
                for w in wems:
                    try:
                        ret = shutil.copy(w, self._output_dir)
                        done.append(Path(ret))
                    except Exception as e:
                        logger.error(f"Failed to copy {w}: {e}")

            okay = len([p for p in done if p and p.is_file()])
            # Sounds that could not be found count as failed, too
            missing = len(sources) - okay

        exec_file_native(self._output_dir)

        if missing > 0:
            # Keep the dialog open so the result can be seen
            self.show_message(
                µ("Exported {okay}, {missing} failed", "msg").format(
                    okay=okay, missing=missing
                ),
                color=style.yellow,
            )
            return

        logger.info("All sounds exported")
        dpg.delete_item(self.tag)
        yay()

    def _build(self, title: str) -> None:
        with dpg.window(
            label=title,
            width=400,
            height=400,
            autosize=True,
            no_saved_settings=True,
            tag=self.tag,
            on_close=lambda: dpg.delete_item(window),
        ) as window:
            add_generic_widget(
                Path,
                "Soundbank",
                self._on_soundbank_selected,
                filetypes={
                    µ("Soundbanks (.bnk, .json)", "filetypes"): [
                        "*.bnk",
                        "*.json",
                    ]
                },
            )
            add_generic_widget(
                Path,
                µ("Output folder"),
                self._on_outputdir_selected,
                file_mode="folder",
                tag=self._t("output_dir"),
            )

            dpg.add_spacer(height=5)

            dpg.add_checkbox(
                label=µ("Export full sounds for streamed"),
                default_value=True,
                tag=self._t("export_full"),
            )
            dpg.add_checkbox(
                label=µ("Convert to wav"),
                default_value=True,
                tag=self._t("convert_to_wav"),
            )

            dpg.add_separator()
            dpg.add_spacer(height=2)
            dpg.add_text(show=False, tag=self._t("notification"), color=style.red)

            with dpg.group(horizontal=True):
                dpg.add_button(
                    label=µ("Yoink!", "button"),
                    callback=self._on_okay,
                    tag=self._t("button_okay"),
                )
