from enum import StrEnum


class PaletteCategory(StrEnum):
    FILE = 'file'
    CHAT = 'chat'
    SPEC = 'spec'
    PLAN = 'plan'
    TASK = 'task'
    DEVIATION = 'deviation'
    SETTING = 'setting'
    COMMAND = 'command'

    @property
    def badge(self) -> str:
        return CATEGORY_BADGES[self]


CATEGORY_BADGES: dict[PaletteCategory, str] = {
    PaletteCategory.FILE: 'FILE',
    PaletteCategory.CHAT: 'CHAT',
    PaletteCategory.SPEC: 'SPEC',
    PaletteCategory.PLAN: 'PLAN',
    PaletteCategory.TASK: 'TASK',
    PaletteCategory.DEVIATION: 'DEV',
    PaletteCategory.SETTING: 'SET',
    PaletteCategory.COMMAND: 'CMD',
}

CATEGORY_LABELS: dict[PaletteCategory, str] = {
    PaletteCategory.FILE: 'File',
    PaletteCategory.CHAT: 'Chat',
    PaletteCategory.SPEC: 'Spec',
    PaletteCategory.PLAN: 'Plan',
    PaletteCategory.TASK: 'Task',
    PaletteCategory.DEVIATION: 'Deviation',
    PaletteCategory.SETTING: 'Setting',
    PaletteCategory.COMMAND: 'Command',
}

PALETTE_FILTER_ORDER: tuple[PaletteCategory | None, ...] = (
    None,
    PaletteCategory.FILE,
    PaletteCategory.CHAT,
    PaletteCategory.SPEC,
    PaletteCategory.PLAN,
    PaletteCategory.TASK,
    PaletteCategory.DEVIATION,
    PaletteCategory.COMMAND,
    PaletteCategory.SETTING,
)
