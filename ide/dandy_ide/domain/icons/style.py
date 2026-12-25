from typing import Literal

ICON_VIEWBOX_SIZE = 24
OUTLINE_STROKE = 1.75
SOLO_STROKE = 2.5
STROKE_TOLERANCE = 0.05
FILL_OPACITY_MIN = 0.0
FILL_OPACITY_MAX = 1.0

StrokeTier = Literal['outline', 'solo']

TIERS: dict[str, float] = {'outline': OUTLINE_STROKE, 'solo': SOLO_STROKE}
