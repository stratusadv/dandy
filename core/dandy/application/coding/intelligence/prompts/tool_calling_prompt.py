from dandy.domain.prompt.prompt import Prompt


def _tool_calling_section(never_paste_text: str) -> Prompt:
    return (
        Prompt()
        .sub_heading('Calling Tools')
        .list(
            [
                (
                    'To perform an action, call the provided tool via the native '
                    'tool-calling interface with its arguments as a JSON object.'
                ),
                'Batch independent read-only tool calls in a single turn when possible.',
                never_paste_text,
            ]
        )
    )
