from functools import lru_cache

from dandy_ide.domain.diagram.mermaid_flowchart import parse_mermaid_flowchart
from dandy_ide.domain.diagram.mermaid_sequence import parse_mermaid_sequence
from dandy_ide.domain.diagram.models import ParsedDiagram


def _first_meaningful_line(source: str) -> str:
    for raw_line in source.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith('%%'):
            continue
        return stripped
    return ''


@lru_cache(maxsize=256)
def parse_mermaid(source: str) -> ParsedDiagram | None:
    if not source or not source.strip():
        return None
    header = _first_meaningful_line(source).lower()
    if header.startswith(('flowchart ', 'graph ')):
        return parse_mermaid_flowchart(source)
    if header.startswith('sequencediagram'):
        return parse_mermaid_sequence(source)
    return None
