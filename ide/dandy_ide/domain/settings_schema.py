from collections.abc import Mapping, Sequence
from typing import Any

PATH_SEPARATOR = '.'
NAME_SEPARATOR = '_'
GROUP_TYPE = 'object'

# provider-documented: the settings registry and the user's settings.json are JSON read off disk, so a
# schema node's value type is only knowable from the file itself (a string, a bool, or a nested object).
SchemaNode = dict[str, Any]
MenuPath = tuple[str, ...]
LevelIndex = dict[MenuPath, list[str]]
LeafIndex = dict[str, SchemaNode]
GroupIndex = dict[str, SchemaNode]
ValueMap = dict[str, object]


def is_group(node: object) -> bool:
    if not isinstance(node, dict):
        return False
    if isinstance(node.get('properties'), dict):
        return True
    return node.get('type') == GROUP_TYPE


def path_of(parts: MenuPath) -> str:
    return PATH_SEPARATOR.join(parts)


def leaf_of(path: str) -> str:
    return path.rsplit(PATH_SEPARATOR, 1)[-1]


def index_schema(schema: SchemaNode) -> tuple[LevelIndex, LeafIndex, GroupIndex]:
    levels: LevelIndex = {}
    leaves: LeafIndex = {}
    groups: GroupIndex = {}
    _index(schema, (), levels, leaves, groups)
    return levels, leaves, groups


def _index(
    schema: SchemaNode, prefix: MenuPath, levels: LevelIndex, leaves: LeafIndex, groups: GroupIndex
) -> None:
    names = [str(name) for name in schema]
    levels[prefix] = names
    for name in names:
        node = schema[name]
        path = (*prefix, name)
        if is_group(node):
            groups[path_of(path)] = node
            _index(node.get('properties') or {}, path, levels, leaves, groups)
        else:
            leaves[path_of(path)] = node if isinstance(node, dict) else {}


def reference_keys(key: str) -> tuple[MenuPath, ...]:
    written_path: MenuPath = tuple(key.split(PATH_SEPARATOR))
    expanded_path: MenuPath = tuple(
        part for chunk in written_path for part in chunk.split(NAME_SEPARATOR)
    )
    if expanded_path == written_path:
        return (written_path,)
    return (written_path, expanded_path)


def resolve(paths: Sequence[str], key: str) -> str | None:
    for parts in reference_keys(key):
        if path_of(parts) in paths:
            return path_of(parts)
    for parts in reference_keys(key):
        matches = [
            candidate
            for candidate in paths
            if tuple(candidate.split(PATH_SEPARATOR))[-len(parts) :] == parts
        ]
        if len(matches) == 1:
            return matches[0]
    return None


def read_values(levels: LevelIndex, leaves: LeafIndex, values: Mapping[str, object]) -> ValueMap:
    collected: ValueMap = {}
    _read_level(levels, leaves, values, (), collected)
    for key, value in values.items():
        if not isinstance(value, dict):
            path = resolve(list(leaves), key)
            if path is not None:
                collected.setdefault(path, value)
    return collected


def _read_level(
    levels: LevelIndex, leaves: LeafIndex, container: object, prefix: MenuPath, collected: ValueMap
) -> None:
    if not isinstance(container, dict):
        return
    for name in levels.get(prefix, []):
        path = (*prefix, name)
        if path_of(path) in leaves:
            if name in container:
                collected[path_of(path)] = container[name]
        elif isinstance(container.get(name), dict):
            _read_level(levels, leaves, container[name], path, collected)


def nest_values(levels: LevelIndex, values_by_path: Mapping[str, object]) -> SchemaNode:
    return _nest(levels, (), values_by_path)


def _nest(levels: LevelIndex, prefix: MenuPath, values_by_path: Mapping[str, object]) -> SchemaNode:
    nested: SchemaNode = {}
    for name in levels.get(prefix, []):
        path = (*prefix, name)
        if path in levels:
            child = _nest(levels, path, values_by_path)
            if child:
                nested[name] = child
        elif path_of(path) in values_by_path:
            nested[name] = values_by_path[path_of(path)]
    return nested
