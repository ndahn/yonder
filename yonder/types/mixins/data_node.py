from __future__ import annotations
from typing import Any
import re
import json
from copy import deepcopy
from dataclasses import dataclass, is_dataclass, fields

from yonder.util import deepmerge
from yonder.types.serialization import serialize


@dataclass
class DataNode:
    def get_value(self, path: str) -> Any:
        if path.endswith((":", "/")):
            raise ValueError(f"Invalid path {path}")
            
        path = path.lstrip("/")
        obj = self

        for part in path.split("/"):
            if ":" in part:
                key, idx = part.split(":")
                obj = getattr(obj, key)[int(idx)]
            else:
                obj = getattr(obj, part)

        return obj

    def set_value(self, path: str, new_val: Any, strict: bool = True) -> None:
        if path.endswith((":", "/")):
            raise ValueError(f"Invalid path {path}")

        if "*" in path:
            targets = self.glob(path)
            for t, _ in targets:
                self.set_value(t, new_val, strict=strict)
        else:
            path = path.lstrip("/")
            
            if "/" in path:
                trail, key = path.rsplit("/", maxsplit=1)
                obj = self.get_value(trail)
            else:
                key = path
                obj = self

            if ":" in key:
                key, idx = key.split(":")
                idx = int(idx)
                obj = getattr(obj, key)
                old_val = obj[idx]
            else:
                idx = None
                old_val = getattr(obj, key)

            if strict:
                if old_val is not None and type(old_val) is not type(new_val):
                    raise ValueError(
                        f"Cannot set {path}: incompatible types ({old_val}, {new_val})"
                    )

            if idx is None:
                setattr(obj, key, new_val)
            else:
                obj[idx] = new_val

    def json(self) -> str:
        return json.dumps(serialize(self), indent=2)

    def copy(self) -> DataNode:
        """Create a deep copy of this object's data.

        Only dataclass fields are copied. Runtime attributes like playback objects must be neither shared nor copied.
        """
        cls = type(self)
        # Skip __init__, all fields (including init=False ones) are set below
        other = cls.__new__(cls)

        for f in fields(self):
            setattr(other, f.name, deepcopy(getattr(self, f.name)))

        return other

    def merge(self, other: DataNode) -> None:
        deepmerge(self, other)

    def glob(self, pattern: str) -> list[tuple[str, object]]:
        if pattern.endswith((":", "/")):
            raise ValueError(f"Invalid path {pattern}")

        segs = re.split(r"/|(?=:)", pattern.lstrip("/"))
        results = []

        def match(node: Any, seg_idx: int, path: str):
            if seg_idx == len(segs):
                results.append((path, node))
                return

            seg = segs[seg_idx]

            if seg == "**":
                # Check if this object already matches
                match(node, seg_idx + 1, path)

                # Recurse deeper through fields and list items
                if is_dataclass(node):
                    for f in fields(node):
                        child_path = f"{path}/{f.name}" if path else f.name
                        match(getattr(node, f.name), seg_idx, child_path)
                
                elif isinstance(node, list):
                    for i, child in enumerate(node):
                        match(child, seg_idx, f"{path}:{i}")

            elif seg.startswith(":"):
                if not isinstance(node, list):
                    raise ValueError(f"{pattern} with array access {seg} lead to non-array value")
                
                index = seg[1:]
                indices = range(len(node)) if index == "*" else [int(index)]
                for i in indices:
                    child_path = f"{path}:{i}" if path else f":{i}"
                    match(node[i], seg_idx + 1, child_path)

            elif is_dataclass(node):
                for f in fields(node):
                    if seg in ("*", f.name):
                        child_path = f"{path}/{f.name}" if path else f.name
                        match(getattr(node, f.name), seg_idx + 1, child_path)

        match(self, 0, "")
        return results

    def __contains__(self, item: str) -> bool:
        if not isinstance(item, str):
            return False

        try:
            self.get_value(item)
            return True
        except Exception:
            return False

    def __getitem__(self, path: str) -> Any:
        return self.get_value(path)

    def __setitem__(self, path: str, val: Any) -> Any:
        self.set_value(path, val)
