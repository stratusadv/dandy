from pydantic import ValidationError

from dandy.domain.prompt.prompt import Prompt
from dandy.shared.utils import pydantic_validation_error_to_str


def service_system_prompt(
    role: Prompt | str,
    task: Prompt | str | None = None,
    guidelines: Prompt | str | None = None,
    system_override_prompt: Prompt | str | None = None,
) -> Prompt:
    prompt = Prompt()

    if system_override_prompt:
        prompt.prompt(system_override_prompt)

        return prompt

    prompt.heading('Role')
    prompt.line_break()
    prompt.prompt(role)

    if task:
        prompt.line_break()
        prompt.heading('Task')
        prompt.line_break()
        prompt.prompt(task)

    if guidelines:
        prompt.line_break()
        prompt.heading('Guidelines')
        prompt.line_break()
        prompt.prompt(guidelines)

    prompt.line_break()
    prompt.heading('Constraints')
    prompt.line_break()
    prompt.list(
        [
            (
                'Do not add any styling, formatting, explanations, reasoning, or extra text '
                'to your response unless specified by your role, task, guidelines, or '
                "by the user's request."
            ),
            'Your response must be valid JSON reflecting the provided JSON schema.',
        ]
    )

    return prompt


def service_empty_completion_prompt(finish_reason: str | None) -> Prompt:
    """Ask again for an answer the provider returned nothing for."""
    reason = finish_reason or 'unknown'

    return (
        Prompt()
        .text(
            'Your previous response arrived empty: it carried no text and no tool call, '
            'so none of your work was received.'
        )
        .text(f'The provider reported the finish reason as "{reason}".')
        .text(
            'Answer the previous request again now, completely, reusing what you already '
            'know instead of repeating a request that was already answered.'
        )
    )


def service_system_validation_error_prompt(error: ValueError) -> Prompt:
    error_text = (
        pydantic_validation_error_to_str(error)
        if isinstance(error, ValidationError)
        else str(error)
    )
    return (
        Prompt()
        .text(
            'The JSON in the response you provided was not valid based on '
            'the JSON schema that was provided.'
        )
        .text('Here is the validation error provided by Pydantic when it tried to parse the JSON:')
        .text(f'{error_text}', triple_backtick=True)
        .text(
            'Please review your response and provide valid JSON in your next response, '
            'based on the previous request.'
        )
        .text(
            'Respond with raw JSON only. Do not wrap the JSON in markdown code fences, '
            'and do not add any other text around it.'
        )
    )
