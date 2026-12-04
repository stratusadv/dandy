from pathlib import Path
from unittest import TestCase

from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import BaseIntel
from dandy.domain.request.options import LlmOptions
from dandy.domain.prompt.prompt import Prompt


class PersonIntel(BaseIntel):
    hat: bool
    description: str


class ImageBreakdownIntel(BaseIntel):
    description: str
    buildings: int
    elk: int
    fire_hydrants: int
    vehicles: int
    lamp_posts: int
    people: list[PersonIntel]


class ImageBreakdownLlmBot(Bot):
    config = 'GEMMA_3_12B_VISION'
    config_options = LlmOptions(temperature=0.1)

    def process(
        self, prompt: Prompt, intel_class: type[ImageBreakdownIntel], image_files: list[str | Path]
    ) -> ImageBreakdownIntel:
        return self.llm.prompt_to_intel(
            prompt=prompt, intel_class=intel_class, image_files=image_files
        )


class TestLlmBotVision(TestCase):
    pass
