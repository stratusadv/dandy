from dataclasses import dataclass
from pathlib import Path
import re

JUSTFILE_FILENAMES: tuple[str, ...] = ('justfile', 'Justfile', '.justfile', '.Justfile')
MAX_JUSTFILE_BYTES = 512 * 1024

_RECIPE_NAME_PATTERN = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')
_ALIAS_PATTERN = re.compile(
    r'^alias\s+([A-Za-z_][A-Za-z0-9_-]*)\s*:=\s*([A-Za-z_][A-Za-z0-9_-]*)(?:\s*#.*)?$'
)
_DIRECTIVE_KEYWORDS: frozenset[str] = frozenset(
    {'alias', 'export', 'import', 'mod', 'set', 'unexport'}
)
_DOC_ATTR_PATTERN = re.compile(r"""\bdoc\s*\(\s*(?:'([^']*)'|"([^"]*)")\s*\)""")
_BARE_DOC_ATTR_PATTERN = re.compile(r'\bdoc\b(?!\s*\()')
_GROUP_ATTR_PATTERN = re.compile(r"""\bgroup\s*\(\s*(?:'([^']*)'|"([^"]*)")\s*\)""")
_PRIVATE_ATTR_PATTERN = re.compile(r'\bprivate\b')


@dataclass(frozen=True)
class JustRecipe:
    name: str
    doc: str = ''
    parameters: tuple[str, ...] = ()
    has_required_parameters: bool = False
    group: str = ''
    alias_target: str = ''


@dataclass
class _PendingRecipeMetadata:
    comment_doc: str | None = None
    doc_override: str | None = None
    group: str = ''
    private: bool = False

    def reset(self) -> None:
        self.comment_doc = None
        self.doc_override = None
        self.group = ''
        self.private = False


def is_valid_just_recipe_name(name: str) -> bool:
    return bool(_RECIPE_NAME_PATTERN.match(name))


def find_project_justfile(project_root: str | Path) -> Path | None:
    if not project_root:
        return None
    root_path = Path(project_root)
    for filename in JUSTFILE_FILENAMES:
        candidate = root_path / filename
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _update_triple_quote_state(line: str, active_delimiter: str | None) -> str | None:
    delimiter = active_delimiter
    position = 0
    length = len(line)
    while position < length:
        if delimiter is not None:
            found_index = line.find(delimiter, position)
            if found_index == -1:
                return delimiter
            delimiter = None
            position = found_index + 3
            continue
        character = line[position]
        if character == '#':
            break
        if line[position : position + 3] in ("'''", '"""'):
            delimiter = line[position : position + 3]
            position += 3
            continue
        if character in ("'", '"', '`'):
            quote_char = character
            position += 1
            while position < length:
                if line[position] == '\\' and quote_char == '"':
                    position += 2
                    continue
                if line[position] == quote_char:
                    position += 1
                    break
                position += 1
            continue
        position += 1
    return delimiter


def _apply_attribute_line(attribute_body: str, metadata: _PendingRecipeMetadata) -> None:
    if _PRIVATE_ATTR_PATTERN.search(attribute_body):
        metadata.private = True
    doc_match = _DOC_ATTR_PATTERN.search(attribute_body)
    if doc_match is not None:
        metadata.doc_override = (
            doc_match.group(1) if doc_match.group(1) is not None else (doc_match.group(2) or '')
        )
    elif _BARE_DOC_ATTR_PATTERN.search(attribute_body):
        metadata.doc_override = ''
    group_match = _GROUP_ATTR_PATTERN.search(attribute_body)
    if group_match is not None:
        metadata.group = (
            group_match.group(1)
            if group_match.group(1) is not None
            else (group_match.group(2) or '')
        )


def _find_recipe_colon_index(line: str) -> int | None:
    quote_char: str | None = None
    paren_depth = 0
    position = 0
    length = len(line)
    while position < length:
        character = line[position]
        if quote_char is not None:
            if character == '\\' and quote_char == '"':
                position += 2
                continue
            if character == quote_char:
                quote_char = None
            position += 1
            continue
        if character == '#':
            return None
        if character in ("'", '"', '`'):
            quote_char = character
            position += 1
            continue
        if character == '(':
            paren_depth += 1
        elif character == ')' and paren_depth > 0:
            paren_depth -= 1
        elif character == ':' and paren_depth == 0:
            if position + 1 < length and line[position + 1] == '=':
                return None
            return position
        position += 1
    return None


