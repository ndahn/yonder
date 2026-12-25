from typing import Any, ClassVar
from pathlib import Path

from yonder import Soundbank
from yonder.types import HIRCNode, Sound
from yonder.enums import SourceType
from yonder.gui import μ
from yonder.gui.helpers import get_sound_path
from yonder.gui.widgets import add_generic_widget
from yonder.gui.designer.graph_designer_node import (
    GraphDesignerNode,
    add_audio,
    get_audio_duration,
)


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
        self._duration = get_audio_duration(wem_path)
        # The wem of the loaded sound, which is kept unless another one is picked
        self._loaded_path: Path = None

    @classmethod
    def from_node(cls, bnk: Soundbank, node: Sound) -> "SoundNode":
        ret = super().from_node(bnk, node)
        ret._loaded_path = get_sound_path(bnk, node.source_id, node.source_type)
        ret._on_wem_path_changed(None, ret._loaded_path, None)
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
        # A loaded sound keeps its source even if its wem can't be found
        if not self.wem_path and not self.source_id:
            return µ("No wem selected")

        if self._playback_missing(input_map):
            return µ("Playback not connected")

        return super().validate(bnk, input_map, output_map)

    def make_node(
        self, bnk: Soundbank, input_map: dict[str, int], output_map: dict[str, int]
    ) -> Sound:
        # TODO effects
        return Sound.new(
            self.node_id(),
            add_audio(bnk, self.wem_path, SourceType.Embedded),
            SourceType.Embedded,
            props=self.properties,
            parent=input_map.get("Playback", 0),
        )

    def update_node(
        self,
        bnk: Soundbank,
        node: Sound,
        input_map: dict[str, int],
        output_map: dict[str, int],
    ) -> list[HIRCNode]:
        ret = super().update_node(bnk, node, input_map, output_map)

        if self.wem_path and self.wem_path != self._loaded_path:
            # The prefetch snippet of the old wem doesn't fit the new one
            source_type = node.source_type
            if source_type == SourceType.PrefetchStreaming:
                source_type = SourceType.Streaming

            wem = add_audio(bnk, self.wem_path, source_type)
            node.set_source_from_wem(wem, source_type)

        return ret

    # === DPG callbacks =================================================

    def _on_wem_path_changed(self, sender: str, wem_path: Path, user_data: Any) -> None:
        self.wem_path = wem_path
        self._duration = get_audio_duration(wem_path)
