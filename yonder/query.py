from __future__ import annotations
from typing import Iterable, Generator, Callable, TYPE_CHECKING
from abc import ABC, abstractmethod
import re
from lark import Lark, Transformer, Token
from fnmatch import fnmatch
from rapidfuzz import fuzz

if TYPE_CHECKING:
    from yonder.types import HIRCNode


# Lucene-like syntax, see https://lucene.apache.org/core/2_9_4/queryparsersyntax.html
lucene_grammar = r"""
    ?start: or_expr

    ?or_expr: and_expr (KW_OR and_expr)*        -> or_
    ?and_expr: not_expr
             | not_expr (KW_AND not_expr)+      -> and_
             | not_expr not_expr+               -> and_
    ?not_expr: KW_NOT not_expr                  -> not_
             | atom

    ?atom: field
         | bare_value
         | "(" or_expr ")"

    field: PATH_OR_STR "=" VALUE_TOKEN          -> field
    bare_value: VALUE_TOKEN                     -> value

    ESCAPED_STRING: SINGLE_QUOTED_STRING | DOUBLE_QUOTED_STRING
    SINGLE_QUOTED_STRING: "'" ( /[^'\\]/ | /\\./ )* "'"
    DOUBLE_QUOTED_STRING: "\"" ( /[^"\\]/ | /\\./ )* "\""
    PATH_OR_STR: PATH | ESCAPED_STRING

    KW_AND: /(?i:AND)\b/
    KW_OR:  /(?i:OR)\b/
    KW_NOT: /(?i:NOT)\b/

    VALUE_TOKEN: RANGE | FUZZY | ESCAPED_STRING | NONKEYWORD
    PATH      : /[A-Za-z_][A-Za-z0-9_.:*\/]*/
    RANGE     : /\[[^\[\]]+\.\.[^\[\]]+\]/
    FUZZY     : /~[^\s()]+/
    NONKEYWORD: /(?![Aa][Nn][Dd]\b|[Oo][Rr]\b|[Nn][Oo][Tt]\b)[^\s()]+/

    %import common.WS
    %ignore WS
"""


class _Condition(ABC):
    @abstractmethod
    def evaluate(self, obj: HIRCNode) -> bool: ...


class _FieldCondition(_Condition):
    def __init__(self, field_path: str, value: str):
        if not field_path.startswith(("\"", "'")):
            if field_path in (
                "id",
                "type",
                "name",
                "hash",
            ):
                pass
            elif field_path == "has":
                if value in ("state", "states"):
                    field_path = "**/state_group_chunks"
                    value = "+"
                elif value in ("rtpc", "rtpcs"):
                    field_path = "**/rtpcs"
                    value = "+"
                elif value in ("child", "children"):
                    field_path = "**/children/items"
                    value = "+"
            else:
                field_path = f"**/{field_path}"

        self.field_path = field_path.strip("\"'")
        self.value = value.strip("\"'")

    def _get_field_values(self, node: HIRCNode) -> list[str]:
        if self.field_path in ("id", "hash"):
            return [node.id]

        if self.field_path == "name":
            return [node.name]

        if self.field_path == "type":
            return [node.type_name]

        return [v for _, v in node.glob(self.field_path)]

    def evaluate(self, obj: HIRCNode) -> bool:
        actual_values = self._get_field_values(obj)
        return any(_match_value(val, self.value) for val in actual_values)

    def __repr__(self):
        return f"field({self.field_path}={self.value})"


class _ValueCondition(_Condition):
    def __init__(self, value: str):
        self.value = value.strip("\"'")

    def _candidates(self, node: HIRCNode) -> Generator[str, None, None]:
        yield node.id
        yield node.name

    def evaluate(self, obj: HIRCNode) -> bool:
        return any(_match_value(val, self.value) for val in self._candidates(obj))

    def __repr__(self):
        return f"value({self.value})"


class _OrCondition(_Condition):
    def __init__(self, conditions: list[_Condition]):
        self.conditions = conditions

    def evaluate(self, obj: HIRCNode) -> bool:
        return any(c.evaluate(obj) for c in self.conditions)

    def __repr__(self):
        return f"OR({', '.join(map(str, self.conditions))})"


class _AndCondition(_Condition):
    def __init__(self, conditions: list[_Condition]):
        self.conditions = conditions

    def evaluate(self, node: HIRCNode) -> bool:
        return all(c.evaluate(node) for c in self.conditions)

    def __repr__(self):
        return f"AND({', '.join(map(str, self.conditions))})"


class _NotCondition(_Condition):
    def __init__(self, condition: _Condition):
        self.condition = condition

    def evaluate(self, obj: HIRCNode) -> bool:
        # Special-case: NOT on a field requires the field to exist
        if isinstance(self.condition, _FieldCondition):
            vals = self.condition._get_field_values(obj)
            if not vals:
                # No match if the field isn't present
                return False

            return not any(_match_value(v, self.condition.value) for v in vals)

        return not self.condition.evaluate(obj)

    def __repr__(self):
        return f"NOT({self.condition})"


class _QueryTransformer(Transformer):
    def _conds(self, args):
        # drop KW_AND / KW_OR / KW_NOT tokens
        return [a for a in args if not isinstance(a, Token)]

    def field(self, args):
        path, value = str(args[0]), str(args[1]).strip("\"'")
        return _FieldCondition(path, value)

    def value(self, args):
        value = str(args[0]).strip("\"'")
        return _ValueCondition(value)

    def or_(self, args):
        return _OrCondition(self._conds(args))

    def and_(self, args):
        return _AndCondition(self._conds(args))

    def not_(self, args):
        return _NotCondition(self._conds(args)[0])


def _parse_query(query_string: str) -> _Condition:
    parser = Lark(lucene_grammar, parser="earley")
    tree = parser.parse(query_string)
    return _QueryTransformer().transform(tree)


def _match_value(actual_value: str, search_value: str) -> bool:
    if actual_value is None:
        return False

    if search_value == "*":
        return True

    if search_value == "+":
        return bool(actual_value)

    actual_value = str(actual_value)

    if search_value.startswith("~"):
        fuzzy_term = search_value[1:]
        return fuzz.partial_ratio(actual_value.lower(), fuzzy_term.lower()) > 80

    elif "*" in search_value:
        return fnmatch(actual_value.lower(), search_value.lower())

    elif (
        search_value.startswith("[")
        and search_value.endswith("]")
        and ".." in search_value
    ):
        try:
            m = re.match(r"\[(\S+)\.\.(\S+)\]", search_value)
            if m:
                start, end = m.groups()
                val = float(actual_value)
                return float(start) <= val <= float(end)
        except ValueError:
            return False

        return False

    else:
        return actual_value.lower() == search_value.lower()


def query_nodes(
    candidates: Iterable["HIRCNode"],
    query: str,
    object_filter: Callable[["HIRCNode"], bool] = None,
) -> Generator["HIRCNode", None, None]:
    if not query:
        yield from filter(object_filter, candidates)
        return

    condition = None

    try:
        condition = _parse_query(query)
        for obj in candidates:
            if object_filter and not object_filter(obj):
                continue

            if condition.evaluate(obj):
                yield obj

    except Exception as e:
        s = str(condition) if condition else query
        raise ValueError(f"Query {s} failed") from e