def _tokenize_parameters(params_text: str) -> tuple[str, ...]:
    tokens: list[str] = []
    current: list[str] = []
    quote_char: str | None = None
    paren_depth = 0
    position = 0
    length = len(params_text)
    while position < length:
        character = params_text[position]
        if quote_char is not None:
            current.append(character)
            if character == '\\' and quote_char == '"' and position + 1 < length:
                position += 1
                current.append(params_text[position])
            elif character == quote_char:
                quote_char = None
            position += 1
            continue
        if character in ("'", '"', '`'):
            quote_char = character
            current.append(character)
            position += 1
            continue
        if character == '(':
            paren_depth += 1
            current.append(character)
            position += 1
            continue
        if character == ')' and paren_depth > 0:
            paren_depth -= 1
            current.append(character)
            position += 1
            continue
        if character.isspace() and paren_depth == 0:
            if current:
                tokens.append(''.join(current))
                current = []
            position += 1
            continue
        current.append(character)
        position += 1
    if current:
        tokens.append(''.join(current))
    return tuple(tokens)


def _split_recipe_header(line: str) -> tuple[str, tuple[str, ...], bool] | None:
    stripped = line.removeprefix('@')
    colon_index = _find_recipe_colon_index(stripped)
    if colon_index is None:
        return None
    header_left = stripped[:colon_index].strip()
    if not header_left:
        return None
    tokens = _tokenize_parameters(header_left)
    if not tokens:
        return None
    recipe_name = tokens[0]
    if recipe_name in _DIRECTIVE_KEYWORDS or not is_valid_just_recipe_name(recipe_name):
        return None
    parameters = tokens[1:]
    has_required = any(not param.startswith('*') and '=' not in param for param in parameters)
    return recipe_name, parameters, has_required


def _append_alias_recipes(
    pending_aliases: list[tuple[str, str, bool]],
    recipes_by_name: dict[str, JustRecipe],
    seen_names: set[str],
    recipes: list[JustRecipe],
) -> None:
    for alias_name, target_name, alias_private in pending_aliases:
        if alias_private or alias_name.startswith('_') or alias_name in seen_names:
            continue
        target_recipe = recipes_by_name.get(target_name)
        seen_names.add(alias_name)
        recipes.append(
            JustRecipe(
                name=alias_name,
                doc=f'Alias for {target_name}',
                parameters=target_recipe.parameters if target_recipe is not None else (),
                has_required_parameters=(
                    target_recipe.has_required_parameters if target_recipe is not None else False
                ),
                group=target_recipe.group if target_recipe is not None else '',
                alias_target=target_name,
            )
        )


def parse_justfile(content: str) -> tuple[JustRecipe, ...]:
    recipes: list[JustRecipe] = []
    seen_names: set[str] = set()
    recipes_by_name: dict[str, JustRecipe] = {}
    pending_aliases: list[tuple[str, str, bool]] = []
    metadata = _PendingRecipeMetadata()
    triple_quote: str | None = None

    for raw_line in content.splitlines():
        if triple_quote is not None:
            triple_quote = _update_triple_quote_state(raw_line, triple_quote)
            continue

        stripped = raw_line.strip()
        if not stripped:
            metadata.reset()
            continue

        if raw_line[0].isspace():
            continue

        if stripped.startswith('#'):
            if not stripped.startswith('#!'):
                metadata.comment_doc = stripped[1:].strip()
            continue

        if stripped.startswith('[') and stripped.endswith(']'):
            _apply_attribute_line(stripped[1:-1], metadata)
            continue

        alias_match = _ALIAS_PATTERN.match(stripped)
        if alias_match is not None:
            pending_aliases.append((alias_match.group(1), alias_match.group(2), metadata.private))
            metadata.reset()
            continue

        parsed_header = _split_recipe_header(stripped)
        if parsed_header is not None:
            recipe_name, parameters, has_required = parsed_header
            is_private = metadata.private or recipe_name.startswith('_')
            doc_text = (
                metadata.doc_override
                if metadata.doc_override is not None
                else (metadata.comment_doc or '')
            )
            recipe = JustRecipe(
                name=recipe_name,
                doc=doc_text,
                parameters=parameters,
                has_required_parameters=has_required,
                group=metadata.group,
            )
            recipes_by_name.setdefault(recipe_name, recipe)
            if not is_private and recipe_name not in seen_names:
                seen_names.add(recipe_name)
                recipes.append(recipe)
            metadata.reset()
            continue

        triple_quote = _update_triple_quote_state(stripped, None)
        metadata.reset()

    _append_alias_recipes(pending_aliases, recipes_by_name, seen_names, recipes)
    return tuple(recipes)


def discover_just_recipes(project_root: str | Path) -> tuple[JustRecipe, ...]:
    justfile_path = find_project_justfile(project_root)
    if justfile_path is None:
        return ()
    try:
        if justfile_path.stat().st_size > MAX_JUSTFILE_BYTES:
            return ()
        content = justfile_path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return ()
    return parse_justfile(content)
