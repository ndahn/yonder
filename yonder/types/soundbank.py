from __future__ import annotations
from typing import Any, Generator, Iterator, TYPE_CHECKING
from pathlib import Path
from random import randrange
from collections import deque
import json
import shutil
import networkx as nx

from yonder.hash import Hash, calc_hash, lookup_name
from yonder.util import logger, resource_data
from yonder.query import query_nodes
from yonder.enums import SourceType, ActionType

from .sections import Section, BKHDSection, HIRCSection, STIDSection
from .hirc_node import HIRCNode
from .serialization import serialize, deserialize, verify_values, WrongValueTypeError

if TYPE_CHECKING:
    from yonder.types import Event


class Soundbank:
    @classmethod
    def create_empty_soundbank(
        cls, bnk_dir: Path | str, name: str, save: bool = True
    ) -> Soundbank:
        bnk_dir = Path(bnk_dir)
        if not bnk_dir.is_dir():
            raise ValueError(f"{bnk_dir} is not a directory")

        bnk_data = json.loads(resource_data("empty_soundbank.json"))
        bnk = cls.from_dict(bnk_dir / "soundbank.json", bnk_data)
        bnk.bkhd.bank_id = calc_hash(name)

        # The template's own actor mixers are named after the bank, so that banks
        # created from it don't share them
        for node in list(bnk.hirc.objects):
            if node.name and node.name.startswith("yonder_"):
                bnk.rename_node(node, name + node.name.removeprefix("yonder"))

        if save:
            bnk.save(backup=False)

        return bnk

    def __init__(self, json_path: Path, sections: list[Section]):
        self.json_path = json_path
        self.sections = {sec.name: sec for sec in sections}

        self._tree: nx.DiGraph = None

        # A helper dict for mapping object IDs to HIRC indices
        self._id2index: dict[int, int] = {}
        self._regenerate_index_table()

    def _regenerate_index_table(self):
        table = self._id2index
        table.clear()

        if "HIRC" not in self.sections:
            logger.warning(f"Bank {self.name} does not have a HIRC")
            self._tree = nx.DiGraph()
            return

        for idx, obj in enumerate(self.hirc.objects):
            table[obj.id] = idx
            if obj.name:
                table[obj.name] = idx

        self.regenerate_tree()

    @property
    def tree(self) -> nx.DiGraph:
        return self._tree

    @classmethod
    def load(cls, json_or_dir: Path | str) -> Soundbank:
        json_or_dir: Path = Path(json_or_dir).absolute()
        if json_or_dir.suffix == ".bnk":
            json_or_dir = json_or_dir.parent / json_or_dir.stem
            if not json_or_dir.is_dir():
                raise ValueError(f"Bank {json_or_dir.name} is not unpacked")

        if json_or_dir.is_dir():
            json_path = json_or_dir / "soundbank.json"
        else:
            json_path = json_or_dir

        with json_path.open(encoding="utf-8") as f:
            bnk_data = json.load(f)

        return cls.from_dict(json_path, bnk_data)

    @classmethod
    def from_dict(cls, json_path: Path, data: dict) -> list[Section]:
        sections = [deserialize(Section, sec) for sec in data["sections"]]
        return Soundbank(json_path, sections)

    def to_dict(self) -> dict:
        return {"sections": [serialize(sec) for sec in self.sections.values()]}

    @property
    def bkhd(self) -> BKHDSection:
        """Section of bank metadata."""
        return self.sections.get("BKHD")

    @property
    def hirc(self) -> HIRCSection:
        """Section of audio nodes."""
        return self.sections.get("HIRC")

    @property
    def stid(self) -> STIDSection:
        """Section of additional banks that will be automatically loaded."""
        return self.sections.get("STID")

    @property
    def bank_id(self) -> int:
        return self.bkhd.bank_id

    @bank_id.setter
    def bank_id(self, new_id: int) -> None:
        self.bkhd.bank_id = new_id

    @property
    def name(self) -> str:
        name = self.bkhd.bank_name

        if not name:
            name = self.bnk_dir.name
            if calc_hash(name) != self.bank_id:
                logger.warning("Bank folder name does not match bank_id")

        return name

    def rename_bank(self, new_id: str | int, rename_dir: bool) -> None:
        old_id = self.bank_id
        hash_val = calc_hash(new_id) if isinstance(new_id, str) else new_id

        for action in self.query(node_type="Action"):
            if getattr(action.params, "bank_id", None) == old_id:
                action.params.bank_id = hash_val

        self.bkhd.bank_id = hash_val

        if rename_dir:
            if isinstance(new_id, int):
                new_id = lookup_name(new_id)

            if new_id in (None, "<?>"):
                logger.warning(
                    "Hash string is unknown, please rename your soundbank folder manually"
                )
            else:
                new_path = self.bnk_dir.rename(self.bnk_dir.parent / new_id)
                self.json_path = new_path / self.json_path.name

    @property
    def bnk_dir(self) -> Path:
        return self.json_path.parent

    def sound_sources(self) -> list[tuple[int, SourceType]]:
        from yonder.types import Sound, MusicTrack

        source_ids = []
        sound: Sound
        track: MusicTrack

        for sound in self.query(node_type=Sound):
            source_ids.append((sound.source_id, sound.bank_source_data.source_type))

        for track in self.query(node_type=MusicTrack):
            source_ids.extend(
                [(src.source_id, src.source_type) for src in track.sources]
            )

        return source_ids

    def wems(self) -> Iterator[Path]:
        yield from self.bnk_dir.glob("*.wem")

    def add_wem(self, wem: Path, source_type: SourceType) -> Path:
        """Add a sound to this soundbank in the appropriate place.

        This function will only add sounds, never remove them.

        Note that for PrefetchStreaming the passed in wem should be the *full* sound and that the prefetch snippet will not be created automatically. To add a prefetch snippet, use [[yonder.wem.create_prefetch_wem]] and add it with source type Embedded.

        Parameters
        ----------
        wem : Path
            The wem file to add.
        source_type : SourceType
            How much of the wem will be stored inside the soundbank.

        Returns
        -------
        Path
            The path to where the wem was stored.
        """
        if wem.suffix != ".wem":
            raise ValueError("Only .wem files can be added to a soundbank")

        if not wem.stem.isnumeric():
            new_file = wem.parent / (str(calc_hash(wem.stem)) + wem.suffix)
            shutil.copy(wem, new_file)
            logger.info(f"Renamed {wem.name} to {new_file.name}")
            wem = new_file
        elif wem.stem.startswith("0"):
            new_file = wem.parent / (str(int(wem.stem)) + wem.suffix)
            shutil.copy(wem, new_file)
            logger.info(f"Renamed {wem.name} to {new_file.name}")
            wem = new_file

        if source_type == SourceType.Embedded:
            target = self.bnk_dir / f"{wem.stem}.wem"
            if wem.is_file() and target.is_file() and wem.samefile(target):
                return target

            if target.is_file():
                target.unlink()

            shutil.copy(wem, target)
            logger.info(f"Added embedded sound {wem.name} to {self.bnk_dir.name}/")
            return target
        else:
            streaming_dir = self.bnk_dir.parent / "wem" / wem.stem[:2]
            streaming_dir.mkdir(parents=True, exist_ok=True)

            target = streaming_dir / f"{wem.stem}.wem"
            if wem.is_file() and target.is_file() and wem.samefile(target):
                return target

            if target.is_file():
                target.unlink()

            shutil.copy(wem, streaming_dir)
            logger.info(
                f"Added streaming sound {wem.name} to {self.bnk_dir.name}/wem/{wem.stem[:2]}/"
            )
            return target

    def get_wem_path(
        self,
        source_id: int,
        source_type: SourceType = None,
        search_paths: list[Path] = None,
    ) -> Path:
        wem = self.bnk_dir / f"{source_id}.wem"
        if source_type == SourceType.Embedded:
            if wem.is_file():
                return wem
            return None

        # Find the largest external wem (if any)
        if search_paths is None:
            search_paths = []

        search_paths = [self.bnk_dir, self.bnk_dir.parent / "wem"] + search_paths
        candidates = []
        for p in search_paths:
            candidates.extend(Path(p).glob(f"**/{source_id}.wem"))

        return max(candidates, key=lambda f: f.stat().st_size, default=None)

    def delete_unused_wems(self) -> None:
        used = {source_id for source_id, _ in self.sound_sources()}
        removed = []
        for f in self.wems():
            # Wems are named after their source ID, leave anything else alone
            if not f.stem.isdigit():
                continue

            wem = int(f.stem)
            if wem not in used:
                removed.append(wem)
                f.unlink()

        logger.info(f"Removed {len(removed)} unused wems")

    def save(
        self, path: Path | str = None, backup: bool = True, solve: bool = True
    ) -> None:
        logger.info(f"Saving {self}")

        # Solve the dependency graph
        if solve:
            self.solve()
            self.verify()

        if path:
            path = Path(path).absolute()
            if path.is_dir():
                path = path / "soundbank.json"
        else:
            path = self.json_path

        if backup and path.is_file():
            shutil.copy(path, str(path) + ".bak")
        else:
            backup = False

        # Serialize first, so a failure doesn't leave behind an empty file
        data = self.to_dict()
        with path.open("w") as f:
            json.dump(data, f, indent=2)

        if backup:
            logger.info(f"Saved {self} to {path}, a backup was created")
        else:
            logger.info(f"Saved {self} to {path}")

    def copy_to(
        self, folder: Path | str, update_bnk_path: bool = True, backup: bool = True
    ) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        new_bnk_dir = folder / self.name

        if backup and new_bnk_dir.is_dir():
            backup_dir = new_bnk_dir.parent / (new_bnk_dir.name + ".bak")
            shutil.rmtree(backup_dir, ignore_errors=True)
            new_bnk_dir.rename(backup_dir)

        shutil.copytree(self.bnk_dir, new_bnk_dir, dirs_exist_ok=True)
        with (new_bnk_dir / "soundbank.json").open("w") as f:
            json.dump(self.to_dict(), f, indent=2)

        if update_bnk_path:
            self.json_path = new_bnk_dir / "soundbank.json"

    def new_id(self) -> int:
        while True:
            # IDs should be signed 32bit integers, although in practice
            # I've rarely seen any below 1000000 (expected I guess?)
            id = randrange(2**24, 2**31 - 1)
            if id not in self._id2index:
                return id

    def add_nodes(self, *nodes: HIRCNode, exist_ok: bool = False) -> None:
        for n in nodes:
            if n.id <= 0:
                raise ValueError(f"Node {n} has invalid ID {n.id}")
            if n.id in self._id2index:
                if exist_ok:
                    continue

                raise ValueError(f"Soundbank already contains a node with ID {n.id}")

            self.hirc.objects.append(n)

        self._regenerate_index_table()

    def rename_node(self, node: int | HIRCNode, new_id: Hash | str) -> None:
        if not isinstance(node, HIRCNode):
            node = self[node]

        new_hash = calc_hash(new_id)
        if new_hash in self:
            raise ValueError(f"Hash {new_hash} already exists in bank")

        old_id = node.id
        if isinstance(new_id, str) and not new_id.startswith("#"):
            # Keep the name, calc_hash only records it in some cases
            node.name = new_id
        else:
            node.id = new_hash

        for parent_id in self.tree.predecessors(old_id):
            parent = self[parent_id]
            for path, ref in parent.get_references():
                if ref == old_id:
                    parent.set_value(path, new_hash)

        if hasattr(node, "children"):
            for child_id in node.children:
                child = self.get(child_id)
                if child and hasattr(child, "parent"):
                    child.parent = new_hash

        self._regenerate_index_table()

    def delete_subtree(self, entrypoint: Hash | HIRCNode) -> None:
        g = self.get_subtree(entrypoint, True, False)
        self.delete_nodes(*g.nodes)

    def delete_nodes(self, *nodes: Hash | HIRCNode) -> None:
        abandoned = []
        indices = set()
        for n in nodes:
            if not isinstance(n, HIRCNode):
                n = self[n]

            abandoned.append(n.id)
            indices.add(self._id2index[n.id])

        # Don't use `del self[nid]` as it will regenerate the index table on every delete
        self.hirc.objects = [
            n for i, n in enumerate(self.hirc.objects) if i not in indices
        ]

        # TODO use the tree instead!
        # Search for any nodes referencing the deleted nodes and clear those references
        abandoned = set(abandoned)
        for node in self.hirc.objects:
            # detach also takes care of related data like playlists
            if hasattr(node, "detach"):
                for ref in abandoned:
                    node.detach(ref)

            # Clear references detach doesn't know about (properties, busses, ...)
            for path, ref in node.get_references():
                if ref not in abandoned:
                    continue

                # Remove reference from an array
                parts = path.rsplit("/", maxsplit=1)
                if ":" in parts[-1]:
                    key, _ = path.rsplit(":", maxsplit=1)
                    parent_value: list[int] = node[key]
                    # Luckily the X_count fields don't matter to rewwise,
                    # otherwise we'd have to update them here, too
                    parent_value.remove(ref)
                else:
                    # Unset reference field, property values are floats
                    node[path] = type(node[path])(0)

        self._regenerate_index_table()

    def regenerate_tree(self, valid_only: bool = True) -> None:
        g = nx.DiGraph()

        for node in self.hirc.objects:
            g.add_node(node.id, type=node.type_name)
            references = node.get_references()
            for _, ref in references:
                if not valid_only or ref in self:
                    g.add_edge(node.id, ref)

        self._tree = g

    def get_subtree(
        self,
        entrypoint: int | HIRCNode,
        children_only: bool = True,
        include_external: bool = False,
    ) -> nx.DiGraph:
        from yonder.types import Action, Event

        if not isinstance(entrypoint, HIRCNode):
            entrypoint = self[entrypoint]

        g = nx.DiGraph()
        todo = deque([(entrypoint.id, None)])

        # Depth first search to recover all nodes part of the wwise hierarchy
        while todo:
            node_id, parent_id = todo.pop()

            if node_id in g:
                continue

            idx = self._id2index.get(node_id)
            if idx is None:
                if include_external:
                    g.add_node(node_id, type="(external)")
                    g.add_edge(parent_id, node_id)
                continue

            node = self.hirc.objects[idx]
            g.add_node(node_id, type=node.type_name)

            if parent_id is not None:
                g.add_edge(parent_id, node_id)

            if children_only:
                if isinstance(node, (Action, Event)):
                    todo.extend((ref, node_id) for _, ref in node.get_references())
                elif hasattr(node, "children"):
                    todo.extend((cid, node_id) for cid in node.children)
            else:
                todo.extend((ref, node_id) for _, ref in node.get_references())

        return g

    def get_parent(self, node: int | HIRCNode, default: Any = None) -> HIRCNode:
        if not isinstance(node, HIRCNode):
            node = self[node]

        if hasattr(node, "parent"):
            return self.get(node.parent, default)

        for other in self:
            for _, ref in other.get_references():
                if ref == node.id:
                    return other

        return default

    def move_node(self, node: HIRCNode, new_parent: HIRCNode) -> None:
        """Attach a node to a new parent and detach it from its previous one."""
        if not hasattr(new_parent, "children"):
            raise ValueError(f"{new_parent} cannot have children")

        # Attaching changes the parent
        old_parent = self.get_parent(node)

        if hasattr(new_parent, "attach"):
            new_parent.attach(node)
        else:
            new_parent.children.add(node.id)

        if old_parent and old_parent is not new_parent:
            if hasattr(old_parent, "detach"):
                old_parent.detach(node.id)
            elif hasattr(old_parent, "children"):
                old_parent.children.remove(node.id, missing_ok=True)

    def get_parent_chain(self, entrypoint: HIRCNode) -> list[int]:
        """Go up in the HIRC from the specified entrypoint and collect all node IDs along the way until we reach the top."""
        if not hasattr(entrypoint, "parent"):
            raise ValueError("Must start from a parentable object")

        parent_id = entrypoint.parent
        upchain = []

        # Parents are sometimes located in other soundbanks, too
        while parent_id in self._id2index:
            # No early exit, we want to recover the entire upwards chain. We'll handle the
            # parts we actually need later

            # Check for loops. No clue if that ever happens, but better be safe than sorry
            if parent_id in upchain:
                # Print the loop
                logger.error(f"Reference loop detected: {upchain}")
                for pid in upchain:
                    debug_obj: HIRCNode = self[pid]
                    debug_parent = debug_obj.parent
                    print(f"{pid} -> {debug_parent}")

                print(f"{debug_parent} -> {parent_id}")

                raise ValueError(
                    f"Parent chain for node {entrypoint} contains a loop at node {parent_id}"
                )

            upchain.append(parent_id)
            parent_id = self[parent_id].parent

        return upchain

    def query(
        self,
        query: str = None,
        node_type: str | type = None,
        start_from: int | HIRCNode = None,
    ) -> Generator[HIRCNode, None, None]:
        if start_from:
            nodes = [self[n] for n in self.get_subtree(start_from).nodes]
        else:
            nodes = self.hirc.objects

        if node_type:
            if isinstance(node_type, type):
                node_type = node_type.__name__

            node_type = node_type.lower()
            candidates = [n for n in nodes if n.type_name.lower() == node_type]
        else:
            candidates = nodes

        if query:
            yield from query_nodes(candidates, query)
        else:
            yield from candidates

    def query_one(
        self,
        query: str,
        node_type: str | type = None,
        start_from: int | HIRCNode = None,
        default: Any = None,
    ) -> HIRCNode:
        return next(self.query(query, node_type, start_from), default)

    def find_orphans(self) -> list[HIRCNode]:
        from yonder.types import (
            LayerContainer,
            MusicRandomSequenceContainer,
            MusicSwitchContainer,
            MusicSegment,
            MusicTrack,
            RandomSequenceContainer,
            Sound,
            SwitchContainer,
        )

        g = self.tree
        search_types = {
            c.__name__
            for c in (
                LayerContainer,
                MusicRandomSequenceContainer,
                MusicSwitchContainer,
                MusicSegment,
                MusicTrack,
                RandomSequenceContainer,
                Sound,
                SwitchContainer,
            )
        }

        ret = []
        for nid in g.nodes:
            if g.in_degree(nid) == 0:
                n = self[nid]
                if n.type_name in search_types:
                    ret.append(n)

        return ret

    def get_branch_root(self, node: int | HIRCNode) -> HIRCNode:
        from . import Event, Action, ActorMixer

        if not isinstance(node, HIRCNode):
            node = self.get(node)

        if not node:
            return None

        # Search an event for a play or stop action
        if isinstance(node, Event):
            for aid in node.actions:
                action: Action = self.get(aid)
                if action and action.action_type_enum in (
                    ActionType.Play,
                    ActionType.StopE,
                    ActionType.StopEO,
                ):
                    return self.get(action.external_id)
            else:
                # Not an event that actually plays anything
                return None
        # Check if the action can be played
        elif isinstance(node, Action):
            if node.action_type_enum in (
                ActionType.Play,
                ActionType.StopE,
                ActionType.StopEO,
            ):
                return self.get(node.external_id)
            else:
                return None

        # Not an event or action, go up the chain until we find the root
        root = node
        while True:
            parents = list(
                filter(
                    lambda x: x and not isinstance(x, (Event, Action)),
                    (self.get(pid) for pid in self.tree.predecessors(root.id)),
                )
            )
            if not parents:
                return root

            for parent_node in parents:
                if isinstance(parent_node, ActorMixer):
                    return root

                root = parent_node
                break

    def find_events(
        self, action_type: ActionType = ActionType.Play
    ) -> Generator[HIRCNode, None, None]:
        from yonder.types import Action, Event

        events: list[Event] = list(self.query(node_type=Event))
        for evt in events:
            for aid in evt.actions:
                action: Action = self[aid]
                if not action_type or action_type == action.action_type_enum:
                    yield evt
                    break

    def find_events_for(self, node: int | HIRCNode) -> Generator[Event, None, None]:
        from yonder.types import Event, ActorMixer

        if not isinstance(node, HIRCNode):
            node = self[node]

        if isinstance(node, Event):
            yield node
            return

        # first try walking up the tree, probably faster?
        g = self.tree
        if node in self:
            todo = [node.id]
            while todo:
                nid = todo.pop()
                for pid in g.predecessors(nid):
                    parent = self.get(pid)
                    if isinstance(parent, Event):
                        yield parent
                    elif not isinstance(parent, ActorMixer):
                        todo.append(pid)

            return

        # cache nodes by type
        events: list[Event] = list(self.query(node_type=Event))

        for evt in events:
            if node.id in nx.descendants(g, evt.id):
                yield evt

    def find_related_events(
        self,
        node: HIRCNode | int,
        action_types: ActionType | tuple[ActionType] = (
            ActionType.Play,
            ActionType.StopEO,
            ActionType.StopE,
        ),
    ) -> list[Event]:
        from yonder.types import Event

        if not isinstance(node, HIRCNode):
            node = self[node]

        if isinstance(node, Event):
            for action in node.get_action_nodes(self):
                if action.action_type_enum in action_types:
                    target_id = action.external_id
                    break
            else:
                return []
        else:
            target_id = node.id

        related = []

        for evt in self.find_events_for(target_id):
            if evt is node:
                continue

            play_actions = evt.get_action_nodes(self, ActionType.Play)

            if play_actions:
                for pa in play_actions:
                    if pa.external_id == target_id:
                        # Explicitly plays our target_id, should be included
                        break
                else:
                    if evt.has_action_type(self, ActionType.StopEO, ActionType.StopE):
                        # Has a play action targeting a different node, don't include it
                        continue

            related.append(evt)

        return related

    def solve(self) -> None:
        from yonder.types import Action, Event

        # Edits like moving nodes don't update the tree
        self.regenerate_tree()
        g = self.tree
        objects = []

        if not nx.is_directed_acyclic_graph(g):
            logger.warning("HIRC is not acyclic")

        # These will be appended at the very end
        events: list[Event] = []
        actions: list[Action] = []

        # Reverse g so we get the children before their parents. This means that any objects
        # with no references to other nodes (like Attenuations) will come at the very beginning.
        # Since references must appear before the nodes referencing them this is exactly what
        # we need.
        for generation in nx.topological_generations(g.reverse()):
            nodes: list[HIRCNode] = []

            for nid in generation:
                node = self[nid]
                if isinstance(node, Event):
                    events.append(node)
                elif isinstance(node, Action):
                    actions.append(node)
                else:
                    nodes.append(node)

            # Sort by type first, then ID
            nodes.sort(key=lambda n: (n.type_name, n.id))
            objects.extend(nodes)

        # Actions are usually interleaved with their events, but this way
        # is both easier and more reliable
        actions.sort(key=lambda n: n.id)
        objects.extend(actions)

        events.sort(key=lambda n: n.id)
        objects.extend(events)

        self.hirc.objects = objects
        logger.info(f"Solved structure for {len(g)} nodes ({len(events)} events)")
        self._regenerate_index_table()

    def verify(self) -> int:
        from yonder.types import Action

        severity = 0
        discovered_ids = {0}

        for cycle in nx.simple_cycles(self.tree):
            logger.error(f"Found cycle in graph: {cycle}")
            severity = 2

        def _verify_hirc_node(node: HIRCNode):
            nonlocal severity
            node_id = node.id

            if node_id <= 0:
                logger.error(f"{node}: invalid node ID {node_id}")
            elif node_id in discovered_ids:
                logger.error(f"{node}: ID {node_id} has been defined before")
                severity = max(severity, 2)
                return

            discovered_ids.add(node_id)

            if hasattr(node, "parent"):
                parent_id = node.parent
                parent = self.get(parent_id)

                if parent_id <= 0:
                    if node.type_name != "ActorMixer":
                        logger.warning(f"{node}: node has no parent")
                        severity = max(severity, 1)
                elif parent_id in discovered_ids:
                    logger.error(f"{node}: defined after its parent {parent_id}")
                    severity = max(severity, 2)

                if parent_id > 0 and not parent:
                    logger.warning(f"{node}: parent {parent_id} does not exist")
                    severity = max(severity, 1)

                if parent and hasattr(parent, "children"):
                    if node_id not in parent.children:
                        logger.error(
                            f"{node}: parent {parent_id} does not include node in its children"
                        )
                        severity = max(severity, 2)

            for path, ref in node.get_references():
                if ref in self:
                    if ref not in discovered_ids:
                        # For some
                        if (
                            path.endswith(("fx_id", "bus_id"))
                            or path[:-1].endswith("aux")
                            or (
                                isinstance(node, Action)
                                and node.action_type_enum == ActionType.PlayEvent
                            )
                        ):
                            # Actions (or at least PlayEvent actions) may refer to stuff in other
                            # soundbanks it seems
                            pass
                        else:
                            logger.error(
                                f"{node}: defined before referenced node {ref}"
                            )
                            severity = max(severity, 2)
                # Happens often and is fine
                # else:
                #    logger.warning(f"{node}: reference to non-existing node {ref}")
                #    severity = max(severity, 1)

            if hasattr(node, "children"):
                prev_child_id = -1
                wrong_order = False

                for child_id in node.children:
                    if not wrong_order and child_id < prev_child_id:
                        logger.error(f"{node}: children are not sorted")
                        severity = max(severity, 2)
                        # log only once
                        wrong_order = True

                    prev_child_id = child_id

                    # Non-existing children are actually pretty okay here
                    # if child_id not in self:
                    #     logger.warning(f"{node}: child {child_id} does not exist")
                    #     severity = max(severity, 1)

                    # Any node that can be added to children will also have a parent attribute
                    if child_id in self:
                        child = self[child_id]
                        if child.parent is not None and child.parent != node.id:
                            logger.error(
                                f"{node}: child {child_id} has different parent {child.parent}"
                            )
                            severity = max(severity, 2)

        logger.info(f"Verifying {self}...")

        for sec in self.sections.values():
            try:
                # Note: recursive
                verify_values(sec, True)
            except WrongValueTypeError as e:
                severity = max(severity, 3)
                logger.critical(f"{e}\n>>> THIS IS A BUG - tell mana about it! <<<")

            if isinstance(sec, HIRCSection):
                for node in sec.objects:
                    _verify_hirc_node(node)

        if severity == 0:
            logger.info("Seems surprisingly fine - yay!")
        elif severity == 1:
            logger.warning("Found some potential issues, but probably okay")
        else:
            logger.error("Severe issues found, soundbank will most likely be broken")

        return severity

    def check_conflicts(
        self, other: Soundbank, soft: bool = False
    ) -> list[tuple[int, type, type]]:
        conflicts = []

        for node in self:
            on = other.get(node.id)
            if on:
                if type(on) is not type(node) or soft and on.json() != node.json():
                    conflicts.append((node.id, type(node), type(on)))

        return conflicts

    def get(self, nid: Hash, default: Any = None) -> HIRCNode:
        try:
            return self[nid]
        except (KeyError, IndexError):
            return default

    def __iter__(self) -> Iterator[HIRCNode]:
        if not self.hirc:
            return

        yield from self.hirc.objects

    def __len__(self) -> int:
        if not self.hirc:
            return 0

        return len(self.hirc.objects)

    def __contains__(self, key: Any) -> HIRCNode:
        if isinstance(key, HIRCNode):
            key = key.id
        elif isinstance(key, str):
            key = calc_hash(key)

        return key in self._id2index

    def __getitem__(self, key: Hash) -> HIRCNode:
        if isinstance(key, str):
            if key.startswith("#"):
                key = int(key[1:])
            else:
                key = calc_hash(key)

        idx = self._id2index[key]
        return self.hirc.objects[idx]

    def __delitem__(self, key: Hash | HIRCNode) -> None:
        if isinstance(key, HIRCNode):
            key = key.id
        elif isinstance(key, str):
            if key.startswith("#"):
                key = int(key[1:])
            else:
                key = calc_hash(key)

        idx = self._id2index.pop(key)
        del self.hirc.objects[idx]

        self._regenerate_index_table()

    def __str__(self):
        return f"Soundbank {self.bank_id} ({self.name})"
