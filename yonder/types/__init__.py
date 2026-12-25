from .action import Action
from .actor_mixer import ActorMixer
from .attenuation import Attenuation
from .audio_device import AudioDevice
from .aux_bus import AuxiliaryBus
from .bus import Bus
from .dialog_event import DialogueEvent
from .event import Event
from .effect import EffectCustom, EffectShareSet
from .hirc_node import HIRCNode
from .layer_container import LayerContainer
from .lfo_modulator import LFOModulator
from .mixins import DataNode, PropertyMixin
from .music_random_sequence_container import (
    MusicRandomSequenceContainer,
    PlaylistTreeItem,
)
from .music_segment import MusicSegment
from .music_switch_container import MusicSwitchContainer
from .music_track import MusicTrack
from .random_sequence_container import RandomSequenceContainer
from .sound import Sound
from .state import State
from .sections import (
    Section,
    BKHDSection,
    DATASection,
    DIDXSection,
    ENVSSection,
    HIRCSection,
    INITSection,
    PLATSection,
    STIDSection,
    STMGSection,
)
from .switch_container import SwitchContainer
from .time_modulator import TimeModulator
from .soundbank import Soundbank
from .unknown import UnknownObject

# Node types are only known once all of them have been imported
NODE_TYPE_MAP: dict[int, type[HIRCNode]] = {
    cls.body_type: cls for cls in HIRCNode.__subclasses__() if cls is not UnknownObject
}
