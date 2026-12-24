"""Exact dataflow lineage.

A recorded model index selects from one declared candidate collection, not from
an unrelated list that happens to contain the same value. Ordinary structural
lookup remains unchanged when that producer evidence is absent.
"""

from __future__ import annotations

from typing import Any

_TRIVIAL = (None, True, False, "", 0, 1, -1)


def is_meaningful(value: Any) -> bool:
    if value in _TRIVIAL or isinstance(value, bool):
        return False
    if isinstance(value, str):
        return len(value) >= 2
    if isinstance(value, int):
        return abs(value) > 1
    return isinstance(value, float)


def find_source(value: Any, state: dict[str, Any], *, max_depth: int = 6,
                index_producers: dict[str, str | None] | None = None,
                allow_containers: bool = False) -> str | None:
    """Return the best exact path, preferring a producer-bound index."""
    if not is_meaningful(value) and not (allow_containers and isinstance(value, (dict, list)) and value):
        return None
    paths = find_all_sources(
        value, state, max_depth=max_depth, index_producers=index_producers, allow_containers=allow_containers
    )
    return paths[0] if paths else None


def find_all_sources(value: Any, state: dict[str, Any], *, max_depth: int = 6,
                     index_producers: dict[str, str | None] | None = None,
                     allow_containers: bool = False) -> list[str]:
    """Return exact literal and symbolic paths, symbolic then shortest first."""
    if not is_meaningful(value) and not (allow_containers and isinstance(value, (dict, list)) and value):
        return []
    declared = index_producers or {}
    indices = _indices(state)
    legacy = {
        name for names in indices.values() for name in names
        if index_producers is None or name not in declared
    }
    found: list[str] = []
    for key, sub in state.items():
        found.extend(_search(sub, str(key), value, max_depth, legacy, indices))
    for name, source in declared.items():
        if source is None or name not in {name for names in indices.values() for name in names}:
            continue
        found.extend(_producer_paths(value, state, source, name, max_depth))
    return sorted(set(found), key=lambda path: (path.count("$") == 0, len(path), path))


def _indices(state: dict[str, Any]) -> dict[int, list[str]]:
    """All non-negative integer index names, including equal-valued positions."""
    out: dict[int, list[str]] = {}
    for key, item in state.items():
        index = _index(item)
        if index is not None and 0 <= index < 1000:
            out.setdefault(index, []).append(str(key))
    return out


def _index(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _producer_paths(value: Any, state: dict[str, Any], source: str, name: str,
                    max_depth: int) -> list[str]:
    """Resolve exactly one observed source and index; never infer another list."""
    from jdsl.ir.expr import _MISSING, candidate_collection, resolve_path

    collection = candidate_collection(resolve_path(source, state))
    index = _index(state.get(name))
    if collection is _MISSING or not isinstance(collection, (list, tuple)):
        return []
    if index is None or not 0 <= index < len(collection):
        return []
    root = f"{source}[${name}]"
    found: list[str] = []

    def visit(node: Any, path: str, depth: int) -> None:
        if _equal(node, value):
            found.append(path)
        if depth <= 0:
            return
        if isinstance(node, dict):
            for key, item in node.items():
                visit(item, f"{path}.{key}", depth - 1)
        elif isinstance(node, (list, tuple)):
            for position, item in enumerate(node):
                visit(item, f"{path}[{position}]", depth - 1)

    visit(collection[index], root, max_depth - 1)
    return found


def _search(node: Any, path: str, target: Any, depth: int,
            legacy: set[str], indices: dict[int, list[str]]) -> list[str]:
    out: list[str] = [path] if _equal(node, target) else []
    if depth <= 0:
        return out
    if isinstance(node, dict):
        for key, item in node.items():
            out.extend(_search(item, f"{path}.{key}", target, depth - 1, legacy, indices))
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            out.extend(_search(item, f"{path}[{index}]", target, depth - 1, legacy, indices))
            for name in indices.get(index, []):
                if name in legacy:
                    out.extend(_search(item, f"{path}[${name}]", target, depth - 1, legacy, indices))
    return out


def _equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    return type(left) is type(right) and left == right


__all__ = ["find_source", "find_all_sources", "is_meaningful"]
