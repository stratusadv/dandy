from dandy import Prompt


def commit_message_prompt(*, diff_text: str, context: str = '') -> Prompt:
    prompt = Prompt()
    if context.strip():
        prompt.sub_heading('IDE Context').text(context.strip()).line_break()
    return (
        prompt.sub_heading('Git Diff')
        .text(diff_text[:8000])
        .line_break()
        .text(
            'Write a single concise, imperative git commit subject line (under 72 characters, '
            'no quotes, no trailing period, no markdown) accurately summarizing these changes.'
        )
    )
