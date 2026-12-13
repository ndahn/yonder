from __future__ import annotations
from typing import Callable
import atexit
import time

# If there is no official wheel yet:
# pip install -i https://test.pypi.org/simple/ pyo
import pyo

from yonder.types import HIRCNode, Sound, MusicTrack
from yonder.util import logger
from .audio_server import acquire_server
from .audiomath import db_to_amp
from .equalizer import Equalizer
from .play_context import PlayContext


class HIRCPlayer:
    def __init__(
        self,
        entrypoint: HIRCNode,
        context: PlayContext,
        on_finished: Callable[[], None] = None,
    ):
        # TODO need to include the AMX uptree

        self.entrypoint = entrypoint
        self.context = context
        self._voice_gains: dict[int, float] = {}
        self._playing = False
        self._play_epoch = 0
        self._on_finished: Callable[[], None] = on_finished

        # Shared with the preview players, see yonder.audio.audio_server
        self._server: pyo.Server = acquire_server()

        self._mixer = pyo.Mixer(outs=1, chnls=2, time=0.05)
        self._equalizer = Equalizer(self._mixer[0])
        self._gate = pyo.SigTo(value=1.0, time=0.05)

        # master chain: mixer -> gate -> dac
        self._master = self._equalizer * self._gate
        self._master.out()

        # Important for proper exit
        atexit.register(self.close)

    def __del__(self):
        try:
            self.close()
        except Exception as e:
            logger.error("Failed to close player", exc_info=e)

    def init_pyo(self) -> None:
        if not self.entrypoint.is_pyo_initialized():
            self.entrypoint.pyo(self.context)

    def close(self) -> None:
        # close is called again by __del__ and atexit, avoid closing twice
        if getattr(self, "_closed", False):
            return

        self._closed = True
        self.stop()

        # When the player is quickly created and disposed this attribute may 
        # not exist yet. This may also happen if the pyo server fails to start, 
        # e.g. due to a missing backend.
        deadline = time.time() + 1.0
        while not hasattr(self, "_master"):
            if time.monotonic() > deadline:
                logger.warning("Player object failed to initialize and may linger")
                break

            time.sleep(0.01)
        
        if hasattr(self, "_master"):
            self._master.stop()

        # The server keeps running, so the nodes always have to wait their
        # grace period out
        self.entrypoint.release_pyo(self.context, wait=True)
        atexit.unregister(self.close)

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def out(self) -> pyo.PyoObject:
        return self._master

    def collect_voices(
        self, start_from: int | HIRCNode = None
    ) -> list[Sound | MusicTrack]:
        if not start_from:
            start_from = self.entrypoint

        bnk = self.context.bank
        if not isinstance(start_from, HIRCNode):
            start_from = bnk.get(start_from)

        if not start_from:
            return []

        sources = []
        todo = [start_from]

        while todo:
            node = todo.pop()

            if not node:
                continue

            if isinstance(node, (Sound, MusicTrack)) and node not in sources:
                sources.append(node)

            for _, ref in node.get_references():
                child = bnk.get(ref)
                if child and child.is_pyo_initialized():
                    todo.append(child)

        return sources

    def set_equalizer(self, values: list[float] = None) -> None:
        self._equalizer.set_values(values)

    def set_master_volume(self, vol: float, time: float = 0.05) -> None:
        self._gate.time = time
        self._gate.value = db_to_amp(vol)

    def set_volume(self, vol: float, node_id: int = None) -> None:
        gain = db_to_amp(vol)
        node: Sound | MusicTrack
        for node in self.collect_voices(node_id):
            state = node.pyo_state()
            if state:
                state.output.master_gain = gain

    def set_muted(self, muted: bool, node_id: int = None) -> None:
        node: Sound | MusicTrack
        for node in self.collect_voices(node_id):
            state = node.pyo_state()
            if not state:
                continue

            voice = state.output
            if muted:
                if voice.master_gain > 0:
                    self._voice_gains[node.id] = voice.master_gain
                    voice.master_gain = 0
            else:
                voice.master_gain = self._voice_gains.get(node.id, 1.0)

    def seek(self, pos: float, relative: bool, node_id: int = None) -> float:
        node: Sound | MusicTrack
        for node in self.collect_voices(node_id):
            state = node.pyo_state()
            if state:
                new_pos = state.output.pos + pos if relative else pos
                state.output.seek(new_pos)

    def play(self, dur: float = 0, delay: float = 0) -> None:
        if self._playing:
            return

        self._playing = True
        node_out = self.entrypoint.pyo(self.context).output
        self.entrypoint.play(self.context)

        # Notice when playback ends on its own. Triggers armed here may outlive
        # this play (e.g. when the user stops early), so the epoch invalidates
        # them instead of letting them finish a later play
        self._play_epoch += 1
        epoch = self._play_epoch

        def on_end(ctx: PlayContext) -> None:
            if epoch == self._play_epoch:
                self._finish()

        self.entrypoint.register_end_trigger(self.context, on_end)

        self._mixer.clear()
        self._mixer.addInput(0, node_out)
        self._mixer.setAmp(0, 0, 1)

    def apply_context(self, ctx: PlayContext = None) -> None:
        if not ctx:
            ctx = self.context

        self.context = ctx
        self.entrypoint.update_playback(ctx)

    def _finish(self) -> None:
        # Stop everything so the next play() starts from a clean slate
        self.stop()

        if self._on_finished:
            self._on_finished()

    def stop(self, wait: float = 0) -> None:
        self._play_epoch += 1
        self.entrypoint.stop(self.context)
        self._playing = False
