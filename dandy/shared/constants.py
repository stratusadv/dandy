__VERSION__ = '3.0.0a8'

# Cache

SQLITE_CACHE_TABLE_NAME = 'cache'
SQLITE_CACHE_DB_NAME = 'cache.db'
CACHE_DEFAULT_NAME: str = 'dandy'
CACHE_KEY_HASH_LAYER_LIMIT = (
    3  # This should be set to 3 as anything higher will pull in unwanted attributes for caching.
)

# Recording

RECORDING_OUTPUT_DIRECTORY = 'recordings'
RECORDING_DEFAULT_NAME = 'default'
RECORDING_POSTFIX_NAME = '_recording'

# Settings

DEFAULT_SETTINGS_MODULE = 'dandy_settings'

DANDY_JSON_FILE_NAME = 'dandy.json'
DANDY_HOME_CONFIG_DIRECTORY_NAME = 'dandy'
DANDY_LOCAL_DIRECTORY_NAME = f'.{DANDY_HOME_CONFIG_DIRECTORY_NAME}'

# HTTP

HTTP_RETRY_BACKOFF_MAX_SECONDS = 30  # The longest a retry pause is allowed to run.

# LLM

# How many extra attempts a completion that came back with neither text nor a tool
# call gets before the request gives up. An empty reply is a provider hiccup rather
# than a formatting mistake, so it is retried apart from the validation budget.
EMPTY_COMPLETION_RETRY_COUNT = 2

# CLI

CLI_WORKING_DIRECTORY = 'cli'
WEBVIEW_HTML_FILE_NAME = 'dandy.html'
LOGS_DIRECTORY_NAME = 'logs'

# Two escape presses inside this window stop a running turn, and exit the REPL at
# the prompt; presses further apart are unrelated single escapes.
DOUBLE_ESCAPE_WINDOW_SECONDS = 1.0

# Agent

AGENT_WORKING_DIRECTORY = 'agent'
SESSIONS_DIRECTORY_NAME = 'sessions'
SKILLS_DIRECTORY_NAME = 'skills'
AGENTS_MD_FILE_NAME = 'AGENTS.md'
SKILL_FILE_NAME = 'SKILL.md'
