from __future__ import annotations
import sys
from typing import Any, Type, get_origin, get_args
from types import UnionType
from dataclasses import is_dataclass, fields, InitVar
from functools import cache
import keyword
import inspect
from enum import Enum, StrEnum

from yonder.util import resolve_typehint, get_module_for_field, logger


class WrongValueTypeError(RuntimeError):
    def __init__(
        self, obj: Any, fields: list[str], mismatches: list[tuple[type, type]]
    ):
        super().__init__()
        self.obj = obj
        self.fields = fields
        self.mismatches = mismatches

    def __str__(self):
        def names(types: type | tuple[type]) -> str:
            if isinstance(types, type):
                return types.__name__
            return " | ".join(getattr(t, "__name__", str(t)) for t in types)

        if len(self.fields) == 1:
            m = self.mismatches[0]
            return (
                f"{self.obj}: field {self.fields[0]} does not match expected type"
                f"(expected: {names(m[0])}, is: {m[1].__name__})"
            )
        else:
            details = "\n".join(
                f" - {f} (expected: {names(m[0])}, is: {m[1].__name__})"
                for f, m in zip(self.fields, self.mismatches)
            )
            return f"{self.obj}: multiple fields don't match their expected types:\n{details}"


def serialize(obj: Any) -> Any:
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return obj.to_dict()

    return _serialize_value(obj)


def _serialize_value(obj: Any) -> Any:
    verify_values(obj, False)

    if is_dataclass(obj) and not isinstance(obj, type):
        result = {}
        for f in fields(obj):
            value = getattr(obj, f.name)
            # Some words like "from" or "except" are valid in wwise but reserved in python
            key = f.name.rstrip("_")
            result[key] = serialize(value)
        return result

    if isinstance(obj, list):
        return [serialize(x) for x in obj]

    if isinstance(obj, dict):
        return {k: serialize(v) for k, v in obj.items()}

    if isinstance(obj, Enum):
        if isinstance(obj, StrEnum):
            return obj.value
        return obj.name.rstrip("_")

    return obj


def deserialize(target_type: Type, data: dict) -> Any:
    if hasattr(target_type, "from_dict") and callable(target_type.from_dict):
        return target_type.from_dict(data)

    return _deserialize_fields(target_type, data)


def _deserialize_fields(target_type: Type, data: dict) -> Any:
    if not is_dataclass(target_type):
        raise TypeError(f"{target_type} is not a dataclass and has no from_dict method")

    hints = _get_hints(target_type)
    kwargs = {}

    for f in _init_fields(target_type):
        # Some words like "from" or "except" are valid in wwise but reserved in python
        value = data[f.rstrip("_")]
        field_type = hints[f]
        kwargs[f] = _parse_value(field_type, value)

    ret = target_type(**kwargs)
    # Nested values have been verified when they were created
    verify_values(ret, False, recursive=False)

    return ret


@cache
def _parse_info(target_type: Type) -> tuple[type, tuple, bool]:
    """The type to create for a type hint, its type arguments and whether it's an enum."""
    origin = get_origin(target_type) or target_type
    args = get_args(target_type) or (Any, Any)

    if origin is UnionType:
        origin = args[0]

    if isinstance(origin, InitVar):
        origin = origin.type

    return origin, args, issubclass(origin, Enum)


def _parse_value(target_type: Type, value: Any) -> Any:
    origin, args, is_enum = _parse_info(target_type)

    if is_enum:
        if isinstance(value, str):
            if keyword.iskeyword(value):
                value += "_"

            if issubclass(origin, StrEnum):
                if value in origin:
                    return origin(value)

            return origin[value]
        return origin(value)

    if origin is list:
        item_type = args[0]
        return [_parse_value(item_type, item) for item in value]

    if origin is dict:
        key_type, val_type = args[0], args[1]
        return {
            _parse_value(key_type, k): _parse_value(val_type, v)
            for k, v in value.items()
        }

    if isinstance(value, dict):
        if hasattr(origin, "from_dict") and callable(origin.from_dict):
            return origin.from_dict(value)

        if is_dataclass(origin):
            return _deserialize_fields(origin, value)

    return value


@cache
def _init_fields(target_type: Type) -> list[str]:
    if "__init__" not in target_type.__dict__:
        return [f.name for f in fields(target_type)]

    sig = inspect.signature(target_type.__init__)
    # Skip self, *args and **kwargs
    return [
        name
        for name, param in sig.parameters.items()
        if name != "self"
        and param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD)
    ]


@cache
def _get_hints(target_type: Type) -> dict[str, Any]:
    hints = {}
    for cls in reversed(target_type.__mro__):
        if cls is object:
            continue

        ann = cls.__dict__.get("__annotations__", {})
        module = sys.modules.get(cls.__module__, None)
        globalns = getattr(module, "__dict__", {}) if module else {}
        for name, hint in ann.items():
            if isinstance(hint, str):
                try:
                    hint = eval(hint, globalns)
                except NameError:
                    # leave unresolvable hints as strings
                    pass
            hints[name] = hint

    return hints


def _accepted_types(tp: Any) -> tuple[type, ...]:
    origin = get_origin(tp) or tp
    if origin is UnionType:
        return tuple(get_origin(sub) or sub for sub in get_args(tp))
    return (origin,)


@cache
def _field_checks(cls: type) -> list[tuple[str, tuple, tuple | None, Any]]:
    """Name, accepted types, accepted list item types and type hint of every field of a
    dataclass. Item types are None for anything but lists."""
    ret = []
    for f in fields(cls):
        tp = resolve_typehint(f.type, get_module_for_field(cls, f.name))
        origin = get_origin(tp) or tp
        item_types = None

        if issubclass(origin, Enum):
            # Enums may also be given by name or value
            types = (origin, str, int)
        else:
            types = _accepted_types(tp)
            if origin is list:
                args = get_args(tp)
                item_types = _accepted_types(args[0]) if args else ()

        ret.append((f.name, types, item_types, tp))

    return ret


def _has_valid_type(val: Any, types: tuple[type, ...]) -> bool:
    if int in types and bool not in types and isinstance(val, bool):
        return False

    if (
        bool in types
        and int not in types
        and not isinstance(val, bool)
        and isinstance(val, int)
    ):
        return False

    if isinstance(val, float) and int in types:
        if val.is_integer():
            return True

    if isinstance(val, int) and float in types:
        return True

    if not isinstance(val, types):
        return False

    return True


def verify_values(obj, raise_on_error: bool, recursive: bool = True) -> None:
    if hasattr(obj, "validate") and callable(obj.validate):
        obj.validate()

    if not is_dataclass(obj):
        return

    wrong_fields: list[str] = []
    mismatches: list[tuple[tuple, type]] = []

    for name, types, item_types, tp in _field_checks(type(obj)):
        val = getattr(obj, name)

        if not _has_valid_type(val, types):
            wrong_fields.append(name)
            mismatches.append((types, type(val)))

        if isinstance(val, list):
            if item_types == ():
                logger.warning(
                    f"{obj}: incomplete type annotation {tp} of field {name}"
                )
            for idx, item in enumerate(val):
                if item_types and not _has_valid_type(item, item_types):
                    wrong_fields.append(f"{name}:{idx}")
                    mismatches.append((item_types, type(item)))
                if recursive:
                    verify_values(item, raise_on_error)
        elif recursive and is_dataclass(val):
            verify_values(val, raise_on_error)

    if wrong_fields:
        e = WrongValueTypeError(obj, wrong_fields, mismatches)
        if raise_on_error:
            raise e
        else:
            logger.error(str(e))
