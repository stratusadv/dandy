"""Nested list rendering shared by the list snippets."""


def _append_list_to_parts(
    parts: list[str],
    items: list | tuple | set,
    ordered: bool,
    indent: int,
    ordered_number_prefix: str,
) -> None:
    ordered_correction = 1
    indent_str = '    ' * indent

    for item_index, item in enumerate(items):
        parts.append(indent_str)

        if isinstance(item, (list, tuple, set)):
            ordered_correction -= 1
            _append_list_to_parts(
                parts=parts,
                items=item,
                ordered=ordered,
                indent=indent + 1,
                ordered_number_prefix=f'{ordered_number_prefix}{item_index + ordered_correction}.',
            )
        elif ordered:
            parts.append(f'{ordered_number_prefix}{item_index + ordered_correction}. {item}\n')
        else:
            parts.append(f'- {item}\n')


def list_to_str(
    items: list, ordered: bool = False, indent: int = 0, ordered_number_prefix: str = ''
) -> str:
    parts: list[str] = []
    _append_list_to_parts(
        parts=parts,
        items=items,
        ordered=ordered,
        indent=indent,
        ordered_number_prefix=ordered_number_prefix,
    )
    return ''.join(parts)
