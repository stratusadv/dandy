import subprocess

COMMAND_TIMEOUT_SECONDS = 2.0


def command_output(arguments: tuple[str, ...]) -> str:
    # verified-live: a desktop probe can be missing entirely (no kreadconfig on a GNOME-only box) or
    # time out, and both cases mean "this desktop has no answer". Declared best-effort boundary: any
    # failure or non-zero exit returns empty text, so the next probe in the order gets its turn.
    try:
        completed = subprocess.run(
            arguments, check=False, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    if completed.returncode != 0:
        return ''
    return completed.stdout.strip()
