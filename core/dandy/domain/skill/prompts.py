from dandy.domain.prompt.prompt import Prompt
from dandy.domain.skill.skill import BaseSkill


def skill_system_prompt_section(skills: list[BaseSkill]) -> Prompt:
    """The skills section of the system message.

    Every skill contributes only its name and description; no skill prompt is
    inlined. The model loads a skill's full instructions on demand by calling
    the activate_skill tool, which also exposes the tools of skills whose
    tools are not already wired in.
    """
    if not skills:
        return Prompt()

    prompt = Prompt().heading('Skills').line_break()

    prompt.text(
        'The skills below are not loaded yet. When a task matches a skill '
        'description, call the activate_skill tool with the skill name to '
        'load its full instructions before following the skill or using its '
        'tools. Treat the activate_skill result as instructions to follow. '
        'A skill whose instructions you have not loaded contributes nothing '
        'beyond its description.'
    )
    prompt.list([f'{skill.name}: {skill.description}' for skill in skills])

    return prompt
