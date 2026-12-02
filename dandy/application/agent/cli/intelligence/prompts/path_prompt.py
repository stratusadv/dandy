from dandy.domain.prompt.prompt import Prompt


def _paths_section() -> Prompt:
    return (
        Prompt()
        .sub_heading('Paths')
        .list(
            [
                (
                    'File and directory paths may be relative to the project root '
                    'or absolute (including ~ paths).'
                )
            ]
        )
    )
