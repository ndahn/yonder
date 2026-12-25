from __future__ import annotations
from typing import Any, ClassVar, Callable, TYPE_CHECKING
import time
from enum import Enum
from functools import cache
import networkx as nx
from dataclasses import InitVar, dataclass, field, fields, is_dataclass
import pyo

from yonder.util import logger
from yonder.audio.audio_server import is_running as is_server_running
from yonder.audio.playback_state import PlaybackState
from .mixins.data_node import DataNode
from .serialization import _serialize_value, _deserialize_fields
from .object_id import ObjectId

if TYPE_CHECKING:
    from yonder import Soundbank
    from yonder.audio.play_context import PlayContext


_PLAIN_TYPES = (int, float, str, Enum, type(None))


@cache
def _field_names(cls: type) -> list[str]:
    return [f.name for f in fields(cls)]


@dataclass(slots=True)
class HIRCNodeHeader:
    # These two are just here to make rewwise happy
    body_type: int = 0
    size: int = 0
    id: ObjectId = None

    def to_dict(self) -> dict:
        ser = _serialize_value(self)
        ser.pop("_id", None)
        ser["id"] = self.id.to_dict()
        return ser

    @classmethod
    def from_dict(cls, data: dict) -> HIRCNode:
        return _deserialize_fields(cls, data)


class _FieldMeta(type):
    def __getattr__(cls, name: str) -> Any:
        # getattr/hasattr will not see dataclass fields without defaults
        fields = cls.__dict__.get("__dataclass_fields__", {})
        if name in fields:
            return fields[name]

        raise AttributeError(name)


