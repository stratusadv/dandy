from pathlib import Path
from unittest import TestCase

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.prompt.prompt import Prompt


class TestPrompt(TestCase):
    def test_prompt_defaults_are_none(self):
        prompt = Prompt()

        self.assertIsNone(prompt.input)
        self.assertIsNone(prompt.tag)

    def test_prompt(self):
        new_prompt = Prompt().text('Hello World')

        self.assertEqual(new_prompt.to_str(), 'Hello World\n')
        self.assertEqual(str(new_prompt), new_prompt.to_str())

    def test_prompt_snippets(self):
        class PersonIntel(BaseIntel):
            name: str
            age: int

        person_intel = PersonIntel(name='John', age=30)

        another_prompt = Prompt().text('Hello from another prompt')

        new_prompt = (
            Prompt()
            .dict(dictionary={'key': 'value'})
            .divider()
            .array(items=['item1', 'item2'])
            .array_random_order(items=['item1', 'item2'])
            .directory_list(
                directory_path=Path(__file__).parent, max_depth=1, file_extensions=['.md']
            )
            .file(
                file_path=Path(
                    Path(__file__).parent.parent.parent.resolve(),
                    'assets/documents/basic_document.md',
                )
            )
            .file(
                file_path=Path(
                    Path(__file__).parent.parent.parent.resolve(),
                    'assets/documents/complex_markdown.md',
                )
            )
            .heading(heading='Heading Followed by a line break')
            .line_break()
            .list(items=['item1 after a line break', 'item2'])
            .intel(intel=person_intel)
            .intel_schema(intel_class=PersonIntel)
            .module_source(module_name='dandy.application.bot.bot')
            .object_source(object_module_name='dandy.application.bot.bot.Bot')
            .ordered_list(items=['item1', 'item2'])
            .prompt(prompt=another_prompt)
            .random_choice(choices=['choice1', 'choice2'])
            .sub_heading(sub_heading='Sub Heading')
            .text('Hello World')
            .title(title='Title')
            .unordered_list(items=['item1', 'item2'])
            .unordered_random_list(items=['item1', 'item2'])
        )

        self.assertNotEqual(new_prompt.to_str(), '')

    def test_prompt_pydantic_typing(self):
        CUSTOM_PROMPT_STR = 'Hello from custom prompt'

        class PersonIntel(BaseIntel):
            name: str
            age: int
            custom_prompt: Prompt

        person_intel = PersonIntel(name='John', age=30, custom_prompt=Prompt(CUSTOM_PROMPT_STR))

        self.assertEqual(person_intel.custom_prompt.to_str(), f'{CUSTOM_PROMPT_STR}\n')
