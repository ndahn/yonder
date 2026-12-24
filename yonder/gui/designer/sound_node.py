from typing import Any, ClassVar
from pathlib import Path
import wave

from yonder import Soundbank
from yonder.types import HIRCNode, Sound
from yonder.enums import SourceType
from yonder.wem import get_wem_metadata, wav2wem
from yonder.util import get_temp_dir
from yonder.gui import μ, get_config
from yonder.gui.helpers import get_sound_path
from yonder.gui.widgets import add_generic_widget
from yonder.gui.designer.graph_designer_node import GraphDesignerNode


class SoundNode(GraphDesignerNode):
    """A Sound that plays back a short audio sample."""

    node_type: ClassVar[type[HIRCNode]] = Sound
    label: ClassVar[str] = "Sound"
    inputs: ClassVar[tuple[str, ...]] = ("Playback", "Event", "Effect 0")
    outputs: ClassVar[tuple[str, ...]] = ()

    def __init__(
        self,
        bnk: Soundbank,
        nid: str | int = 0,
        *,
        wem_path: Path = None,
    ):
        super().__init__(bnk, nid)

        self.wem_path: Path = wem_path
        self._duration = 0.0

    @classmethod
    def from_node(cls, bnk: Soundbank, node: Sound) -> "SoundNode":
        ret = super().from_node(bnk, node)
        ret._on_wem_path_changed(
            None, get_sound_path(bnk, node.source_id, node.source_type), None
        )
        return ret

    @property
    def duration(self) -> float:
        return self._duration

    def build_body(self) -> None:
        add_generic_widget(
            Path,
            None,
            self._on_wem_path_changed,
            default=self.wem_path,
            filetypes={
                µ("Audio Files (.wav, .wem)", "filetypes"): ["*.wav", "*.wem"],
                µ("Wave (.wav)", "filetypes"): "*.wav",
                µ("WEM (.wem)", "filetypes"): "*.wem",
            },
            filename_only=True,
            width=self.body_width,
            tag=self._wtag("wem_path"),
        )

    def validate(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> str:
        if not self.wem_path:
            return µ("No wem selected")

        if "Playback" not in input_map:
            return µ("Playback not connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> Sound:
        # TODO effects
        parent = input_map.get("Playback", 0)

        wem = self.wem_path
        if wem.suffix == ".wav":
            wem = wav2wem(get_config().locate_wwise(), wem, get_temp_dir())[0]

        # Wems are renamed to their source ID when added
        wem = bnk.add_wem(wem, SourceType.Embedded)

        return Sound.new(
            self.node_id(),
            wem,
            SourceType.Embedded,
            props=self.properties,
            parent=parent,
        )

    # === DPG callbacks =================================================

    def _on_wem_path_changed(self, sender: str, wem_path: Path, user_data: Any) -> None:
        self.wem_path = wem_path

        if wem_path:
            if wem_path.suffix == ".wem":
                self._duration = get_wem_metadata(wem_path)["duration"]
            else:
                with wave.open(wem_path) as f:
                    self._duration = f.getnframes() / f.getframerate()