@dataclass(repr=False, eq=False)
class HIRCNode(DataNode, metaclass=_FieldMeta):
    # Expected to be set on class definition
    body_type: ClassVar[int] = 0
    # Grace on top of the release delay before a waited-on release gives up
    _RELEASE_TIMEOUT: ClassVar[float] = 1.0
    id: InitVar[int]
    _header: HIRCNodeHeader = field(init=False)

    def __post_init__(self, id: int):
        if isinstance(id, dict):
            oid = ObjectId.from_dict(id)
        else:
            oid = ObjectId(id)

        self._header = HIRCNodeHeader(self.body_type, 0, oid)

    @property
    def id(self) -> int:
        return self._header.id.hash

    @id.setter
    def id(self, new_id: int) -> None:
        self._header.id.hash = new_id

    @property
    def name(self) -> str:
        return self._header.id.name

    @name.setter
    def name(self, new_name: str) -> None:
        self._header.id.name = new_name

    @property
    def type_name(self) -> str:
        return type(self).__name__

    @property
    def type_name_short(self) -> str:
        return "".join(s for s in self.type_name if s.isupper())

    @property
    def wwise_link(self) -> str:
        return None

    def get_name(self, default: str = None) -> str:
        if default is None:
            default = f"#{self.id}"

        return self._header.id.get_name(default)

    def to_dict(self) -> dict:
        # rewwise inserts the class name of the node type into the hierarchy
        # (e.g. body: {Sound: ...})
        data = _serialize_value(self)
        trans = {
            **data.pop("_header"),
            "body": {
                self.type_name: {**data},
            },
        }
        return trans

    @classmethod
    def from_dict(cls, data: dict) -> HIRCNode:
        node_type = next(iter(data["body"].keys()))
        header = {
            "body_type": data["body_type"],
            "size": data["size"],
            "id": data["id"],
        }

        # It's much more convenient to store all the header data in a nested dataclass
        # and keep the actual node params at root level, so we have to massage the data
        # rewwise spits out a little bit
        trans = {
            "id": next(iter(header["id"].values())),
            "_header": header,
            **data["body"][node_type],
        }

        if cls.__name__ == node_type:
            return _deserialize_fields(cls, trans)

        for sub in cls.__subclasses__():
            if sub.__name__ == node_type:
                return _deserialize_fields(sub, trans)

        from .unknown import UnknownObject

        return UnknownObject.from_dict(trans, node_type)

    def get_references(self) -> list[tuple[str, int]]:
        ret = []

        def delve(obj: Any, path: str) -> None:
            # Use get_references() only on objects other than self
            if (
                obj is not self
                and hasattr(obj, "get_references")
                and callable(obj.get_references)
            ):
                for key, val in obj.get_references():
                    if isinstance(val, int) and val > 0:
                        ret.append((f"{path}/{key}", val))

                # Only this function is recursive, others can be shallow,
                # so we shouldn't return just yet

            # Plain values can't hold references, skipping them early saves a lot of time
            if is_dataclass(obj):
                for name in _field_names(type(obj)):
                    val = getattr(obj, name)
                    if not isinstance(val, _PLAIN_TYPES):
                        delve(val, f"{path}/{name}")
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    if not isinstance(item, _PLAIN_TYPES):
                        delve(item, f"{path}:{i}")
            elif isinstance(obj, dict):
                for key, val in obj.items():
                    if not isinstance(val, _PLAIN_TYPES):
                        delve(val, f"{path}/{key}")

        delve(self, "")
        return ret

    def pyo(self, ctx: PlayContext) -> PlaybackState:
        # TODO the repetitive merging seems unwarranted, maybe only do it in
        # update_playback and return the stored context from PyoState instead?
        ctx = ctx.merge(self)

        my_pyo = getattr(self, "_pyo", None)
        if my_pyo is None:
            my_pyo = PlaybackState(ctx)
            my_pyo.output = self._build_pyo(my_pyo)
            self._pyo = my_pyo

        my_pyo.ctx = ctx
        return my_pyo

    def is_pyo_initialized(self) -> bool:
        return hasattr(self, "_pyo")

    def pyo_state(self) -> PlaybackState | None:
        """Return this node's playback state without merging a context or initializing the audio backend. Prefer this over `pyo` for read-only access, since `pyo` overwrites the stored context with a fresh merge of whatever context is passed in."""
        return getattr(self, "_pyo", None)

    def release_pyo(
        self, ctx: PlayContext, delay: float = 0.1, wait: bool = False
    ) -> bool:
        """Release all pyo objects created by this node, if any.

        With a positive delay this happens asynchronously after that many seconds, giving pyo enough time to finish processing the object. A delay of 0 releases synchronously, which is required when the server is stopped or about to stop, since the scheduled callback would never fire.

        Pass `wait` to make a delayed release synchronous anyway: the call then returns only once the objects are really gone.

        Returns
        -------
        bool
            Whether the objects are gone by the time this returns. Always True for a synchronous release, and False only if a waited-on release timed out, which means the server never ran the callback.
        """
        if hasattr(self, "_release_cb"):
            logger.warning(f"Double free of {self}")
            return

        if not self.is_pyo_initialized():
            # No need to go deeper, large trees like a MusicSwitchContainer can take a long time
            # to traverse entirely
            return

        def release():
            nonlocal ctx

            # Don't merge, just forward
            self.stop(ctx)

            if hasattr(self, "_pyo"):
                delattr(self, "_pyo")

            # Don't call pyo() here to avoid reinitializing the audio backend
            ctx = ctx.merge(self)
            for _, ref in self.get_references():
                node = ctx.bank.get(ref)
                if node:
                    # Don't forward the delay
                    node.release_pyo(ctx, 0)

            if hasattr(self, "_release_cb"):
                del self._release_cb

        # Nothing can be mid-processing without a running server, so there is
        # nothing to wait for
        if delay <= 0 or not is_server_running():
            release()
            return True

        self._release_cb = pyo.CallAfter(release, delay)
        if not wait:
            return False

        # The callback runs on pyo's own thread
        deadline = time.monotonic() + delay + self._RELEASE_TIMEOUT
        while self.is_pyo_initialized():
            if time.monotonic() > deadline:
                logger.warning(
                    f"Timed out waiting for {self} to be released, is the server running?"
                )
                return False

            time.sleep(0.005)

        return True

    def describe_playback_structure(self, bnk: Soundbank) -> nx.DiGraph:
        g = nx.DiGraph()
        if not self.is_playing():
            return g

        todo: list[tuple[HIRCNode, int]] = [(self, 0)]

        while todo:
            node, level = todo.pop()
            g.add_node(
                node.id,
                type=node.type_name,
                level=level,
                output=str(node.pyo_state().output),
            )

            for _, ref in node.get_references():
                child = bnk.get(ref)
                if child and child.is_playing():
                    g.add_edge(node.id, child.id)
                    todo.append((child, level + 1))

        return g

    def _build_pyo(self, my_pyo: PlaybackState) -> pyo.PyoObject:
        """Create any pyo objects this node needs to fulfill its audio functions. If child nodes are involved in playback they should be initialized here by calling `child.pyo(my_pyo.ctx)`.

        This should be implemented by deriving classes. Note that this must always return a valid pyo object. Return `pyo.Sig(0)` if you have nothing to play.

        Parameters
        ----------
        my_pyo: PyoState
            Object for storing pyo objects until they are released and additional data as needed.

        Returns
        -------
        pyo.PyoObject
            Whatever signal this node wants to add into playback. In most cases this will be one of the children's pyo object, possibly with some filters applied.
        """
        return pyo.Sig(0)

    def is_playing(self) -> bool:
        my_pyo = self.pyo_state()
        return my_pyo and my_pyo.playing

    def play(self, ctx: PlayContext) -> None:
        """Initialize this node's audio backend and start playback.

        This should be implemented by deriving classes. The first call in the implementation should always go to `self.pyo` to initialize the backend and retrieve the updated context and pyo objects. The last call should go to `play` on the object's pyo object.

        Parameters
        ----------
        ctx : PlayContext
            The current playback context.
        """
        pass

    def stop(self, ctx: PlayContext) -> None:
        # Callers may pass our own context, merging it again would count our
        # properties twice
        my_pyo = self.pyo_state()
        if my_pyo:
            my_pyo.stop()
            ctx = my_pyo.ctx
        else:
            ctx = ctx.merge(self)

        for _, ref in self.get_references():
            node = ctx.bank.get(ref)
            if node and node.is_pyo_initialized():
                node.stop(ctx)

    def update_playback(self, ctx: PlayContext) -> None:
        """Called when the context changed (properties, rtpcs, states, etc).

        Deriving classes may override this to react to state changes, but should still call `_update_children` to cascade down.

        Parameters
        ----------
        ctx : PlayContext
            The updated playback context.
        """
        # Merge manually to avoid initializing pyo if we don't actually need it
        ctx = ctx.merge(self)
        if self.is_pyo_initialized():
            self._pyo.ctx = ctx

        self._update_children(ctx)

    def _update_children(self, ctx: PlayContext) -> None:
        """Cascade an update to the children that are playing. Unlike `update_playback` this takes our own, already merged context."""
        for _, ref in self.get_references():
            node = ctx.bank.get(ref)
            if node and node.is_pyo_initialized():
                node.update_playback(ctx)

    def register_end_trigger(
        self,
        ctx: PlayContext,
        callback: Callable[[PlayContext], None],
        before: float = 0,
        max_triggers: int = 1,
    ) -> bool:
        """Register a callback to fire when this node's playback ends.

        By default the end triggers of all actively playing children are bundled: the callback fires once, after the last of them has ended. This covers all pass-through and multi-voice types (Event, Action, containers). Nodes that produce their own end signal (Sound, MusicTrack, MusicSegment) override this, as must containers whose playback continues past a child's end (e.g. MusicRandomSequenceContainer).

        Note that bundling assumes one-shot semantics; `before` and `max_triggers` are simply forwarded and only meaningful when registering directly on a node with its own end signal.

        Parameters
        ----------
        ctx : PlayContext
            The current playback context.
        callback : Callable[[PlayContext], None]
            Called with the context of the last child to end. Runs in pyo's trigger thread.
        before : float
            Fire the callback this many seconds before the actual end.
        max_triggers : int
            Detach the trigger after this many calls, 0 means never.

        Returns
        -------
        bool
            True if an end trigger was armed. False means the callback can never fire, usually because nothing is playing.
        """
        ctx = ctx.merge(self)

        children: list[HIRCNode] = []
        seen: set[int] = set()
        for _, ref in self.get_references():
            node = ctx.bank.get(ref)
            if node and node.id not in seen:
                seen.add(node.id)
                # TODO is_pyo_initialized might be better, but might catch nodes that
                # can't even finish
                state = node.pyo_state()
                if state and state.playing:
                    children.append(node)

        pending = len(children)
        if not pending:
            return False

        def on_child_end(child_ctx: PlayContext) -> None:
            nonlocal pending
            pending -= 1
            if pending == 0:
                callback(child_ctx)

        for node in children:
            if not node.register_end_trigger(ctx, on_child_end, before, max_triggers):
                pending -= 1

        return pending > 0

    def __hash__(self) -> int:
        return self.id

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, HIRCNode):
            return NotImplemented
        return self.id == other.id

    def __lt__(self, other: HIRCNode) -> bool:
        return self.id < other.id

    def __str__(self) -> str:
        type_name = self.type_name_short
        name = self.get_name("")
        if name:
            return f"[{type_name}] {name} #{self.id}"
        return f"[{type_name}] #{self.id}"

    def __repr__(self) -> str:
        name = self.get_name("<?>")
        return f"[{self.type_name}] {name} #{self.id}"
