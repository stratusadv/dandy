from enum import StrEnum

SPEC_MODE_AUTO = 'auto'
SPEC_MODE_QUICK = 'quick'
SPEC_MODE_FULL = 'full'
SPEC_CREATE_MODES: tuple[str, ...] = (SPEC_MODE_AUTO, SPEC_MODE_QUICK, SPEC_MODE_FULL)

QUICK_SPEC_CRITERIA: tuple[str, ...] = (
    (
        'Single, focused, self-contained change (one small bug fix, copy or label '
        'tweak, styling/spacing adjustment, or isolated helper) — not multiple '
        'distinct features or a multi-step initiative.'
    ),
    (
        'Narrow, localized scope (typically 1–3 files in one area or layer) — not '
        'cross-cutting refactors, new panels/entities, or architecture/schema '
        'migrations.'
    ),
    (
        'Clear, unambiguous outcome and low risk — no open design trade-offs, '
        'breaking external or wire API changes, security/auth redesigns, or '
        'destructive operations.'
    ),
    (
        'Does not require project zero-state discovery, custom completion '
        'criteria, or a multi-plan execution strategy.'
    ),
)


class SpecKind(StrEnum):
    FULL = 'full'
    QUICK = 'quick'


def parse_spec_kind(raw: object) -> SpecKind:
    if isinstance(raw, SpecKind):
        return raw
    if isinstance(raw, str) and raw.strip().lower() == SpecKind.QUICK.value:
        return SpecKind.QUICK
    return SpecKind.FULL


def normalize_spec_mode(raw: object) -> str:
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in SPEC_CREATE_MODES:
            return cleaned
    return SPEC_MODE_AUTO
