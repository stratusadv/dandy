from dandy.domain.prompt.prompt import Prompt


def _narration_section(examples: list[str]) -> Prompt:
    return (
        Prompt()
        .sub_heading('Narration')
        .text(
            'When calling tools, you may include one brief sentence explaining why '
            'you are taking the next step (not just restating the tool name). '
            'Always include it in the same response as the tool call — never send '
            'a standalone narration message without a tool call. For example:',
            label='Narrate your intent',
        )
        .list(examples, triple_backtick=True)
        .text('This narration is shown to the user as your running thoughts.')
    )
