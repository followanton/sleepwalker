"""An in-memory stand-in for the queries of database.py.

It offers what database.Query offers and nothing else, so code that uses anything
the real one lacks fails here too. Rows are plain dicts that the test can look at.
The real queries run against PostgreSQL in test_database.py and tests/db.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any, Callable, Iterable, Optional

from database import RowNotFound


class FakeResult:
    def __init__(self, data: Any = None) -> None:
        self.data = data


class FakeCall:
    """The answer to db.rpc(...)."""

    def __init__(self, data: Any = None) -> None:
        self._data = data

    def execute(self) -> FakeResult:
        return FakeResult(self._data)


def _json_contains(actual: Any, wanted: Any) -> bool:
    if isinstance(wanted, dict):
        return isinstance(actual, dict) and all(key in actual and _json_contains(actual[key], value) for key, value in wanted.items())
    if isinstance(wanted, list):
        return isinstance(actual, list) and all(any(_json_contains(item, value) for item in actual) for value in wanted)
    return actual == wanted


class FakeQuery:
    """One statement on a list of row dicts. ``add`` stores an inserted row."""

    def __init__(self, rows: Iterable[dict], add: Callable[[dict], None], remove: Optional[Callable[[dict], None]] = None) -> None:
        self._rows, self._add, self._remove = rows, add, remove
        self._action, self._payload = "select", None
        self._columns: Optional[list[str]] = None
        self._conditions: list[Callable[[dict], bool]] = []
        self._negate = self._single = False
        self._order: list[tuple[str, bool]] = []
        self._first, self._count = 0, None

    def select(self, columns: str = "*") -> "FakeQuery":
        names = [name.strip() for name in columns.split(",")]
        self._action, self._columns = "select", None if names == ["*"] else names
        return self

    def insert(self, rows: Any) -> "FakeQuery":
        self._action, self._payload = "insert", rows if isinstance(rows, list) else [rows]
        return self

    def update(self, values: dict) -> "FakeQuery":
        self._action, self._payload = "update", values
        return self

    def delete(self) -> "FakeQuery":
        self._action = "delete"
        return self

    @property
    def not_(self) -> "FakeQuery":
        self._negate = True
        return self

    def _where(self, condition: Callable[[dict], bool]) -> "FakeQuery":
        negate, self._negate = self._negate, False
        self._conditions.append((lambda row: not condition(row)) if negate else condition)
        return self

    def eq(self, column: str, value: Any) -> "FakeQuery":
        return self._where(lambda row: row.get(column) is not None and row.get(column) == value)

    def differs(self, column: str, value: Any) -> "FakeQuery":
        return self._where(lambda row: row.get(column) != value)

    def _compare(self, column: str, value: Any, test: Callable[[Any, Any], bool]) -> "FakeQuery":
        return self._where(lambda row: row.get(column) is not None and test(str(row[column]), str(value)))

    def gt(self, column: str, value: Any) -> "FakeQuery":
        return self._compare(column, value, lambda left, right: left > right)

    def gte(self, column: str, value: Any) -> "FakeQuery":
        return self._compare(column, value, lambda left, right: left >= right)

    def lt(self, column: str, value: Any) -> "FakeQuery":
        return self._compare(column, value, lambda left, right: left < right)

    def is_null(self, column: str) -> "FakeQuery":
        return self._where(lambda row: row.get(column) is None)

    def in_(self, column: str, values: Iterable[Any]) -> "FakeQuery":
        allowed = list(values)
        return self._where(lambda row: row.get(column) in allowed)

    def contains(self, column: str, value: Any) -> "FakeQuery":
        return self._where(lambda row: _json_contains(row.get(column), value))

    def order(self, column: str, *, desc: bool = False) -> "FakeQuery":
        self._order.append((column, desc))
        return self

    def limit(self, count: int) -> "FakeQuery":
        self._count = int(count)
        return self

    def range(self, first: int, last: int) -> "FakeQuery":
        self._first, self._count = int(first), int(last) - int(first) + 1
        return self

    def single(self) -> "FakeQuery":
        self._single = True
        return self

    def execute(self) -> FakeResult:
        assert not self._negate, "not_ needs a condition after it"
        if self._action == "insert":
            found = [copy.deepcopy(row) for row in self._payload]
            for row in found:
                self._add(row)
        else:
            assert self._action == "select" or self._conditions, f"{self._action} without a condition would change every row"
            found = [row for row in list(self._rows) if all(condition(row) for condition in self._conditions)]
            if self._action == "update":
                for row in found:
                    row.update(copy.deepcopy(self._payload))
            elif self._action == "delete":
                for row in found:
                    self._remove(row)
            else:
                for column, desc in reversed(self._order):
                    found.sort(key=lambda row: str(row.get(column) or ""), reverse=desc)
                found = found[self._first :][: self._count]
        answer = [copy.deepcopy(row) for row in found]
        if self._columns:
            # Columns a test left out of its rows are empty, as they would be in the database.
            answer = [{name: row.get(name) for name in self._columns} for row in answer]
        if not self._single:
            return FakeResult(answer)
        if len(answer) != 1:
            raise RowNotFound(f"expected one row, found {len(answer)}")
        return FakeResult(answer[0])


class FakeDatabase:
    """Tables as lists of rows: ``FakeDatabase(tests=[{...}]).tables["tests"]``.

    ``functions`` answers db.rpc: a dict from the function's name to a callable that
    takes the arguments. Every call is kept in ``rpc_calls``.
    """

    def __init__(self, functions: Optional[dict[str, Callable[[dict], Any]]] = None, **tables: Iterable[dict]) -> None:
        self.tables: dict[str, list[dict]] = {name: [dict(row) for row in rows] for name, rows in tables.items()}
        self.functions = dict(functions or {})
        self.rpc_calls: list[tuple[str, dict]] = []

    def table(self, name: str) -> FakeQuery:
        rows = self.tables.setdefault(name, [])

        def add(row: dict) -> None:
            row.setdefault("id", str(uuid.uuid4()))
            rows.append(row)

        return FakeQuery(rows, add, rows.remove)

    def rpc(self, name: str, arguments: Optional[dict] = None) -> FakeCall:
        self.rpc_calls.append((name, dict(arguments or {})))
        assert name in self.functions, f"The test has no answer for the function {name}"
        return FakeCall(self.functions[name](dict(arguments or {})))
