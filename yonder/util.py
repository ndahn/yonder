from __future__ import annotations
from typing import Any, Callable, TYPE_CHECKING, get_args
import sys
import os
import re
from pathlib import Path
from dataclasses import dataclass, is_dataclass, fields
from docstring_parser import parse as doc_parse
from functools import cache
import inspect
import builtins
import logging
import subprocess
import shutil
import tempfile
import networkx as nx

from yonder.enums import SoundType
from yonder.hash import calc_hash

if TYPE_CHECKING:
    from yonder import Soundbank, HIRCNode


logging.basicConfig(
    level=logging.DEBUG,
    format="[%(levelname)s]\t%(message)s",
    handlers=[
        logging.FileHandler(Path() / "yonder.log", mode="w", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("yonder")


_tmp_dir: Path = None
_max_tmp_size_mb: int = 300


def resource_dir() -> Path:
    # TODO move resources into yonder, then use the lines below to access them
    # from importlib.resources import files
    # path = files("your_package") / "resources" / "your_file.ext"
    #
    # And in the pyproject.toml:
    # [tool.setuptools.package-data]
    # "yonder" = ["resources/**/*"]
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "resources"

    return Path(__file__).parent.parent / "resources"


def externals_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "external"

    return Path(__file__).parent.parent / "external"


def resource_data(res_path: str, binary: bool = False) -> str | bytes:
    res = resource_dir() / res_path
    if binary:
        return res.read_bytes()
    return res.read_text(encoding="utf8")


def set_max_temp_size(size_mb: int) -> None:
    global _max_tmp_size_mb
    _max_tmp_size_mb = size_mb


def get_max_temp_size() -> int:
    return _max_tmp_size_mb


def get_temp_dir() -> Path:
    global _tmp_dir

    if _tmp_dir is None:
        _tmp_dir = Path(tempfile.gettempdir()).absolute() / "yonder"
        _tmp_dir.mkdir(parents=True, exist_ok=True)

    # Cleanup our cache everytime it's accessed
    if _max_tmp_size_mb > 0:
        wavs = list(_tmp_dir.glob("*.wav"))
        total = sum(p.stat().st_size for p in wavs) / (1024**2)

        if total > _max_tmp_size_mb:
            # Delete oldest files first. Sorted newest first so pop() returns the
            # oldest. ctime is the metadata change time on Linux, so use mtime.
            wavs.sort(key=os.path.getmtime, reverse=True)

            while wavs and total > _max_tmp_size_mb:
                try:
                    f = wavs.pop()
                    size = f.stat().st_size / (1024**2)
                    f.unlink(missing_ok=True)
                    total -= size
                except PermissionError:
                    continue

    return _tmp_dir


def unpack_soundbank(bnk2json_exe: Path, bnk_path: Path) -> Path:
    # NOTE in a compiled application (pyinstaller), check_output
    # will not work anymore after importing sounddevice...
    # See https://github.com/spatialaudio/python-sounddevice/issues/461
    subprocess.check_call([str(bnk2json_exe), str(bnk_path)])
    return bnk_path.parent / bnk_path.stem / "soundbank.json"


def repack_soundbank(bnk2json_exe: Path, bnk_dir: Path) -> Path:
    if bnk_dir.name == "soundbank.json":
        bnk_dir = bnk_dir.parent

    subprocess.check_call([str(bnk2json_exe), str(bnk_dir)])

    # Rename the backup and new soundbank to make things a little easier for the user
    old_file = bnk_dir.parent / (bnk_dir.stem + ".bnk")
    new_file = bnk_dir.parent / (bnk_dir.stem + ".created.bnk")
    if old_file.is_file():
        shutil.move(old_file, str(old_file) + ".bak")
    shutil.move(new_file, old_file)

    return bnk_dir.parent / (bnk_dir.stem + ".bnk")


def is_event_name_valid(name: str) -> bool:
    name = name.removeprefix("Play_").removeprefix("Stop_")
    return bool(re.match(rf"[{SoundType.values()}][0-9]+$", name))


def format_hierarchy(
    bnk: Soundbank,
    graph: nx.DiGraph,
    *,
    short: bool = False,
    to_line: Callable[[str, str, HIRCNode | str], str] = None,
) -> str:
    visited = set()
    ret = ""

    if not to_line:

        def to_line(p: str, s: str, n: HIRCNode | str) -> str:
            return f"{p}{s} {n}"

    def delve(nid: Any, prefix: str):
        nonlocal ret

        if nid in visited:
            return ""

        visited.add(nid)
        children = list(graph.successors(nid))
        angle = "└─" if short else "└──"
        branch = "├─" if short else "├──"
        indent = "  " if short else "    "

        for i, child_id in enumerate(children):
            is_last = i == len(children) - 1
            symbol = angle if is_last else branch
            node = bnk.get(child_id, f"#{child_id}")
            ret += to_line(prefix, symbol, node) + "\n"

            new_prefix = prefix + (indent if is_last else "│" + indent[1:])
            delve(child_id, new_prefix)

    # Find root node
    roots = [n for n in graph.nodes() if graph.in_degree(n) == 0]
    if not roots:
        return ""

    root = roots[0]
    delve(root, "")
    return ret.rstrip("\n")


@dataclass
class FuncArg:
    undefined = object()

    name: str
    type: type
    default: Any = None
    doc: str = None


def get_function_spec(
    func: Callable, undefined: Any = FuncArg.undefined
) -> dict[str, FuncArg]:
    func_args = {}
    sig = inspect.signature(func)

    param_doc = {}
    if func.__doc__:
        parsed_doc = doc_parse(func.__doc__)
        param_doc = {p.arg_name: p.description for p in parsed_doc.params}

    # Create CLI options for click
    for param in sig.parameters.values():
        ptype = None
        default = undefined

        if param.annotation is not param.empty:
            ptype = param.annotation
            if ptype and isinstance(ptype, str):
                # If it's a primitive type we can parse it, otherwise ignore it
                # NOTE use the proper builtins module here, __builtins__ is unreliable
                if hasattr(builtins, ptype):
                    ptype = getattr(builtins, ptype)
                else:
                    ptype = resolve_typehint(ptype, func.__module__)

        if param.default is not inspect.Parameter.empty:
            default = param.default

            if ptype is None and default is not None:
                ptype = type(default)

        func_args[param.name] = FuncArg(
            param.name, ptype, default, param_doc.get(param.name)
        )

    return func_args


def deepmerge(base: dataclass, updates: dataclass, exclude: set[str] = None) -> None:
    def apply(obj, data) -> None:
        for f in fields(obj):
            if exclude and f.name in exclude:
                continue

            # skip read-only properties
            if hasattr(type(obj), f.name):
                true_field_type = type(getattr(type(obj), f.name))
                if issubclass(true_field_type, property) and not true_field_type.fset:
                    continue

            value = getattr(data, f.name)
            current = getattr(obj, f.name)

            if is_dataclass(current):
                apply(current, value)
            elif isinstance(current, list):
                fmod = get_module_for_field(obj, f.name)
                tp = resolve_typehint(f.type, fmod)
                args = get_args(tp)
                item_type = args[0] if args else None

                new_items = []
                for item in value:
                    if item_type and is_dataclass(item_type):
                        instance = item_type()
                        apply(instance, item)
                        new_items.append(instance)
                    else:
                        new_items.append(item)

                current.clear()
                current.extend(new_items)
            else:
                setattr(obj, f.name, value)

    if type(base) is not type(updates):
        raise ValueError("base and updates must be the same type")

    apply(base, updates)


def get_module_for_field(obj, field_name: str) -> str:
    """Walk the MRO to find which class originally declared a dataclass field. obj may be
    an instance or a class."""
    obj_type = obj if isinstance(obj, type) else type(obj)
    for cls in reversed(obj_type.mro()):
        if (
            hasattr(cls, "__dataclass_fields__")
            and field_name in cls.__dataclass_fields__
        ):
            return cls.__module__

    # Fallback
    return obj.__module__


@cache
def resolve_typehint(hint: str, context_module: str | object) -> type:
    if isinstance(hint, type):
        return hint

    # get_type_hints can have some weird effects I don't want to encounter again,
    # like two different versions of the same class, so we use a much simpler way
    if isinstance(context_module, str):
        module = sys.modules[context_module]
    else:
        module = context_module

    return eval(hint, vars(module))


def to_typed_dict(
    data: dataclass, resolve_strings: bool
) -> dict[str, tuple[type, Any]]:
    def delve(d: Any) -> Any:
        if is_dataclass(d):
            ret = {}
            for f in fields(d):
                val = getattr(d, f.name)
                tp = f.type
                if resolve_strings and isinstance(tp, str):
                    tp = resolve_typehint(f.type, d.__module__)

                ret[f.name] = (tp, delve(val))
            return ret

        elif isinstance(d, dict):
            return {k: delve(v) for k, v in d.items()}

        elif isinstance(d, list):
            return [delve(x) for x in d]

        return d

    return delve(data)


def get_key_hash(key: str | int) -> int:
    if isinstance(key, int):
        return key
    elif key == "*":
        return 0
    elif key.startswith("#"):
        try:
            return int(key[1:])
        except ValueError:
            raise ValueError(f"{key}: value is not a valid hash")
    else:
        return calc_hash(key)


def parse_state_path(state_path: list[str]) -> list[int]:
    """Convert a string state path to a list of integer hashes.

    ``"*"`` maps to 0 (wildcard), ``"#N"`` is parsed as a raw integer,
    and any other string is hashed via ``calc_hash``.
    """
    keys = []
    for val in state_path:
        keys.append(get_key_hash(val))

    return keys
